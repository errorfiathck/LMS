"""Re-review changed stages without resetting unrelated progress."""
import json
from django.utils import timezone
from .models import ScriptResourceProgress, ScriptActivityEvent, DirectMessage, AuditLog

def signature(resource):
    fields=['telegram_config','title','kind','required','estimated_seconds','quiz_time_limit_seconds','text_content','storage_key','quiz']
    return json.dumps([{k:getattr(r,k) for k in fields} for r in [resource,*resource.children.order_by('ordering','pk')]],sort_keys=True,ensure_ascii=False)

def revision(resource):
    return AuditLog.objects.filter(action='script_step_revised',object_id=str(resource.parent_id or resource.pk)).order_by('-pk').values_list('pk',flat=True).first() or 0

def pending(assignment):
    return assignment.result_snapshot.get('pending_reviews',[])

def exemptions(assignment):
    return assignment.result_snapshot.get('review_exemptions', {})

def review_root(assignment):
    ids=pending(assignment)
    return assignment.script.resources.filter(pk__in=ids,parent__isnull=True).order_by('ordering','pk').first() if ids else None

def retry_stages(assignment, review):
    if not review:
        return []
    return assignment.result_snapshot.get('review_retries', {}).get(str(review.pk), [])

def reconcile_reordered_progress(script, ordered_ids):
    assignments = script.assignments.select_for_update().filter(ended_at__isnull=True)
    for assignment in assignments.iterator():
        if pending(assignment) or assignment.quiz_attempts.filter(finished_at__isnull=True).exists():
            continue
        rows = list(assignment.progress.filter(resource__archived_at__isnull=True).select_related('resource').order_by('resource__ordering', 'resource_id'))
        roots = {str(row.resource_id): row for row in rows if not row.resource.parent_id}
        frontier = next((roots[key] for key in ordered_ids if key in roots and roots[key].state != 'completed'), None)
        if not frontier:
            continue
        first_child = next((row for row in rows if row.resource.parent_id == frontier.resource_id and row.state != 'completed'), None)
        unlocked = {frontier.pk}
        if first_child:
            unlocked.add(first_child.pk)
        changed = []
        for row in rows:
            if row.state not in ('locked', 'available', 'in_progress'):
                continue
            if row.pk in unlocked:
                if row.state != 'locked':
                    continue
                row.state = 'in_progress' if row.started_at else 'available'
            else:
                if row.state == 'locked':
                    continue
                row.state = 'locked'
            row.last_heartbeat_at = row.last_page_heartbeat_at = None
            changed.append(row)
        ScriptResourceProgress.objects.bulk_update(changed, ['state', 'last_heartbeat_at', 'last_page_heartbeat_at'])

def defer_update(assignment, resource):
    deferred = assignment.result_snapshot.get('deferred_reviews', [])
    resource_id = str(resource.pk)
    if resource_id not in deferred:
        assignment.result_snapshot = {**assignment.result_snapshot, 'deferred_reviews': [*deferred, resource_id]}
        assignment.save(update_fields=['result_snapshot'])


def apply_deferred_updates(assignment):
    deferred = assignment.result_snapshot.get('deferred_reviews', [])
    if not deferred or assignment.ended_at:
        return
    assignment.result_snapshot = {**assignment.result_snapshot, 'deferred_reviews': []}
    assignment.save(update_fields=['result_snapshot'])
    resources = assignment.script.resources.filter(pk__in=deferred, parent__isnull=True)
    states = dict(assignment.progress.filter(resource_id__in=deferred).values_list('resource_id', 'state'))
    for resource in resources:
        prepare_update(resource, [assignment], {assignment.pk: states.get(resource.pk)})


def recover_legacy_retry(assignment):
    review = review_root(assignment)
    if not review or review.kind != 'test' or retry_stages(assignment, review):
        return False
    if not assignment.progress.filter(resource=review, state='available').exists():
        return False
    last_change = assignment.activity_events.filter(
        resource=review, action__in=['script_restarted', 'step_update_required'],
    ).order_by('-pk').first()
    if not last_change or last_change.action != 'script_restarted' or not last_change.metadata.get('update_review'):
        return False
    from .quiz_flow import reset_training
    checkpoint = reset_training(assignment, review, review_retry=True)
    ScriptActivityEvent.objects.create(
        assignment=assignment, resource=review, action='script_retry_recovered', metadata=checkpoint,
    )
    return True

def exempt_test_review(assignment, progress, revision_id, actor, now):
    resource_id = str(progress.resource_id)
    assignment.result_snapshot = {
        **assignment.result_snapshot,
        'review_exemptions': {**exemptions(assignment), resource_id: revision_id},
    }
    assignment.save(update_fields=['result_snapshot'])
    progress.state = 'completed'
    progress.completed_at = now
    progress.quiz_score = None
    progress.quiz_answers = []
    progress.save(update_fields=['state', 'completed_at', 'quiz_score', 'quiz_answers'])
    metadata = {'revision': revision_id, 'actor_id': actor.pk}
    ScriptActivityEvent.objects.create(
        assignment=assignment, resource=progress.resource,
        action='step_update_exempted', metadata=metadata,
    )
    AuditLog.objects.create(
        actor=actor, action='step_update_exempted', object_type='script_assignment',
        object_id=str(assignment.pk), metadata={**metadata, 'resource_id': resource_id},
    )

def prepare_update(resource,assignments,old_states):
    now=timezone.now()
    for a in assignments:
        original=old_states.get(a.pk)
        previously_reviewing=str(resource.pk) in pending(a)
        # Keep all untouched stages, including their playback checkpoints.
        children=list(resource.children.all())
        for i,child in enumerate(children):
            ScriptResourceProgress.objects.get_or_create(assignment=a,resource=child,defaults={'state':'available' if i==0 and original!='locked' else 'locked'})
        if original not in ('completed','available','in_progress'):continue
        rows=a.progress.filter(resource_id__in=[resource.pk,*[c.pk for c in children]])
        rows.update(state='locked',page_seconds=0,engaged_seconds=0,position_seconds=0,position_saved_at=None,started_at=None,completed_at=None,last_heartbeat_at=None,last_page_heartbeat_at=None,quiz_score=None,quiz_answers=[])
        a.progress.filter(resource=resource).update(state='available')
        if children:a.progress.filter(resource=children[0]).update(state='available')
        ids=pending(a)
        if str(resource.pk) not in ids:ids.append(str(resource.pk))
        remaining_exemptions = exemptions(a).copy()
        remaining_exemptions.pop(str(resource.pk), None)
        a.result_snapshot={**a.result_snapshot,'pending_reviews':ids,'review_exemptions':remaining_exemptions}
        a.tracking_token=None;a.tracking_sequence=0
        a.save(update_fields=['result_snapshot','tracking_token','tracking_sequence'])
        ScriptActivityEvent.objects.create(assignment=a,resource=resource,action='step_update_required',metadata={'revision':revision(resource),'previous_state':original,'updated_at':now.isoformat()})
        if original=='completed' or previously_reviewing:
            DirectMessage.objects.create(user=a.user,title='به‌روزرسانی مرحله اسکریپت',body=f'مرحله «{resource.title}» در اسکریپت «{resource.script.title}» به‌روزرسانی شده است. لطفاً آن را دوباره مرور کنید'+(' و آزمون را دوباره با موفقیت بگذرانید.' if resource.kind=='test' else '.')+' پیشرفت مراحل دیگر شما حفظ شده است.\nhttps://l.mrmahmudi.ir/')

def preserve_updated_progress(resource, assignments, old_states):
    """Reconcile collection rows without creating a review or rewinding a member."""
    children = list(resource.children.all())
    if not children:
        return
    for assignment in assignments:
        original = old_states.get(assignment.pk, 'locked')
        rows = []
        for child in children:
            progress, _ = ScriptResourceProgress.objects.get_or_create(
                assignment=assignment, resource=child,
                defaults={'state': 'completed' if original == 'completed' else 'locked'},
            )
            rows.append(progress)
        if original in ('available', 'in_progress') and not any(
            row.state in ('available', 'in_progress') for row in rows
        ):
            next_step = next((row for row in rows if row.state == 'locked'), None)
            if next_step:
                next_step.state = 'available'
                next_step.save(update_fields=['state'])
            elif all(row.state == 'completed' for row in rows):
                now = timezone.now()
                assignment.progress.filter(resource=resource).update(state='completed', completed_at=now)
                if not assignment.progress.filter(
                    resource__parent__isnull=True, state__in=['available', 'in_progress'],
                ).exists():
                    from .views import _advance_script_stage
                    _advance_script_stage(assignment, resource, now)


def finish_review(assignment,resource):
    root=resource.parent_id or resource.pk
    ids=pending(assignment)
    if str(root) not in ids:return False
    if assignment.progress.filter(resource_id=root,state='completed').exists():
        ids=[v for v in ids if v!=str(root)]
        retries = assignment.result_snapshot.get('review_retries', {}).copy()
        retries.pop(str(root), None)
        assignment.result_snapshot={**assignment.result_snapshot,'pending_reviews':ids,'review_retries':retries}
        assignment.save(update_fields=['result_snapshot'])
        if str(root) not in exemptions(assignment):
            ScriptActivityEvent.objects.create(assignment=assignment,resource_id=root,action='step_update_reviewed')
        if ids:
            recover_legacy_retry(assignment)
    # Resume original frontier; do not unlock later locked stages prematurely.
    return bool(ids) or assignment.progress.filter(state__in=['available','in_progress']).exclude(resource_id=root).exists()
