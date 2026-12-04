"""Current learning progress, filtered by assignment or activity dates."""
from .exam_time import exam_totals, resource_times
import csv
import re
from datetime import timedelta

from django.db.models import Exists, Max, OuterRef, Prefetch, Q, Subquery
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from .access import ScopedAdmin
from .iranian_dates import TEHRAN, parse_jalali
from .models import QuizAttempt, Script, ScriptActivityEvent, ScriptAssignment, ScriptResourceProgress
from .script_updates import exemptions

DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يك', '01234567890123456789یک')
STATUSES = ('all_passed', 'requirements_met', 'in_progress', 'not_started', 'no_tests')


class ProgressFilters(serializers.Serializer):
    registered_from = serializers.CharField(required=False,allow_blank=True,max_length=20)
    registered_to = serializers.CharField(required=False,allow_blank=True,max_length=20)
    search = serializers.CharField(required=False, allow_blank=True, max_length=100)
    status = serializers.ChoiceField(choices=('', *STATUSES), required=False)
    date_field = serializers.ChoiceField(choices=('activity', 'assigned', 'exam'), default='activity')
    start = serializers.CharField(required=False, allow_blank=True, max_length=20)
    end = serializers.CharField(required=False, allow_blank=True, max_length=20)
    active = serializers.ChoiceField(choices=('', '1', '0'), required=False)
    outcome = serializers.ChoiceField(choices=('', 'active', 'completed', 'failed'), required=False)
    team = serializers.IntegerField(min_value=1, required=False)
    next_exam = serializers.UUIDField(required=False)
    page = serializers.IntegerField(min_value=1, default=1)
    page_size = serializers.ChoiceField(choices=(12, 30, 50, 100, 500), default=12)
    export = serializers.ChoiceField(choices=('csv',), required=False)

    def validate(self, data):
        for key in ('start', 'end'):
            value = data.get(key)
            data[key] = parse_jalali(value).replace(hour=0) if value else None
        if data['start'] and data['end'] and data['start'] > data['end']:
            raise serializers.ValidationError('تاریخ پایان باید بعد از تاریخ شروع یا برابر با آن باشد.')
        for key in ('registered_from','registered_to'):
            data[key]=parse_jalali(data[key]).replace(hour=0) if data.get(key) else None
        if data['registered_from'] and data['registered_to'] and data['registered_from']>data['registered_to']:
            raise serializers.ValidationError('تاریخ پایان ثبت‌نام باید برابر یا بعد از تاریخ شروع باشد.')
        return data


def within_dates(queryset, field, filters):
    if filters['start']:
        queryset = queryset.filter(**{field + '__gte': filters['start']})
    if filters['end']:
        queryset = queryset.filter(**{field + '__lt': filters['end'] + timedelta(days=1)})
    return queryset


def normalized(value):
    return ' '.join(value.translate(DIGITS).replace('\u200c', ' ').casefold().split())


def matches_member(user, search):
    if not search or search in normalized(user.get_full_name()):
        return True
    if not re.fullmatch(r'[+0-9 ()-]+', search):
        return search in normalized(user.username)
    number = re.sub(r'\D', '', search)
    phone = re.sub(r'\D', '', normalized(user.username))
    return bool(number and (number in phone or phone.startswith('98') and number in ('0' + phone[2:])))


def build_row(assignment, roots, tests):
    progress = {row.resource_id: row for row in assignment.progress.all()}
    from .script_results import assignment_resources
    roots=assignment_resources(assignment,roots,progress)
    tests=assignment_resources(assignment,tests,progress)
    waived = exemptions(assignment)
    passed = exempted = started = 0
    next_test = None
    next_test_id = None
    for test in tests:
        row = progress.get(test.pk)
        if row and row.state == 'completed':
            if str(test.pk) in waived:
                exempted += 1
                continue
            if row.quiz_score is not None:
                passed += 1
                continue
        if row and (row.started_at or row.failed_attempts or row.state == 'in_progress'):
            started += 1
        if next_test is None:
            next_test = test.title
            next_test_id = test.pk
    total = len(tests)
    if not total:
        status = 'no_tests'
    elif passed == total:
        status = 'all_passed'
    elif passed + exempted == total:
        status = 'requirements_met'
    elif passed or exempted or started:
        status = 'in_progress'
    else:
        status = 'not_started'
    complete = sum(progress.get(root.pk) is not None and progress[root.pk].state == 'completed' for root in roots)
    current=next((root for root in roots if not progress.get(root.pk) or progress[root.pk].state!='completed'),None)
    starts=[p.started_at for p in progress.values() if p.started_at]
    from .training_time import totals
    from django.utils import timezone
    timing=totals(assignment,timezone.now())
    penalties=[{'reason':p.resource.title if p.resource else 'جریمه مسیر','amount':p.amount_tomans} for p in assignment.penalties.select_related('resource')]
    return {
        'interaction_seconds':timing['total_interaction_seconds'],'page_seconds':timing['total_page_seconds'],'wasted_seconds':timing['break_seconds'],'penalty_details':penalties,'penalty_count':len(penalties),'penalty_total':sum(p['amount'] for p in penalties),'stage_number':roots.index(current)+1 if current else len(roots),
        'current_stage':current.title if current else 'تکمیل همه مراحل','started_at':min(starts) if starts else None,'ended_at':assignment.ended_at,
        'user_id': assignment.user_id, 'assignment_id': str(assignment.pk), 'name': assignment.user.get_full_name() or assignment.user.username,
        'phone': assignment.user.username, 'active': assignment.user.is_active, 'status': status,
        'passed': passed, 'exempted': exempted, 'total': total, 'next_test': next_test, 'next_test_id': next_test_id,
        'completed_stages': complete, 'total_stages': len(roots), 'outcome': assignment.outcome,
        'assigned_at': assignment.assigned_at, 'last_activity': assignment.last_learning_activity,
    }


def export_csv(rows):
    response = HttpResponse('\ufeff', content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="script-progress.csv"'
    writer = csv.writer(response)
    writer.writerow(['Name', 'Phone', 'Employment', 'Exam status', 'Passed exams', 'Exempt exams',
                     'Total exams', 'Next exam', 'Completed stages', 'Total stages', 'Path outcome',
                     'Assigned at (Tehran)', 'Last activity (Tehran)', 'Current stage','Started at','Ended at','Active days','Average page seconds','Average engaged seconds','Average score','Highest score','Lowest score','Finished attempts','Failed attempts','Unanswered questions'])

    def safe(value):
        return "'" + value if value.lstrip().startswith(('=', '+', '-', '@')) or value.startswith(('\t', '\r', '\n')) else value

    def stamp(value):
        return value.astimezone(TEHRAN).isoformat() if value else ''

    for row in rows:
        writer.writerow([
            safe(row['name']), safe(row['phone']), 'active' if row['active'] else 'ended',
            row['status'], row['passed'], row['exempted'], row['total'], safe(row['next_test'] or ''),
            row['completed_stages'], row['total_stages'], row['outcome'],
            stamp(row['assigned_at']), stamp(row['last_activity']),safe(row['current_stage']),stamp(row.get('started_at')),stamp(row.get('ended_at')),*[row.get(key,'') for key in ['active_days','average_page_seconds','average_engaged_seconds','average_score','highest_score','lowest_score','finished_attempts','failed_attempts','unanswered_questions']],
        ])
    return response


def progress_rows(script, filters):
    children = {}
    for resource in script.resources.only('id', 'parent_id', 'kind', 'title', 'ordering'):
        children.setdefault(resource.parent_id, []).append(resource)
    roots = children.get(None, [])
    tests = [stage for root in roots for stage in (root, *children.get(root.pk, [])) if stage.kind == 'test']
    events = ScriptActivityEvent.objects.filter(assignment_id=OuterRef('pk'))
    last_activity = events.order_by('-created_at', '-pk').values('created_at')[:1]
    assignments = script.assignments.select_related('user').prefetch_related(
        Prefetch('progress', queryset=ScriptResourceProgress.objects.defer('quiz_answers')),
    ).annotate(last_learning_activity=Subquery(last_activity)).order_by('user__first_name', 'user__last_name', 'pk')
    assignments=within_dates(assignments,'user__date_joined',{'start':filters.get('registered_from'),'end':filters.get('registered_to')})
    if filters.get('active'):
        assignments = assignments.filter(user__is_active=filters['active'] == '1')
    if filters.get('outcome'):
        assignments = assignments.filter(outcome=filters['outcome'])
    if filters.get('team'):
        from .personnel_models import TeamMembership
        memberships = TeamMembership.objects.filter(user_id=OuterRef('user_id'), team_id=filters['team'],
            ended_at__isnull=True, team__deleted_at__isnull=True)
        assignments = assignments.filter(Exists(memberships))
    if filters['start'] or filters['end']:
        if filters['date_field'] == 'assigned':
            assignments = within_dates(assignments, 'assigned_at', filters)
        elif filters['date_field'] == 'exam':
            attempts = QuizAttempt.objects.filter(assignment_id=OuterRef('pk'), finished_at__isnull=False)
            assignments = assignments.filter(Exists(within_dates(attempts, 'finished_at', filters)))
        else:
            assignments = assignments.filter(Exists(within_dates(events, 'created_at', filters)))

    search = normalized(filters.get('search', ''))
    selected_status = filters.get('status')
    summary = {status: 0 for status in STATUSES}
    rows = []
    for assignment in assignments.iterator(chunk_size=250):
        if not matches_member(assignment.user, search):
            continue
        row = build_row(assignment, roots, tests)
        if filters.get('next_exam') and row['next_test_id'] != filters['next_exam']:
            continue
        summary[row['status']] += 1
        if not selected_status or row['status'] == selected_status:
            rows.append(row)
    return rows, summary, [{'id': str(test.pk), 'title': test.title} for test in tests]


@api_view(['GET'])
@permission_classes([ScopedAdmin])
def script_progress(request, script_id):
    script = get_object_or_404(Script, pk=script_id)
    serializer = ProgressFilters(data=request.query_params)
    serializer.is_valid(raise_exception=True)
    filters = serializer.validated_data
    rows, summary, exams = progress_rows(script, filters)
    from .personnel_models import Team
    teams = list(Team.objects.filter(deleted_at__isnull=True).order_by('name', 'pk').values('id', 'name')) if not filters.get('export') else []
    from .progress_metrics import performance_metrics
    size=filters['page_size']
    page=min(filters['page'],max(1,(len(rows)+size-1)//size))
    displayed=rows if filters.get('export') else rows[(page-1)*size:page*size]
    metrics=performance_metrics([row['assignment_id'] for row in displayed])
    for row in displayed:
        values=metrics[row['assignment_id']]
        values['started_at']=min([v for v in [row.get('started_at'),values['started_at']] if v]) if row.get('started_at') or values['started_at'] else None
        row.update(values)
        from .performance_highlights import performance_highlight
        row['performance']=performance_highlight(started=bool(row['started_at'] or row['completed_stages'] or row['active_days']),completed=bool(row['total_stages'] and row['completed_stages']==row['total_stages']),average=row['average_score'],failed=row['outcome']=='failed')
    size = filters['page_size']
    page = min(filters['page'], max(1, (len(rows) + size - 1) // size))
    if filters.get('export'):
        response = export_csv(rows)
    else:
        response = Response({'results': rows[(page - 1) * size:page * size], 'count': len(rows), 'summary': summary, 'page': page, 'exams': exams, 'teams': teams})
    response['Cache-Control'] = 'private, no-store'
    return response


@api_view(['GET'])
@permission_classes([ScopedAdmin])
def member_progress(request, script_id, assignment_id):
    assignment = get_object_or_404(
        ScriptAssignment.objects.select_related('script'), pk=assignment_id, script_id=script_id,
    )
    progress = {row.resource_id: row for row in assignment.progress.defer('quiz_answers')}
    activity = {
        row['resource_id']: row
        for row in assignment.activity_events.order_by().values('resource_id').annotate(
            last_activity=Max('created_at'), last_closed_at=Max('created_at', filter=Q(action='close')),
        )
    }
    waived = exemptions(assignment)
    resources = []
    exam_values=exam_totals(assignment)
    for resource in assignment.script.resources.only('id', 'parent_id', 'title', 'kind', 'ordering'):
        row = progress.get(resource.pk)
        resources.append({
            'id': resource.pk, 'parent_id': resource.parent_id, 'title': resource.title, 'kind': resource.kind,
            'state': row.state if row else 'locked', 'exempt': str(resource.pk) in waived,
            'started_at': row.started_at if row else None, 'completed_at': row.completed_at if row else None,
            'last_activity': activity.get(resource.pk, {}).get('last_activity'),
            'last_closed_at': activity.get(resource.pk, {}).get('last_closed_at'),
            'page_seconds': resource_times(assignment,row,resource,exam_values)[1], 'engaged_seconds': resource_times(assignment,row,resource,exam_values)[0],
        })
    return Response({
        'script': assignment.script.title, 'assigned_at': assignment.assigned_at, 'ended_at': assignment.ended_at,
        'outcome': assignment.outcome, 'last_activity': max((row['last_activity'] for row in activity.values()), default=None), 'resources': resources,
    }, headers={'Cache-Control': 'private, no-store'})
