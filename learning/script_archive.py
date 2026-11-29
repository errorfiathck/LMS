"""Remove an assigned draft from active management without deleting evidence."""
from django.utils import timezone
from .models import ScriptActivityEvent, AuditLog


def archive_script(script, actor):
    now = timezone.now()
    # The caller holds the script lock, as do quiz submissions/deadline workers.
    for assignment in script.assignments.select_for_update():
        for attempt in assignment.quiz_attempts.select_for_update().filter(finished_at__isnull=True):
            attempt.finished_at = now
            attempt.reason = 'script_archived'
            attempt.away_since = None
            attempt.resume_seconds = None
            from .quiz_flow import grade
            counts=grade(attempt.questions,attempt.answers)
            for key in ('correct','wrong','unanswered'):setattr(attempt,key,counts[key])
            attempt.save(update_fields=['finished_at', 'reason', 'away_since','resume_seconds','correct','wrong','unanswered'])
            ScriptActivityEvent.objects.create(assignment=assignment, resource_id=attempt.resource_id,
                action='quiz_archived', metadata={'attempt_id':str(attempt.pk),'reason':'script_archived','no_penalty':True})
        # Clear clock anchors only; scores, answers, counters, states, and outcomes remain intact.
        assignment.progress.update(last_heartbeat_at=None, last_page_heartbeat_at=None)
        ScriptActivityEvent.objects.create(assignment=assignment, action='script_archived', metadata={'title':script.title,'actor_id':actor.pk})
    script.archived_at = now
    script.is_published = False
    script.save(update_fields=['archived_at', 'is_published'])
    AuditLog.objects.create(actor=actor, action='script_archived', object_type='script', object_id=str(script.pk),
        metadata={'title':script.title, 'assignment_count':script.assignments.count(), 'results_preserved':True})
