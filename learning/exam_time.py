"""Confirmed exam presence shared by learning totals and activity reports.

New attempts record bounded server samples. Older attempts are reconstructed only
up to their last confirmed presence, excluding explicit away/interruption spans.
"""
from datetime import datetime, timedelta
from types import SimpleNamespace
from django.utils import timezone
from .models import ScriptActivityEvent


def sample_exam(assignment, progress, attempt, now):
    if attempt.finished_at or attempt.resume_seconds is not None:
        return
    started = assignment.activity_events.filter(action='quiz_started', metadata__attempt_id=str(attempt.pk)).first()
    if not started or not started.metadata.get('presence_tracking'):
        return
    last = assignment.activity_events.filter(action='exam_presence', metadata__attempt_id=str(attempt.pk)).order_by('-created_at','-pk').first()
    left = datetime.fromisoformat(last.metadata['end']) if last else attempt.started_at
    right = min(now, attempt.expires_at)
    # Never infer activity across an outage or hidden tab, even within grace.
    if attempt.away_since is None:
        left = max(left, attempt.last_seen_at, right-timedelta(seconds=15))
        if right > left:
            seconds = (right-left).total_seconds()
            ScriptActivityEvent.objects.create(assignment=assignment, resource=progress.resource,
                action='exam_presence', active_seconds=seconds,
                metadata={'attempt_id':str(attempt.pk),'start':left.isoformat(),'end':right.isoformat(),'page_seconds':seconds})
            progress.engaged_seconds += seconds
            progress.page_seconds += seconds
            progress.save(update_fields=['engaged_seconds','page_seconds'])


def exam_intervals(assignment, now=None):
    now = now or timezone.now()
    events = list(assignment.activity_events.filter(action__in=['quiz_started','exam_presence','quiz_away','quiz_returned','quiz_resumed']).order_by('created_at','pk'))
    by_attempt = {}
    for event in events:
        by_attempt.setdefault(str(event.metadata.get('attempt_id','')), []).append(event)
    result = []
    for attempt in assignment.quiz_attempts.select_related('resource__parent'):
        own = by_attempt.get(str(attempt.pk), [])
        modern = any(e.action=='quiz_started' and e.metadata.get('presence_tracking') for e in own)
        periods = []
        if modern:
            for event in own:
                if event.action=='exam_presence':
                    periods.append((datetime.fromisoformat(event.metadata['start']),datetime.fromisoformat(event.metadata['end'])))
            # Read-only live projection; a subsequent sample covers it once.
            if not attempt.finished_at and attempt.resume_seconds is None and attempt.away_since is None:
                left=max([attempt.last_seen_at,*[right for _,right in periods]])
                periods.append((left,min(now,attempt.expires_at,left+timedelta(seconds=15))))
        else:
            right=min(attempt.finished_at or now,attempt.expires_at,attempt.last_seen_at+timedelta(seconds=15))
            if attempt.away_since:right=min(right,attempt.away_since)
            left=attempt.started_at
            away=False
            for event in own:
                if event.action=='quiz_away':
                    if not away:periods.append((left,min(event.created_at,right)))
                    away=True
                elif event.action in ('quiz_returned','quiz_resumed'):
                    if event.action=='quiz_resumed' and not away:
                        pause=max(0,event.metadata.get('paused_seconds',0))
                        periods.append((left,min(right,event.created_at-timedelta(seconds=pause))))
                    left=event.created_at;away=False
            if not away:periods.append((left,right))
        for index,(left,right) in enumerate(periods):
            left=max(left,attempt.started_at)
            right=min(right,attempt.finished_at or now,now)
            if right>left:
                result.append(SimpleNamespace(pk=f'exam-{attempt.pk}-{index}',start=left,end=right,state='exam',visible=True,resource=attempt.resource,resource_id=attempt.resource_id))
    return result


def exam_totals(assignment):
    values={pk:0 for pk in assignment.quiz_attempts.values_list('resource_id',flat=True)}
    for row in exam_intervals(assignment):
        values[row.resource_id]=values.get(row.resource_id,0)+(row.end-row.start).total_seconds()
    return values


def resource_times(assignment, progress, resource, exam_values=None):
    if resource.kind=='test':
        values=exam_values if exam_values is not None else exam_totals(assignment)
        if resource.pk in values:
            seconds=values[resource.pk]
            return seconds,seconds
    return (progress.engaged_seconds,max(progress.page_seconds,progress.engaged_seconds)) if progress else (0,0)


def assignment_times(assignment):
    exams=exam_totals(assignment)
    interaction=page=content=0
    for row in assignment.progress.select_related('resource').exclude(resource__kind='collection'):
        active,present=resource_times(assignment,row,row.resource,exams)
        interaction+=active;page+=present
        if row.resource.kind not in ('test','quiz'):content+=active
    return {'engaged_seconds':interaction,'page_seconds':page,'content_seconds':content,'exam_seconds':sum(exams.values())}
