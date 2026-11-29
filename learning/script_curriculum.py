"""Extend existing assignments without discarding earned learning progress."""
from .models import ScriptResourceProgress, ScriptActivityEvent
from .script_policy import policy_for


def sync_assignments(script):
    enabled=policy_for(script)['include_new_stages']
    resources=list(script.resources.all())
    all_ids=[str(r.pk) for r in resources]
    for assignment in script.assignments.select_for_update():
        progress={p.resource_id:p for p in assignment.progress.all()}
        if not enabled:
            from .script_results import assignment_resources
            ids=[str(r.pk) for r in assignment_resources(assignment,resources,progress)]
            assignment.result_snapshot={**assignment.result_snapshot,'curriculum_ids':ids}
            assignment.save(update_fields=['result_snapshot'])
            continue
        if assignment.ended_at and assignment.outcome!='completed':
            continue
        added=[]
        for resource in resources:
            row,created=ScriptResourceProgress.objects.get_or_create(assignment=assignment,resource=resource,defaults={'state':'locked'})
            progress[resource.pk]=row
            if created:added.append(str(resource.pk))
        previous_ids=assignment.result_snapshot.get('curriculum_ids')
        if previous_ids is None:
            saved=assignment.result_snapshot.get('resources',[])
            previous_ids=[row['id'] for row in saved if row.get('id')] or [str(pk) for pk in progress if str(pk) not in added]
        assignment.result_snapshot={**assignment.result_snapshot,'curriculum_ids':all_ids}
        from .script_visibility import visible_resource_ids
        visible=visible_resource_ids(assignment,resources)
        unfinished=[r for r in resources if not r.parent_id and progress[r.pk].state!='completed' and (visible is None or r.pk in visible)]
        if assignment.ended_at and not unfinished:
            assignment.result_snapshot={**assignment.result_snapshot,'curriculum_ids':previous_ids}
        if assignment.ended_at and unfinished:
            previous={key:value for key,value in assignment.result_snapshot.items() if key not in ('completion_history','curriculum_ids')}
            previous={**previous,'outcome':assignment.outcome,'ended_at':assignment.ended_at.isoformat()}
            history=assignment.result_snapshot.get('completion_history',[])
            assignment.result_snapshot={**assignment.result_snapshot,'completion_history':[*history,previous]}
            assignment.outcome='active'
            assignment.ended_at=None
            ScriptActivityEvent.objects.create(assignment=assignment,action='script_extended',metadata={'added_resource_ids':added,'previous_completion_preserved':True})
        assignment.save(update_fields=['result_snapshot','outcome','ended_at'])
        # Keep an existing frontier, pending review and running exam exactly where they are.
        if not assignment.ended_at and unfinished and not assignment.result_snapshot.get('pending_reviews') and not assignment.quiz_attempts.filter(finished_at__isnull=True).exists():
            if not assignment.progress.filter(resource__parent__isnull=True,state__in=('available','in_progress')).exists():
                root=unfinished[0]
                row=progress[root.pk]
                row.state='in_progress' if row.started_at else 'available'
                row.save(update_fields=['state'])
                children=[r for r in resources if r.parent_id==root.pk and progress[r.pk].state!='completed']
                if children:
                    child=progress[children[0].pk]
                    child.state='in_progress' if child.started_at else 'available'
                    child.save(update_fields=['state'])


def freeze_before_addition(script):
    """Pin the old curriculum before creating a new stage when propagation is off."""
    if policy_for(script)['include_new_stages']:
        return
    sync_assignments(script)
