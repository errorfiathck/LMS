"""Server-timed training sessions and daily, work-shift break accounting."""
from datetime import datetime, time, timedelta
import math
from types import SimpleNamespace

from django.db import transaction
from django.db.models import Sum, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .access import ScopedAdmin
from .iranian_dates import TEHRAN, jalali_string, parse_jalali
from .models import (
    AttendancePolicy, ScriptAssignment, ScriptActivityEvent, ScriptResource,
    TrainingPresence, TrainingTimeInterval, AuditLog,
)
from .script_policy import policy_for

BREAK_STATES = ('paused', 'idle', 'away')
INPUT_STATES = ('active', 'paused', 'idle', 'away', 'buffering', 'background_audio', 'audio_suspended')
STATES = (*INPUT_STATES, 'note_taking', 'disconnected', 'exam')
NOTE_WINDOW = timedelta(minutes=10)
NOTE_MAX_PAUSE = 120
NOTE_MIN_CYCLES = 3


def day_bounds(day):
    start = datetime.combine(day, time.min, TEHRAN)
    return start, start + timedelta(days=1)


def work_seconds(start, end, shift_time):
    total = 0
    day = start.astimezone(TEHRAN).date() - timedelta(days=1)
    while day <= end.astimezone(TEHRAN).date():
        shift = datetime.combine(day, shift_time, TEHRAN)
        total += max(0, (min(end, shift + timedelta(hours=8)) - max(start, shift)).total_seconds())
        day += timedelta(days=1)
    return total


def append_interval(presence, start, end, state, visible, shift_time):
    """Merge contiguous samples without crossing a Tehran civil date."""
    while start < end:
        _, midnight = day_bounds(start.astimezone(TEHRAN).date())
        right = min(end, midnight)
        seconds = work_seconds(start, right, shift_time)
        previous = presence.assignment.time_intervals.first()
        if (state != 'away' and previous and previous.end == start and previous.state == state
                and previous.visible == visible and previous.resource_id == presence.resource_id
                and previous.start.astimezone(TEHRAN).date() == start.astimezone(TEHRAN).date()):
            previous.end = right
            previous.work_seconds += seconds
            previous.save(update_fields=['end', 'work_seconds'])
        else:
            TrainingTimeInterval.objects.create(
                assignment=presence.assignment, resource=presence.resource,
                start=start, end=right, state=state, visible=visible, work_seconds=seconds,
                pause_count=1 if state == 'paused' else 0,
            )
        start = right


def settle(presence, now, shift_time):
    # A lost heartbeat gives no proof of continued activity after the last sample.
    # Only its first 15 seconds can earn interaction/presence time.
    if presence.state == 'stopped':
        return
    boundary = min(now, presence.last_seen + timedelta(seconds=15))
    append_interval(presence, presence.last_seen, boundary, presence.state, presence.visible, shift_time)
    if boundary < now:
        append_interval(presence, boundary, now, 'disconnected', False, shift_time)


def pending_intervals(assignment, now):
    """Project the open session for reports without waiting for the user's return.

    This is read-only: a later pulse persists the same period exactly once.
    """
    presence = TrainingPresence.objects.filter(assignment=assignment).select_related('resource__parent').first()
    if not presence or presence.state == 'stopped':
        return []
    end = min(now, assignment.ended_at) if assignment.ended_at else now
    if end <= presence.last_seen:
        return []
    boundary = min(end, presence.last_seen+timedelta(seconds=15))
    periods = [(presence.last_seen, boundary, presence.state, presence.visible)]
    if boundary < end:
        periods.append((boundary, end, 'disconnected', False))
    rows = []
    for start, right, state, visible in periods:
        while start < right:
            _, midnight = day_bounds(start.astimezone(TEHRAN).date())
            finish = min(right, midnight)
            rows.append(SimpleNamespace(pk=f'live-{start.isoformat()}', start=start, end=finish,
                state=state, visible=visible, resource=presence.resource, resource_id=presence.resource_id))
            start = finish
    return rows


def report_state(row):
    # Old versions merged proven hidden samples with entire offline gaps.
    # Those long away records cannot establish continuous browser presence.
    if row.state != 'away':
        return row.state
    if (row.end-row.start).total_seconds() > 15:
        return 'disconnected'
    if row.start.astimezone(TEHRAN).time()==time.min and getattr(row,'assignment_id',None):
        previous=TrainingTimeInterval.objects.filter(assignment_id=row.assignment_id,resource_id=row.resource_id,state='away',end=row.start).first()
        if previous and (previous.end-previous.start).total_seconds()>15:
            return 'disconnected'
    return 'away'


def record_note_taking(assignment, resource, now, resumed):
    if not resumed or not resource or resource.kind != 'audio':
        return
    row = assignment.time_intervals.filter(resource=resource, state='paused', visible=True, end=now).order_by('-start').first()
    if not row:
        return
    ids=[row.pk]
    beginning=row.start
    while True:
        previous=assignment.time_intervals.filter(resource=resource,state='paused',visible=True,end=beginning).first()
        if not previous:
            break
        beginning=previous.start
        ids.append(previous.pk)
    if not 0 < (row.end-beginning).total_seconds() <= NOTE_MAX_PAUSE:
        return
    ScriptActivityEvent.objects.create(assignment=assignment,resource=resource,action='audio_pause_resumed',
        metadata={'start':beginning.isoformat(),'end':row.end.isoformat(),'interval_ids':ids})
    cycles = list(assignment.activity_events.filter(resource=resource,action='audio_pause_resumed',
        created_at__gte=now-NOTE_WINDOW).order_by('created_at'))
    # A cycle's beginning, not just its resume, must lie inside the window.
    cycles = [event for event in cycles if datetime.fromisoformat(event.metadata['start']) >= now-NOTE_WINDOW]
    if len(cycles) < NOTE_MIN_CYCLES:
        return
    assignment.time_intervals.filter(pk__in=[pk for event in cycles for pk in event.metadata.get('interval_ids',[event.metadata.get('interval_id')])],state='paused').update(state='note_taking',work_seconds=0)
    metadata={'start':cycles[0].metadata['start'],'end':now.isoformat(),'pause_count':len(cycles),
        'rule':'3 short audio pauses in 10 minutes; each at most 120 seconds','classification':'inferred_note_taking'}
    note=assignment.activity_events.filter(resource=resource,action='note_taking',created_at__gte=now-NOTE_WINDOW).first()
    if note:
        note.metadata=metadata
        note.save(update_fields=['metadata'])
    else:
        ScriptActivityEvent.objects.create(assignment=assignment,resource=resource,action='note_taking',metadata=metadata)


def historical_note_cycles(events):
    """Use explicit audio pause/resume pairs; never mistake buffering for notes."""
    pending={}
    cycles={}
    for event in events:
        if not event.resource or event.resource.kind != 'audio':
            continue
        key=event.resource_id
        if event.action=='pause' and event.metadata.get('visible', True) is not False:
            pending.setdefault(key,event.created_at)
        elif event.action in ('play','playing','resume'):
            start=pending.pop(key,None)
            if start and 0 < (event.created_at-start).total_seconds() <= NOTE_MAX_PAUSE:
                cycles.setdefault(key,[]).append((start,event.created_at))
        elif event.action in ('waiting','close','visibility_hidden','open'):
            pending.pop(key,None)
    matched=[]
    for key,items in cycles.items():
        chosen=set()
        for index,(_,end) in enumerate(items):
            group=[i for i in range(index+1) if items[i][0]>=end-NOTE_WINDOW]
            if len(group)>=NOTE_MIN_CYCLES:
                chosen.update(group)
        matched.extend((key,*items[i]) for i in sorted(chosen))
    return matched


@transaction.atomic
def recover_recorded_note_taking(assignment, until):
    """Repair only interval overlaps supported by explicit recorded audio pause/resume cycles."""
    assignment=ScriptAssignment.objects.select_for_update().get(pk=assignment.pk)
    first=assignment.time_intervals.order_by('start').first()
    if not first:
        return 0
    events=assignment.activity_events.filter(created_at__gte=first.start-NOTE_WINDOW,created_at__lt=until,
        action__in=('pause','play','playing','resume','waiting','close','visibility_hidden','open')).select_related('resource').order_by('created_at','pk')
    cycles=historical_note_cycles(events)
    shift=AttendancePolicy.objects.filter(pk=1).values_list('start_time',flat=True).first() or time(10)
    recovered=0
    for resource_id,start,end in cycles:
        resource=assignment.script.resources.get(pk=resource_id)
        rows=list(assignment.time_intervals.filter(resource_id__in=[resource_id,resource.parent_id],
            state__in=('idle','paused'),visible=True,start__lt=end,end__gt=start).select_for_update())
        ids=[]
        for row in rows:
            left,right=max(start,row.start),min(end,row.end)
            original_start,original_end=row.start,row.end
            for a,b in ((original_start,left),(right,original_end)):
                if b>a:
                    TrainingTimeInterval.objects.create(assignment=assignment,resource_id=row.resource_id,
                        start=a,end=b,state=row.state,visible=row.visible,work_seconds=work_seconds(a,b,shift))
            row.start,row.end,row.state,row.work_seconds,row.resource=left,right,'note_taking',0,resource
            row.save(update_fields=['start','end','state','work_seconds','resource'])
            ids.append(row.pk)
            recovered+=(right-left).total_seconds()
        if ids:
            ScriptActivityEvent.objects.create(assignment=assignment,resource=resource,action='note_taking',metadata={
                'start':start.isoformat(),'end':end.isoformat(),'classification':'inferred_note_taking',
                'source':'recorded_media_events_recovery','recovered_interval_ids':ids})
    return recovered


def totals(assignment, now):
    day = now.astimezone(TEHRAN).date()
    start, end = day_bounds(day)
    exam_ids=assignment.quiz_attempts.values_list('resource_id',flat=True)
    rows = assignment.time_intervals.filter(start__gte=start, start__lt=end).exclude(resource_id__in=exam_ids)
    interaction = sum((row.end-row.start).total_seconds() for row in rows.filter(state__in=('active','background_audio')))
    page = sum((row.end-row.start).total_seconds() for row in rows.filter(Q(visible=True)|Q(state__in=('active','background_audio'))))
    shift_time = AttendancePolicy.objects.filter(pk=1).values_list('start_time', flat=True).first() or time(10)
    used = sum(work_seconds(row.start, row.end, shift_time) for row in rows.filter(state__in=BREAK_STATES) if report_state(row) in BREAK_STATES)
    historical=[row for row in historical_heartbeat_rows(assignment,{'start_at':start,'end_at':min(now,end),'state':''}) if row.get('resource_id') not in set(exam_ids)]
    used += sum(row['break_seconds'] for row in historical)
    interaction += sum(row['interaction_seconds'] for row in historical)
    page += sum(row['page_seconds'] for row in historical)
    all_rows = assignment.time_intervals.exclude(resource_id__in=exam_ids)
    total_interaction = sum((row.end-row.start).total_seconds() for row in all_rows.filter(state__in=('active','background_audio')))
    total_page = sum((row.end-row.start).total_seconds() for row in all_rows.filter(Q(visible=True)|Q(state__in=('active','background_audio'))))
    presence = TrainingPresence.objects.filter(assignment=assignment).first()
    if presence:
        # Old monitor baselines included exams completed before monitoring began.
        # Remove their legacy elapsed credit before adding the exam ledger below.
        cutoff=assignment.time_intervals.order_by('start').values_list('start',flat=True).first() or presence.last_seen
        legacy_exam=0
        modern_baseline=assignment.activity_events.filter(action='monitor_baseline_v2').exists()
        for attempt in assignment.quiz_attempts.filter(finished_at__lte=cutoff):
            legacy_exam+=0 if modern_baseline else max(0,(attempt.finished_at-attempt.started_at).total_seconds()-sum(event.metadata.get('paused_seconds',0) for event in assignment.activity_events.filter(action='quiz_resumed',metadata__attempt_id=str(attempt.pk))))
        total_interaction += max(0,presence.baseline_interaction_seconds-legacy_exam)
        total_page += max(0,presence.baseline_page_seconds-legacy_exam,presence.baseline_interaction_seconds-legacy_exam)
    note_seconds=sum((row.end-row.start).total_seconds() for row in rows.filter(state='note_taking'))
    note_seconds+=sum(row['note_taking_seconds'] for row in historical)
    from .exam_time import exam_intervals
    exams=exam_intervals(assignment,now)
    exam_today=sum(max(0,(min(row.end,end)-max(row.start,start)).total_seconds()) for row in exams)
    exam_all=sum((row.end-row.start).total_seconds() for row in exams)
    interaction+=exam_today;page+=exam_today
    total_interaction+=exam_all;total_page+=exam_all
    recorded_break = used
    reset = AuditLog.objects.filter(action='member_break_usage_reset', object_type='script_assignment',
        object_id=str(assignment.pk), created_at__gte=start, created_at__lt=end).order_by('-created_at', '-pk').first()
    if reset:
        # Cut by the reset timestamp, rather than subtracting a frozen total:
        # later note-taking reclassification must not consume future rest credit.
        used = sum(work_seconds(max(row.start, reset.created_at), row.end, shift_time)
            for row in rows.filter(state__in=BREAK_STATES, end__gt=reset.created_at)
            if report_state(row) in BREAK_STATES)
        for row in historical:
            if row['end'] > reset.created_at:
                work = work_seconds(row['start'], row['end'], shift_time)
                if work:
                    used += work_seconds(max(row['start'], reset.created_at), row['end'], shift_time) * row['break_seconds']/work
    reset_credit = max(0, recorded_break-used)
    allowance = policy_for(assignment.script, assignment)['break_minutes'] * 60
    return {
        'date': jalali_string(now), 'server_now': now,
        'interaction_seconds': interaction, 'page_seconds': page,
        'total_interaction_seconds': total_interaction, 'total_page_seconds': total_page,
        'note_taking_seconds':note_seconds,
        'recorded_break_seconds': recorded_break, 'reset_credit_seconds': reset_credit,
        'break_seconds': used, 'break_allowance_seconds': allowance,
        'remaining_seconds': max(0, allowance-used),
        'warning': used > 0 and used >= allowance * .75,
        'exhausted': used >= allowance,
    }


class PulseInput(serializers.Serializer):
    session_id = serializers.UUIDField()
    sequence = serializers.IntegerField(min_value=1, max_value=9_007_199_254_740_991)
    resource_id = serializers.UUIDField(required=False, allow_null=True)
    state = serializers.ChoiceField(choices=INPUT_STATES)
    visible = serializers.BooleanField()
    claim = serializers.BooleanField(default=False)
    media_event = serializers.ChoiceField(choices=('play','playing','pause','waiting','ended'), required=False)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def monitoring_summary(request):
    assignments = ScriptAssignment.objects.filter(
        user=request.user, script__is_published=True, script__archived_at__isnull=True,
        ended_at__isnull=True,
    ).select_related('script')
    return Response({'incomplete': assignments.exists()}, headers={'Cache-Control': 'private, no-store'})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@transaction.atomic
def pulse(request, assignment_id):
    data = PulseInput(data=request.data)
    data.is_valid(raise_exception=True)
    values = data.validated_data
    assignment = get_object_or_404(
        ScriptAssignment.objects.select_for_update().select_related('script'),
        pk=assignment_id, user=request.user, script__is_published=True,
    )
    if not assignment.acknowledged_at:
        return Response({'detail': 'ثبت زمان این مسیر فعال نیست.'}, status=409)
    resource = None
    if values.get('resource_id'):
        resource = get_object_or_404(assignment.script.resources, pk=values['resource_id'])
        from .script_visibility import can_view
        if not can_view(assignment, resource) or not assignment.progress.filter(resource=resource).exclude(state='locked').exists():
            return Response({'detail': 'این مرحله قابل مشاهده نیست.'}, status=403)
    if values['state'] in ('background_audio','audio_suspended') and (not resource or resource.kind not in ('audio','video') or values['visible']):
        return Response({'detail': 'وضعیت صوت پس‌زمینه معتبر نیست.'}, status=400)
    now = timezone.now()
    shift_time = AttendancePolicy.objects.filter(pk=1).values_list('start_time', flat=True).first() or time(10)
    presence = TrainingPresence.objects.select_for_update().filter(assignment=assignment).first()
    if assignment.ended_at:
        if presence and presence.state != 'stopped':
            settle(presence, min(now, assignment.ended_at), shift_time)
            presence.last_seen = now
            presence.state = 'stopped'
            presence.visible = False
            presence.save(update_fields=['last_seen', 'state', 'visible'])
        return Response({'detail': 'ثبت زمان این مسیر پایان یافته است.'}, status=409)
    resumed=bool(presence and presence.state=='paused' and presence.resource_id==getattr(resource,'pk',None)
        and (values['state']=='active' or values.get('media_event') in ('play','playing')) and values['visible'] and (now-presence.last_seen).total_seconds()<=15)
    if presence:
        if presence.session_id != values['session_id']:
            if not values['claim'] or (now-presence.last_seen).total_seconds() < 20 and presence.state != 'away':
                return Response({'detail': 'ثبت زمان در برگه دیگری فعال است.'}, status=409)
        elif values['sequence'] <= presence.sequence:
            return Response({**totals(assignment, now), 'stale': True})
        settle(presence, now, shift_time)
    else:
        baseline = assignment.progress.exclude(resource__kind__in=['collection','test']).aggregate(
            interaction=Sum('engaged_seconds'), page=Sum('page_seconds'),
        )
        ScriptActivityEvent.objects.create(assignment=assignment,action='monitor_baseline_v2')
        presence = TrainingPresence(assignment=assignment, last_seen=now,
            baseline_interaction_seconds=baseline['interaction'] or 0,
            baseline_page_seconds=baseline['page'] or 0)
    presence.session_id = values['session_id']
    presence.sequence = values['sequence']
    presence.resource = resource
    presence.state = values['state'] if values['visible'] or values['state'] in ('background_audio','audio_suspended','buffering') else 'away'
    presence.visible = values['visible']
    presence.last_seen = now
    presence.save()
    record_note_taking(assignment,resource,now,resumed)
    result = totals(assignment, now)
    if result['warning']:
        start, end = day_bounds(now.astimezone(TEHRAN).date())
        if not assignment.activity_events.filter(action='break_warning', created_at__gte=start, created_at__lt=end).exists():
            ScriptActivityEvent.objects.create(
                assignment=assignment, resource=resource, action='break_warning',
                metadata={'break_seconds': result['break_seconds'], 'allowance_seconds': result['break_allowance_seconds']},
            )
    return Response({**result, 'state': presence.state, 'visible': presence.visible},
                    headers={'Cache-Control': 'private, no-store'})


class ReportInput(serializers.Serializer):
    start = serializers.CharField(max_length=10, required=False, allow_blank=True)
    end = serializers.CharField(max_length=10, required=False, allow_blank=True)
    from_time = serializers.TimeField(default=time.min)
    to_time = serializers.TimeField(default=time(23, 59, 59, 999999))
    resource = serializers.UUIDField(required=False)
    state = serializers.ChoiceField(choices=('', *STATES), default='')
    page = serializers.IntegerField(min_value=1, default=1)

    def validate(self, data):
        today = timezone.now().astimezone(TEHRAN).date()
        start = parse_jalali(data['start']).date() if data.get('start') else today
        end = parse_jalali(data['end']).date() if data.get('end') else start
        if end < start or (end == start and data['from_time'] > data['to_time']):
            raise serializers.ValidationError('تاریخ و ساعت پایان باید برابر یا بعد از شروع باشند.')
        data['start_at'] = datetime.combine(start, data['from_time'], TEHRAN)
        data['end_at'] = datetime.combine(end, data['to_time'], TEHRAN)
        if len(str(self.initial_data.get('to_time',''))) == 5:
            data['end_at'] += timedelta(minutes=1, microseconds=-1)
        return data


@api_view(['GET'])
@permission_classes([ScopedAdmin])
def time_report(request, script_id, assignment_id):
    assignment = get_object_or_404(ScriptAssignment, pk=assignment_id, script_id=script_id)
    return build_time_report(request, assignment)


@api_view(['GET'])
@permission_classes([ScopedAdmin])
def profile_time_report(request, pk, assignment_id):
    assignment = get_object_or_404(ScriptAssignment, pk=assignment_id, user_id=pk)
    return build_time_report(request, assignment)


def historical_heartbeat_rows(assignment, filters):
    """Read previously recorded time, only before the dedicated monitor took over.

    Heartbeats contain server-credited interaction and visible-page seconds.
    Media heartbeats explicitly marked not playing establish stopped playback;
    waiting events identify technical buffering, which is excluded from breaks.
    """
    cutoff = assignment.time_intervals.order_by('start').values_list('start', flat=True).first()
    if cutoff is None:
        cutoff = TrainingPresence.objects.filter(assignment=assignment).values_list('last_seen', flat=True).first()
    end_at = min(filters['end_at'], cutoff) if cutoff else filters['end_at']
    if end_at <= filters['start_at']:
        return []
    events = assignment.activity_events.filter(action__in=['heartbeat','waiting','pause','playing','play','resume','open','close','visibility_hidden'],
        created_at__gt=filters['start_at']-timedelta(days=1), created_at__lt=min(end_at+NOTE_WINDOW, cutoff or timezone.now())+timedelta(seconds=15),
    ).select_related('resource__parent').order_by('created_at', 'pk')
    if filters.get('resource'):
        from django.db.models import Q
        events = events.filter(Q(resource_id=filters['resource']) | Q(resource__parent_id=filters['resource']))
    def safe_seconds(value):
        try:
            number = float(value)
            return max(0, min(15, number)) if math.isfinite(number) else 0
        except (TypeError, ValueError, OverflowError):
            return 0
    events=list(events)
    note_cycles=historical_note_cycles(events)
    result = []
    previous_end = None
    playback = {}
    shift_time = AttendancePolicy.objects.filter(pk=1).values_list('start_time', flat=True).first() or time(10)
    for event in events:
        if event.action != 'heartbeat':
            playback[event.resource_id] = 'buffering' if event.action == 'waiting' else 'paused' if event.action == 'pause' else 'active'
            continue
        active = safe_seconds(event.active_seconds)
        page = max(active,safe_seconds((event.metadata or {}).get('page_seconds')))
        span = max(active, page)
        if not span:
            continue
        left = event.created_at-timedelta(seconds=span)
        # Prevent overlapping samples from ever adding the same wall time twice.
        start = max(left, filters['start_at'], previous_end or left)
        end = min(event.created_at, end_at)
        previous_end = max(previous_end or event.created_at, event.created_at)
        if end <= start:
            continue
        stopped_media = (event.resource and event.resource.kind in ('audio','video')
                         and (event.metadata or {}).get('playing') is False and active == 0)
        buffering = stopped_media and playback.get(event.resource_id) == 'buffering'
        state = 'active' if active else 'buffering' if buffering else 'paused' if stopped_media else 'idle'
        note_cycle=next(((left,right) for key,left,right in note_cycles if key==event.resource_id and left<=start and end<=right),None) if state=='paused' else None
        if note_cycle:
            state='note_taking'
        confirmed_break = stopped_media and not buffering and not note_cycle
        if filters['state'] and filters['state'] != state:
            continue
        while start < end:
            _, midnight = day_bounds(start.astimezone(TEHRAN).date())
            right = min(end, midnight)
            fraction = (right-start).total_seconds()/span
            result.append({'id': f'history-{event.pk}-{start.isoformat()}', 'start': start, 'end': right,
                'state': state, 'resource': event.resource.title if event.resource else 'خارج از مرحله',
                'stage': event.resource.parent.title if event.resource and event.resource.parent_id else '',
                'resource_id': event.resource_id, 'seconds': (right-start).total_seconds(),
                'interaction_seconds': active*fraction, 'page_seconds': page*fraction,
                'break_seconds': work_seconds(start,right,shift_time) * page/span if confirmed_break else 0,
                'buffering_seconds': page*fraction if buffering else 0,
                'note_taking_seconds': page*fraction if note_cycle else 0, 'unverified_seconds':0, 'source': 'recorded_heartbeat',
                'note_cycle': (note_cycle[0].isoformat(),note_cycle[1].isoformat()) if note_cycle else None})
            start = right
    # Compact consecutive samples while preserving their credited totals.
    compact = []
    for row in result:
        previous = compact[-1] if compact else None
        if (previous and previous['resource_id'] == row['resource_id'] and previous['state'] == row['state']
                and previous['end'] == row['start']
                and previous['start'].astimezone(TEHRAN).date() == row['start'].astimezone(TEHRAN).date()):
            previous['end'] = row['end']
            for key in ('seconds', 'interaction_seconds', 'page_seconds', 'break_seconds', 'buffering_seconds', 'note_taking_seconds', 'unverified_seconds'):
                previous[key] += row[key]
        else:
            compact.append(row)
    return compact


def build_time_report(request, assignment):
    data = ReportInput(data=request.query_params)
    data.is_valid(raise_exception=True)
    filters = data.validated_data
    rows = assignment.time_intervals.filter(start__lt=filters['end_at'], end__gt=filters['start_at']).select_related('resource__parent')
    if filters.get('resource'):
        # A collection filter includes all of its educational files.
        get_object_or_404(ScriptResource, pk=filters['resource'], script_id=assignment.script_id)
        from django.db.models import Q
        rows = rows.filter(Q(resource_id=filters['resource']) | Q(resource__parent_id=filters['resource']))
    shift_time = AttendancePolicy.objects.filter(pk=1).values_list('start_time', flat=True).first() or time(10)
    summary = {'interaction_seconds': 0, 'page_seconds': 0, 'break_seconds': 0, 'buffering_seconds': 0, 'note_taking_seconds':0, 'unverified_seconds':0}
    daily = {}
    serialized = []
    from .exam_time import exam_intervals
    exam_rows = exam_intervals(assignment)
    # Replace monitor samples for exam resources with the authoritative exam ledger.
    # It also prevents idle/away monitor samples from charging exam absence as rest.
    exam_ids = {a.resource_id for a in assignment.quiz_attempts.all()}
    monitored = [row for row in [*rows, *pending_intervals(assignment, timezone.now())] if row.resource_id not in exam_ids]
    for row in [*monitored, *exam_rows]:
        if filters.get('resource') and row.resource_id != filters['resource'] and (not row.resource or row.resource.parent_id != filters['resource']):
            continue
        state=report_state(row)
        if filters['state'] and state != filters['state']:
            continue
        start = max(row.start, filters['start_at'])
        end = min(row.end, filters['end_at'])
        if end <= start:
            continue
        seconds = (end-start).total_seconds()
        work = work_seconds(start, end, shift_time)
        entry = {'interaction_seconds': seconds if state in ('active','background_audio','exam') else 0,
                 'page_seconds': seconds if row.visible or state in ('active','background_audio','exam') else 0,
                 'break_seconds': work if state in BREAK_STATES else 0,
                 'buffering_seconds': seconds if state == 'buffering' else 0,
                 'note_taking_seconds': seconds if state=='note_taking' else 0,
                 'unverified_seconds': seconds if state=='disconnected' else 0}
        # A single exam may cross midnight; keep daily totals in Tehran dates.
        cursor=start
        while cursor<end:
            _,midnight=day_bounds(cursor.astimezone(TEHRAN).date())
            edge=min(end,midnight)
            fraction=(edge-cursor).total_seconds()/seconds
            day=jalali_string(cursor)
            daily.setdefault(day,dict.fromkeys(summary,0))
            for key,value in entry.items():
                daily[day][key]+=work_seconds(cursor,edge,shift_time) if key=='break_seconds' and state in BREAK_STATES else value*fraction
            cursor=edge
        for key, value in entry.items():
            summary[key] += value
        serialized.append({'id': row.pk, 'start': start, 'end': end, 'state': state,
                           'resource': row.resource.title if row.resource else 'خارج از مرحله',
                           'stage': row.resource.parent.title if row.resource and row.resource.parent_id else '',
                           'seconds': seconds, 'break_seconds': entry['break_seconds']})
    history = [row for row in historical_heartbeat_rows(assignment, filters) if row.get('resource_id') not in exam_ids]
    for row in history:
        day = jalali_string(row['start'])
        daily.setdefault(day, dict.fromkeys(summary, 0))
        for key in summary:
            summary[key] += row[key]
            daily[day][key] += row[key]
    serialized.extend(history)
    serialized.sort(key=lambda row: row['start'], reverse=True)
    offset = (filters['page']-1)*30
    from django.db.models import Q
    notes = assignment.activity_events.filter(
        Q(action__in=['frequent_pauses','break_warning'],created_at__gte=filters['start_at'],created_at__lte=filters['end_at']) |
        Q(action='note_taking',created_at__gte=filters['start_at']-NOTE_WINDOW,created_at__lte=filters['end_at']+NOTE_WINDOW)
    ).select_related('resource')
    if filters.get('resource'):
        notes = notes.filter(Q(resource_id=filters['resource']) | Q(resource__parent_id=filters['resource']))
    note_list=[]
    for row in notes.order_by('-created_at')[:200]:
        if row.action=='note_taking':
            try:
                left=datetime.fromisoformat(row.metadata['start'])
                right=datetime.fromisoformat(row.metadata['end'])
                if right<=filters['start_at'] or left>=filters['end_at']:
                    continue
            except (KeyError,TypeError,ValueError):
                continue
        note_list.append({'id':row.pk,'action':row.action,'at':row.created_at,'stage':row.resource.title if row.resource else '', 'details':row.metadata})
    old_notes={}
    for row in history:
        if row['state']=='note_taking' and row.get('note_cycle'):
            key=(str(row['resource_id']),row['note_cycle'])
            old_notes[key]={'id':'history-note-'+str(key),'action':'note_taking','at':row['note_cycle'][1],'stage':row['resource'],
                'details':{'start':row['note_cycle'][0],'end':row['note_cycle'][1],'classification':'inferred_note_taking'}}
    note_list.extend(old_notes.values())
    return Response({
        'results': serialized[offset:offset+30], 'count': len(serialized),
        'summary': summary, 'days': [{'date': day, **value} for day, value in sorted(daily.items(), reverse=True)],
        'notes': note_list,
        'tracking_started_at': assignment.time_intervals.order_by('start').values_list('start', flat=True).first(),
        'includes_historical_samples': bool(history),
        'work_shift_start': shift_time.strftime('%H:%M'),
        'work_shift_hours': 8,
        'server_now': timezone.now(),
        'range_in_future': filters['start_at'] > timezone.now(),
    }, headers={'Cache-Control': 'private, no-store'})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def own_time_report(request, assignment_id):
    assignment = get_object_or_404(ScriptAssignment, pk=assignment_id, user=request.user, script__is_published=True)
    return build_time_report(request, assignment)
