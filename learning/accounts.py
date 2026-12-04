from .exam_time import exam_totals, resource_times, assignment_times
from .access import ScopedAdmin
"""Staff-only account profiles and a paginated, user-scoped activity feed."""
import uuid
from datetime import datetime, time
from zoneinfo import ZoneInfo
from django.contrib.auth import get_user_model
from django.db.models import Q, F, Value, CharField, FloatField, Sum, Max, Case, When, JSONField
from django.db.models.functions import Cast
from django.shortcuts import get_object_or_404
from rest_framework import permissions, serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from .models import ScriptAssignment, ScriptResourceProgress, ScriptActivityEvent, AuditLog
from .serializers import AdminUserSerializer
from .access import allowed
from .quiz_flow import pass_mark, serialize_attempt
from .models import QuizAttempt
from .views import _script_rating, _script_penalty


def account_audit(user):
    return AuditLog.objects.filter(Q(actor=user)|Q(object_type='auth.User',object_id=str(user.pk))|Q(metadata__user=user.pk)|Q(metadata__from_user=user.pk)|Q(metadata__to_user=user.pk))


def suspension_record(user):
    if user.is_active:
        return {'at': None, 'estimated': False}
    events=AuditLog.objects.filter(object_type='auth.User', object_id=str(user.pk), action='account_updated').order_by('-created_at','-pk')
    legacy=None
    for event in events:
        data=event.metadata or {}
        if data.get('active_before') is True and data.get('active_after') is False:
            return {'at': event.created_at, 'estimated': False}
        if 'active_after' not in data and 'is_active' in data.get('changed_fields', []) and legacy is None:
            legacy=event.created_at
    return {'at': legacy, 'estimated': legacy is not None}


def activity_rows(user, category='all', assignment=None, heartbeats=False, start=None, end=None):
    learning=ScriptActivityEvent.objects.filter(assignment__user=user)
    audit=account_audit(user)
    # Apply identical Tehran-day boundaries before combining the two feeds.
    bounds={}
    if start:bounds['created_at__gte']=datetime.combine(start,time.min,ZoneInfo('Asia/Tehran'))
    if end:bounds['created_at__lte']=datetime.combine(end,time.max,ZoneInfo('Asia/Tehran'))
    learning=learning.filter(**bounds)
    audit=audit.filter(**bounds)
    if not heartbeats: learning=learning.exclude(action__in=['heartbeat','exam_presence','monitor_baseline_v2'])
    if assignment:
        learning=learning.filter(assignment_id=assignment)
        audit=audit.none()
    if category=='account': learning=learning.none()
    elif category=='learning': audit=audit.none()
    elif category=='assessment':
        learning=learning.filter(action__in=['answer','quiz_passed','quiz_failed','quiz_started','quiz_cheating','quiz_timeout','script_restarted','script_failed','script_completed'])
        audit=audit.none()
    fields=('id','created_at','action','source','resource_title','script_title','active_seconds','position_seconds','assignment_key','resource_kind','daily_target')
    learning=learning.annotate(daily_target=Case(When(action='daily_target_review',then=F('metadata')),default=Value(None),output_field=JSONField()),source=Value('learning',output_field=CharField()),resource_title=F('resource__title'),script_title=F('assignment__script__title'),assignment_key=Cast('assignment_id',CharField()),resource_kind=F('resource__kind')).order_by().values(*fields)
    audit=audit.annotate(daily_target=Value(None,output_field=JSONField()),source=Value('account',output_field=CharField()),resource_title=Value('',output_field=CharField()),script_title=Value('',output_field=CharField()),active_seconds=Value(0.,output_field=FloatField()),position_seconds=Value(None,output_field=FloatField()),assignment_key=Value('',output_field=CharField()),resource_kind=Value('',output_field=CharField())).order_by().values(*fields)
    return learning.union(audit).order_by('-created_at','-id','source')

@api_view(['GET'])
@permission_classes([ScopedAdmin])
def account_summary(request):
    users=get_user_model().objects.all()
    return Response({'total':users.count(),'active':users.filter(is_active=True).count(),'admins':users.filter(is_staff=True).count()})

@api_view(['GET'])
@permission_classes([ScopedAdmin])
def account_profile(request,pk):
    user=get_object_or_404(get_user_model(),pk=pk)
    assignments=ScriptAssignment.objects.filter(user=user).select_related('script').prefetch_related('script__resources','progress__resource')
    scripts=[]
    for a in assignments:
        exam_values=exam_totals(a)
        progress={p.resource_id:p for p in a.progress.all()}
        scripts.append({'assignment_id':str(a.pk),'title':a.script.title,'archived_at':a.script.archived_at,'published':a.script.is_published,'assigned_at':a.assigned_at,'outcome':a.outcome,'ended_at':a.ended_at,'result_snapshot':a.result_snapshot,
            **_script_rating(a),'penalty':_script_penalty(a),'resources':[{'id':str(r.pk),'title':r.title,'kind':r.kind,'state':progress[r.pk].state if r.pk in progress else 'locked',
                'engaged_seconds':resource_times(a,progress.get(r.pk),r,exam_values)[0],'page_seconds':resource_times(a,progress.get(r.pk),r,exam_values)[1],
                'quiz_answers':progress[r.pk].quiz_answers if r.pk in progress else [],'failed_attempts':progress[r.pk].failed_attempts if r.pk in progress else 0,'quiz_score':progress[r.pk].quiz_score if r.pk in progress else None,'completed_at':progress[r.pk].completed_at if r.pk in progress else None}
                for r in a.script.resources.all()]})
    progress=ScriptResourceProgress.objects.filter(assignment__user=user)
    totals={'engaged':sum(assignment_times(a)['engaged_seconds'] for a in assignments),'page':sum(assignment_times(a)['page_seconds'] for a in assignments)}
    last_learning=ScriptActivityEvent.objects.filter(assignment__user=user).aggregate(last=Max('created_at'))['last']
    last_audit=account_audit(user).aggregate(last=Max('created_at'))['last']
    times=[t for t in (last_learning,last_audit,user.last_login) if t]
    started=progress.filter(Q(started_at__isnull=False)|Q(state__in=['in_progress','completed','failed','stopped'])|Q(engaged_seconds__gt=0)).exists()
    evaluated=[s for s in scripts if any(r['state'] in ('in_progress','completed','failed','stopped') or r['engaged_seconds']>0 for r in s['resources'])]
    score=round(sum(s['score'] for s in evaluated)/len(evaluated)) if evaluated and started else None
    rating=('excellent' if score>=90 else 'good' if score>=70 else 'bad' if score>=40 else 'very_bad') if score is not None else None
    from .penalty_records import effective_penalty_amounts
    attempts=list(QuizAttempt.objects.filter(assignment__user=user).select_related('assignment__script','resource','penalty'))
    penalty_amounts=effective_penalty_amounts(q.penalty for q in attempts if q.penalty_id)
    return Response({'suspension':suspension_record(user),'user':AdminUserSerializer(user).data,'summary':{'assigned':len(scripts),'completed':sum(s['completed_percent']==100 and s['outcome']!='failed' for s in scripts),'failed':sum(s['outcome']=='failed' for s in scripts),
        'penalty_tomans':sum(s['penalty']['amount_tomans'] for s in scripts if s['penalty']),'engaged_seconds':totals['engaged'] or 0,'page_seconds':totals['page'] or 0,'score':score,'rating':rating,
        'last_activity':max(times) if times else None,'activity_count':ScriptActivityEvent.objects.filter(assignment__user=user).count()+account_audit(user).count()},
        'quiz_attempts':[{**serialize_attempt(q,penalty_amounts),'script_title':q.assignment.script.title,'resource_title':q.resource.title,'resource_snapshot':q.resource_snapshot} for q in attempts],
        'scripts':scripts,'recent_activity':list(activity_rows(user)[:5]),
        'permissions':{'can_edit':allowed(request.user,'accounts',True) and (not user.is_staff or user.pk==request.user.pk or request.user.is_superuser),'can_delete':allowed(request.user,'accounts',True) and (not user.is_staff or request.user.is_superuser) and not user.is_superuser and user.pk!=request.user.pk and not user.reviewed_profile_changes.exists() and not user.profile_change_requests.exists() and not user.payroll_months.exists() and not user.personnel_records.exists() and not user.team_memberships.exists() and not user.smsoutbox_set.exists() and not QuizAttempt.objects.filter(assignment__user=user).exists(),'is_self':user.pk==request.user.pk}})

@api_view(['GET'])
@permission_classes([ScopedAdmin])
def account_activity(request,pk):
    user=get_object_or_404(get_user_model(),pk=pk)
    category=request.query_params.get('category','all')
    if category not in ('all','learning','assessment','account'):
        return Response({'detail':'نوع فعالیت نامعتبر است.'},status=400)
    assignment=request.query_params.get('assignment')
    if assignment:
        try: assignment=uuid.UUID(assignment)
        except (ValueError,TypeError): return Response({'detail':'شناسه اسکریپت نامعتبر است.'},status=400)
    class ActivityDates(serializers.Serializer):
        start=serializers.DateField(required=False)
        end=serializers.DateField(required=False)
        def validate(self,values):
            if values.get('start') and values.get('end') and values['start']>values['end']:
                raise serializers.ValidationError('تاریخ پایان باید برابر یا بعد از تاریخ شروع باشد.')
            return values
    dates=ActivityDates(data=request.query_params)
    dates.is_valid(raise_exception=True)
    rows=activity_rows(user,category,assignment,request.query_params.get('heartbeats')=='1',**dates.validated_data)
    paginator=PageNumberPagination();paginator.page_size=20
    page=paginator.paginate_queryset(rows,request)
    return paginator.get_paginated_response(list(page))


def attempt_questions(attempt):
    """Use the question set seen by the learner, including after a test edit."""
    rows = []
    for index, question in enumerate(attempt.questions):
        options = question.get('options', [])
        answer = attempt.answers[index] if index < len(attempt.answers) else None
        correct = question.get('answer_index')

        rows.append({
            'number': index + 1, 'question': question.get('question', ''),
            'status': 'unanswered' if answer is None else 'correct' if answer == correct else 'wrong',
            'selected_answer': options[answer] if type(answer) is int and 0 <= answer < len(options) else None,
            'correct_answer': options[correct] if type(correct) is int and 0 <= correct < len(options) else None,
        })
    return rows


@api_view(['GET'])
@permission_classes([ScopedAdmin])
def account_learning_path(request, pk, assignment_id):
    assignment = get_object_or_404(
        ScriptAssignment.objects.select_related('script'), pk=assignment_id, user_id=pk,
    )
    from .penalty_records import effective_penalty_amounts
    from .script_updates import exemptions, pending

    attempts = list(assignment.quiz_attempts.select_related('resource', 'penalty').defer('resource_snapshot'))
    amounts = effective_penalty_amounts(q.penalty for q in attempts if q.penalty_id)
    results = [{
        'id': str(q.pk), 'started_at': q.started_at, 'finished_at': q.finished_at,
        'reason': q.reason, 'score': q.score, 'passed': q.passed,
        'correct': q.correct, 'wrong': q.wrong, 'unanswered': q.unanswered,
        'penalty_tomans': amounts[q.penalty_id] if q.penalty_id else 0,
        'resource_id': str(q.resource_id), 'title': q.resource.title,
        'pass_percent': pass_mark(q.questions), 'questions': attempt_questions(q) if q.finished_at and q.questions else None,
    } for q in attempts]

    timed_ids = {str(q.pk) for q in attempts}
    events = assignment.activity_events.filter(action__in=['quiz_passed', 'quiz_failed', 'skip']).select_related(
        'resource', 'resource__parent',
    ).order_by('-created_at', '-pk')
    skips = []
    recorded_results = set()
    for event in events:
        metadata = event.metadata
        resource = event.resource
        resource_id = str(event.resource_id) if event.resource_id else None
        if event.action == 'skip':
            skips.append({
                'id': event.pk, 'resource_id': resource_id,
                'title': metadata.get('resource_title') or (resource.title if resource else None),
                'kind': metadata.get('resource_kind') or (resource.kind if resource else None),
                'parent_title': metadata.get('parent_title') or (resource.parent.title if resource and resource.parent_id else None),
                'created_at': event.created_at,
            })
        elif str(metadata.get('attempt_id')) not in timed_ids:
            recorded_results.add(event.pk)
            results.append({
                'id': f'event-{event.pk}', 'resource_id': resource_id,
                'title': resource.title if resource else None, 'finished_at': event.created_at,
                'score': metadata.get('score'), 'pass_percent': metadata.get('pass_percent'),
                'passed': event.action == 'quiz_passed', 'reason': metadata.get('reason'),
                'questions': None,
            })

    # Some older assignments retain results only in their terminal snapshot.
    snapshot_titles = {r['id']: r.get('title') for r in assignment.result_snapshot.get('resources', []) if 'id' in r}
    for row in assignment.result_snapshot.get('attempts', []):
        if row.get('id') in recorded_results or str(row.get('attempt_id')) in timed_ids or not row.get('created_at'):
            continue
        results.append({
            'id': f"snapshot-{row.get('id')}", 'resource_id': row.get('resource_id'),
            'title': snapshot_titles.get(row.get('resource_id')), 'finished_at': row['created_at'],
            'score': row.get('score'), 'pass_percent': row.get('pass_percent'),
            'passed': bool(row.get('passed')), 'reason': row.get('reason'), 'questions': None,
        })

    progress = {row.resource_id: row for row in assignment.progress.all()}
    skipped_ids = {event['resource_id'] for event in skips}
    exempted = exemptions(assignment)
    pending_ids = set(pending(assignment))
    stages = []
    resources_by_parent = {}
    for resource in assignment.script.resources.all():
        resources_by_parent.setdefault(resource.parent_id, []).append(resource)
    ordered_resources = [
        resource for root in resources_by_parent.get(None, [])
        for resource in [root, *resources_by_parent.get(root.pk, [])]
    ]
    exam_values=exam_totals(assignment)
    for resource in ordered_resources:
        row = progress.get(resource.pk)
        resource_id = str(resource.pk)
        stages.append({
            'id': resource_id, 'parent_id': str(resource.parent_id) if resource.parent_id else None,
            'title': resource.title, 'kind': resource.kind, 'state': row.state if row else 'locked',
            'engaged_seconds': resource_times(assignment,row,resource,exam_values)[0], 'page_seconds': resource_times(assignment,row,resource,exam_values)[1],
            'quiz_score': row.quiz_score if row else None, 'was_skipped': resource_id in skipped_ids,
            'review_exempted': resource_id in exempted, 'review_required': resource_id in pending_ids,
        })
    response = Response({'script_id': str(assignment.script_id), 'stages': stages, 'attempts': results, 'skips': skips})
    response['Cache-Control'] = 'private, no-store'
    return response
