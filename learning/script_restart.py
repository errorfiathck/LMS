import json

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Exists, OuterRef, Prefetch
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from .access import ScopedAdmin
from .personnel_models import TeamMembership
from .script_results import deferred_exams, finalize_assignment
from .quiz_flow import pass_mark
from .script_updates import pending
from .models import AuditLog, DirectMessage, QuizAttempt, Script, ScriptActivityEvent, ScriptResourceProgress


class RestartInput(serializers.Serializer):
    stage_id = serializers.UUIDField()
    assignment_id = serializers.UUIDField(required=False)
    assignment_ids = serializers.ListField(child=serializers.UUIDField(), allow_empty=False, required=False)
    reason = serializers.CharField(max_length=500, allow_blank=True, required=False)
    confirm = serializers.BooleanField()

    def validate(self, attrs):
        if 'assignment_id' in attrs and 'assignment_ids' in attrs:
            raise serializers.ValidationError('فقط یک روش انتخاب اعضا مجاز است.')
        if 'assignment_ids' in attrs and len(set(attrs['assignment_ids'])) != len(attrs['assignment_ids']):
            raise serializers.ValidationError('فهرست اعضا دارای موارد تکراری است.')
        return attrs

    def validate_confirm(self, value):
        if not value:
            raise serializers.ValidationError('تأیید شروع دوباره الزامی است.')
        return value


class CompletionInput(serializers.Serializer):
    assignment_ids = serializers.ListField(child=serializers.UUIDField(), allow_empty=False)
    reason = serializers.CharField(max_length=500, allow_blank=True, required=False)
    confirm = serializers.BooleanField()

    def validate_assignment_ids(self, ids):
        if len(set(ids)) != len(ids):
            raise serializers.ValidationError('فهرست اعضا دارای موارد تکراری است.')
        return ids

    def validate_confirm(self, value):
        if not value:
            raise serializers.ValidationError('تأیید تکمیل مسیر الزامی است.')
        return value


def complete_assignments(request, script):
    data = CompletionInput(data=request.data)
    data.is_valid(raise_exception=True)
    values = data.validated_data
    ids = values['assignment_ids']
    assignments = list(script.assignments.select_for_update().filter(pk__in=ids).order_by('pk'))
    if len(assignments) != len(ids):
        return Response({'detail': 'یک یا چند عضو به این اسکریپت تعلق ندارند. فهرست را تازه کنید.'}, status=404)
    completed = [row for row in assignments if row.outcome == 'completed' and row.ended_at]
    targets = [row for row in assignments if row not in completed]
    if QuizAttempt.objects.filter(assignment__in=targets, finished_at__isnull=True).exists():
        return Response({'detail': 'یکی از اعضای انتخاب‌شده آزمون باز دارد. پس از پایان آزمون دوباره تلاش کنید.'}, status=409)
    if not targets:
        return Response({'updated': 0, 'unchanged': len(completed)})
    resources = list(script.resources.all())
    if not resources or script.archived_at:
        return Response({'detail': 'این اسکریپت برای ثبت تکمیل در دسترس نیست.'}, status=409)
    now = timezone.now()
    reason = values.get('reason', '')
    audit = AuditLog.objects.create(
        actor=request.user, action='script_admin_complete', object_type='script', object_id=str(script.pk),
        metadata={'assignments': [str(row.pk) for row in targets], 'reason': reason},
    )
    for assignment in targets:
        previous = assignment.result_snapshot
        outstanding = set(deferred_exams(assignment)) | set(pending(assignment))
        bypassed = []
        previous_scores = {}
        for resource in resources:
            progress, _ = ScriptResourceProgress.objects.get_or_create(assignment=assignment, resource=resource)
            fields = []
            if resource.kind == 'test':
                threshold = pass_mark(resource.quiz)
                if progress.state != 'completed' or progress.quiz_score is None or progress.quiz_score < threshold:
                    outstanding.add(str(resource.pk))
                if str(resource.pk) in outstanding and progress.quiz_score is not None:
                    # A score on a completed progress row denotes a pass in reports.
                    # The original score remains in the attempt history and the audit event.
                    previous_scores[str(resource.pk)] = progress.quiz_score
                    progress.quiz_score = None
                    fields.append('quiz_score')
            if progress.state != 'completed':
                bypassed.append(str(resource.pk))
                progress.state = 'completed'
                progress.completed_at = now
                fields.extend(['state', 'completed_at'])
            if fields:
                progress.save(update_fields=fields)
        ScriptActivityEvent.objects.create(
            assignment=assignment, action='script_admin_complete',
            metadata={'audit_id': audit.pk, 'reason': reason, 'previous_outcome': assignment.outcome,
                      'previous_ended_at': assignment.ended_at.isoformat() if assignment.ended_at else None,
                      'previous_result': previous if assignment.ended_at else None, 'bypassed_resources': bypassed,
                      'previous_scores': previous_scores},
        )
        assignment.result_snapshot = {
            **previous,
            'certificate_deferred_exams': [str(row.pk) for row in resources
                                          if row.kind == 'test' and str(row.pk) in outstanding],
        }
        assignment.ended_at = None
        assignment.tracking_token = None
        assignment.tracking_sequence = 0
        assignment.save(update_fields=['tracking_token', 'tracking_sequence'])
        finalize_assignment(assignment, 'completed', now, reason='admin_completed')
    return Response({'updated': len(targets), 'unchanged': len(completed)})


def restart_roster(script):
    open_quizzes = QuizAttempt.objects.filter(assignment_id=OuterRef('pk'), finished_at__isnull=True)
    stages = ScriptResourceProgress.objects.filter(resource__parent__isnull=True).select_related('resource')
    memberships = TeamMembership.objects.filter(ended_at__isnull=True, team__deleted_at__isnull=True).select_related('team')
    assignments = script.assignments.select_related('user').annotate(active_quiz=Exists(open_quizzes)).prefetch_related(
        Prefetch('progress', queryset=stages.order_by('resource__ordering', 'resource_id'), to_attr='root_progress'),
        Prefetch('user__team_memberships', queryset=memberships, to_attr='restart_teams'),
    ).order_by('user__last_name', 'user__first_name', 'user_id')
    rows = []
    for row in assignments:
        current = next((progress for progress in row.root_progress if progress.state in ('available', 'in_progress')), None)
        rows.append({
            'id': str(row.pk),
            'user_id': row.user_id,
            'name': row.user.get_full_name().strip() or row.user.username,
            'username': row.user.username,
            'outcome': row.outcome,
            'active_quiz': row.active_quiz,
            'admin_completed': row.result_snapshot.get('reason') == 'admin_completed',
            'stage_id': str(current.resource_id) if current else None,
            'completed_stages': sum(progress.state == 'completed' for progress in row.root_progress),
            'total_stages': len(row.root_progress),
            'teams': [{'id': membership.team_id, 'name': membership.team.name} for membership in row.user.restart_teams],
        })
    return rows


@api_view(['GET', 'POST'])
@permission_classes([ScopedAdmin])
@transaction.atomic
def script_restart(request, script_id):
    scripts = Script.objects.select_for_update() if request.method == 'POST' else Script.objects
    script = get_object_or_404(scripts, pk=script_id)
    if request.method == 'GET':
        history = ScriptActivityEvent.objects.filter(assignment__script=script, action='script_admin_restart').select_related('assignment__user', 'resource').order_by('-created_at', '-pk')[:100]
        response = Response({'assignments': restart_roster(script), 'history': [
            {'id': row.pk, 'member': row.assignment.user.get_full_name().strip() or row.assignment.user.username,
             'created_at': row.created_at, 'stage': row.resource.title if row.resource else '',
             'snapshot': row.metadata} for row in history
        ]})
        entries = ScriptActivityEvent.objects.filter(
            assignment__script=script, action='script_admin_complete',
        ).select_related('assignment__user').order_by('-created_at', '-pk')[:100]
        response.data['completion_history'] = [
            {'id': row.pk, 'member': row.assignment.user.get_full_name().strip() or row.assignment.user.username,
             'created_at': row.created_at, 'snapshot': {'reason': row.metadata.get('reason', ''),
             'previous_outcome': row.metadata.get('previous_outcome')}} for row in entries
        ]
        response['Cache-Control'] = 'no-store'
        return response

    operation = request.data.get('operation', 'restart')
    if operation == 'complete':
        return complete_assignments(request, script)
    if operation != 'restart':
        return Response({'detail': 'عملیات نامعتبر است.'}, status=400)
    data = RestartInput(data=request.data)
    data.is_valid(raise_exception=True)
    values = data.validated_data
    roots = list(script.resources.filter(parent__isnull=True).prefetch_related('children').order_by('ordering', 'pk'))
    target = get_object_or_404(script.resources, pk=values['stage_id'], parent__isnull=True)
    index = next(i for i, stage in enumerate(roots) if stage.pk == target.pk)
    assignments = script.assignments.select_for_update().order_by('pk')
    if 'assignment_id' in values:
        assignments = [get_object_or_404(assignments, pk=values['assignment_id'])]
    elif 'assignment_ids' in values:
        assignments = list(assignments.filter(pk__in=values['assignment_ids']))
        if len(assignments) != len(values['assignment_ids']):
            return Response({'detail': 'یک یا چند عضو به این اسکریپت تعلق ندارند. فهرست را تازه کنید.'}, status=404)
    else:
        assignments = list(assignments.filter(ended_at__isnull=True))
    if not assignments:
        return Response({'detail': 'هیچ عضو فعالی برای شروع دوباره وجود ندارد.'}, status=409)
    if QuizAttempt.objects.filter(assignment__in=assignments, finished_at__isnull=True).exists():
        return Response({'detail': 'یکی از اعضای انتخاب‌شده آزمون فعال دارد. پس از پایان آن دوباره تلاش کنید.'}, status=409)

    now = timezone.now()
    audit = AuditLog.objects.create(
        actor=request.user, action='script_admin_restart', object_type='script', object_id=str(script.pk),
        metadata={'stage_id': str(target.pk), 'assignments': [str(row.pk) for row in assignments],
                  'reason': values.get('reason', '')},
    )
    first_child = next(iter(roots[index].children.all()), None)
    available = {target.pk, first_child.pk if first_child else None}
    for assignment in assignments:
        previous = assignment.result_snapshot
        resource_names = {resource.pk: resource.title for root in roots for resource in [root, *root.children.all()]}
        progress_snapshot = list(assignment.progress.order_by('resource__ordering', 'resource_id').values())
        for row in progress_snapshot:
            row['resource_title'] = resource_names.get(row['resource_id'], '')
        archived_state = json.loads(json.dumps({
            'progress': progress_snapshot, 'result': previous, 'outcome': assignment.outcome,
            'ended_at': assignment.ended_at, 'acknowledged_at': assignment.acknowledged_at,
            'tracking_sequence': assignment.tracking_sequence,
        }, cls=DjangoJSONEncoder))
        ScriptActivityEvent.objects.create(
            assignment=assignment, resource=target, action='script_admin_restart',
            metadata={'audit_id': audit.pk, 'previous_outcome': assignment.outcome,
                      'previous_result': previous, 'archived_state': archived_state,
                      'reason': values.get('reason', ''), 'target_stage': target.title},
        )
        for i, root in enumerate(roots):
            for resource in [root, *root.children.all()]:
                progress, _ = ScriptResourceProgress.objects.get_or_create(assignment=assignment, resource=resource)
                if i < index:
                    if progress.state != 'completed':
                        progress.state = 'completed'
                        progress.completed_at = now
                        progress.quiz_score = None
                        progress.quiz_answers = []
                        progress.save(update_fields=['state', 'completed_at', 'quiz_score', 'quiz_answers'])
                        ScriptActivityEvent.objects.create(assignment=assignment, resource=resource,
                                                           action='stage_bypassed_by_admin', metadata={'audit_id': audit.pk})
                    continue
                progress.state = 'available' if resource.pk in available else 'locked'
                progress.page_seconds = progress.engaged_seconds = progress.position_seconds = 0
                progress.started_at = progress.completed_at = progress.position_saved_at = None
                progress.last_heartbeat_at = progress.last_page_heartbeat_at = None
                progress.quiz_score = None
                progress.quiz_answers = []
                progress.failed_attempts = 0
                progress.save()
        assignment.result_snapshot = {
            'admin_restart_revision': audit.pk,
            'admin_restart_stage': str(target.pk),
            'attempts': previous.get('attempts', []),
            'review_exemptions': {
                str(stage.pk): revision for stage in roots[:index]
                if (revision := previous.get('review_exemptions', {}).get(str(stage.pk))) is not None
            },
        }
        assignment.outcome = 'active'
        assignment.ended_at = assignment.tracking_token = None
        assignment.tracking_sequence = 0
        if index == 0:
            assignment.acknowledged_at = None
        assignment.save(update_fields=['result_snapshot', 'outcome', 'ended_at', 'tracking_token', 'tracking_sequence', 'acknowledged_at'])
    DirectMessage.objects.bulk_create([
        DirectMessage(user_id=row.user_id, sent_by=request.user, title='شروع دوباره اسکریپت',
                      body=f'مدیر مسیر «{script.title}» را برای شما از مرحله «{target.title}» تنظیم کرده است. برای ادامه وارد پنل شوید.\nhttps://l.mrmahmudi.ir/')
        for row in assignments
    ])
    return Response({'updated': len(assignments)})
