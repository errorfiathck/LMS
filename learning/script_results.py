"""Finalize an assignment once, retaining its outcome and assessment history."""
from .models import ScriptActivityEvent


def finalize_assignment(assignment, outcome, now, resource=None, *, reason=None):
    if assignment.ended_at:
        return
    if outcome == 'failed':
        assignment.progress.filter(resource=resource).update(state='failed',last_heartbeat_at=None,last_page_heartbeat_at=None)
        assignment.progress.filter(state__in=['available','in_progress']).update(state='stopped',last_heartbeat_at=None,last_page_heartbeat_at=None)
    else:
        assignment.progress.update(last_heartbeat_at=None,last_page_heartbeat_at=None)
    attempts=list(assignment.activity_events.filter(action__in=['quiz_passed','quiz_failed']).order_by('created_at','pk'))
    assignment.outcome=outcome
    assignment.ended_at=now
    assignment.result_snapshot={
        'version':1,'script_id':str(assignment.script_id),'script_title':assignment.script.title,'user_id':assignment.user_id,
        'outcome':outcome,'ended_at':now.isoformat(),
        'reason':reason or ('quiz_attempts_exhausted' if outcome=='failed' else 'all_stages_completed'),
        'certificate_deferred_exams':deferred_exams(assignment),
        'curriculum_ids':assignment.result_snapshot.get('curriculum_ids', [str(p.resource_id) for p in assignment.progress.all()]),
        'completion_history':assignment.result_snapshot.get('completion_history', []),
        'review_exemptions':assignment.result_snapshot.get('review_exemptions', {}),
        'admin_restart_revision':assignment.result_snapshot.get('admin_restart_revision', 0),
        'admin_restart_stage':assignment.result_snapshot.get('admin_restart_stage'),
        'failed_resource_id':str(resource.pk) if resource else None,
        'resources':[{'id':str(p.resource_id),'title':p.resource.title,'kind':p.resource.kind,'state':p.state,
                      'parent_id':str(p.resource.parent_id) if p.resource.parent_id else None,'ordering':p.resource.ordering,
                      'questions':p.resource.quiz if p.resource.kind=='test' else [],'started_at':p.started_at.isoformat() if p.started_at else None,
                      'quiz_score':p.quiz_score,'quiz_answers':p.quiz_answers,'failed_attempts':p.failed_attempts,
                      'pass_percent':p.resource.quiz[0].get('pass_percent',80) if p.resource.kind=='test' and p.resource.quiz else None,
                      'engaged_seconds':p.engaged_seconds,'page_seconds':p.page_seconds,'position_seconds':p.position_seconds,
                      'completed_at':p.completed_at.isoformat() if p.completed_at else None}
                     for p in assignment.progress.select_related('resource').order_by('resource__ordering','resource_id')],
        'attempts':[{'id':e.pk,'resource_id':str(e.resource_id),'created_at':e.created_at.isoformat(),'passed':e.action=='quiz_passed',**e.metadata} for e in attempts],
    }
    assignment.save(update_fields=['outcome','ended_at','result_snapshot'])
    ScriptActivityEvent.objects.create(assignment=assignment,resource=resource,action='script_failed' if outcome=='failed' else 'script_completed',metadata={'outcome':outcome,'reason':assignment.result_snapshot['reason']})


def terminal_reply(assignment):
    return {'script_ended':bool(assignment.ended_at),'outcome':assignment.outcome,'ended_at':assignment.ended_at.isoformat() if assignment.ended_at else None}


def deferred_exams(assignment):
    return assignment.result_snapshot.get('certificate_deferred_exams', [])


def certificate_status(assignment, resources, progress):
    deferred = set(deferred_exams(assignment))
    outstanding = [
        str(resource.pk) for resource in resources if resource.kind == 'test'
        and (not (row := progress.get(resource.pk)) or row.state != 'completed'
             or row.quiz_score is None or str(resource.pk) in deferred)
    ]
    stages_complete = all(progress.get(resource.pk) and progress[resource.pk].state == 'completed'
                          for resource in resources if resource.parent_id is None)
    eligible = assignment.outcome == 'completed' and bool(assignment.ended_at) and stages_complete and not outstanding
    return {'eligible': eligible, 'outstanding_exam_ids': outstanding}


def assignment_resources(assignment, resources, progress):
    """A finished assignment keeps the curriculum it actually completed."""
    pinned=assignment.result_snapshot.get('curriculum_ids')
    if pinned is not None:
        return [resource for resource in resources if str(resource.pk) in set(pinned)]
    if not assignment.ended_at:
        return resources
    saved=assignment.result_snapshot.get('resources', [])
    ids={str(row['id']) for row in saved if row.get('id')} if saved else {str(pk) for pk in progress}
    return [resource for resource in resources if str(resource.pk) in ids]
