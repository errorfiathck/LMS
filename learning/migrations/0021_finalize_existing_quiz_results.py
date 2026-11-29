from django.db import migrations
from django.utils import timezone


def finalize_existing(apps, schema_editor):
    Assignment=apps.get_model('learning','ScriptAssignment')
    Progress=apps.get_model('learning','ScriptResourceProgress')
    Event=apps.get_model('learning','ScriptActivityEvent')
    for assignment in Assignment.objects.filter(ended_at__isnull=True).iterator():
        progress=list(Progress.objects.filter(assignment=assignment).select_related('resource'))
        failed=next((p for p in progress if p.resource.kind=='test' and p.failed_attempts>=2 and p.state!='completed'),None)
        roots=[p for p in progress if p.resource.parent_id is None]
        if failed is None and (not roots or not all(p.state=='completed' for p in roots)):
            continue
        outcome='failed' if failed else 'completed'
        ended=timezone.now() if failed else max((p.completed_at for p in roots if p.completed_at),default=timezone.now())
        if failed:
            failed.state='failed'
            for p in progress:
                if p.pk!=failed.pk and p.state in ('available','in_progress'):p.state='stopped'
        for p in progress:
            p.last_heartbeat_at=None;p.last_page_heartbeat_at=None
            p.save(update_fields=['state','last_heartbeat_at','last_page_heartbeat_at'])
        attempts=list(Event.objects.filter(assignment=assignment,action__in=['quiz_passed','quiz_failed']).order_by('created_at','pk'))
        assignment.outcome=outcome;assignment.ended_at=ended
        assignment.result_snapshot={
            'outcome':outcome,'ended_at':ended.isoformat(),'reason':'quiz_attempts_exhausted' if failed else 'all_stages_completed',
            'failed_resource_id':str(failed.resource_id) if failed else None,
            'resources':[{'id':str(p.resource_id),'title':p.resource.title,'kind':p.resource.kind,'state':p.state,'quiz_score':p.quiz_score,'quiz_answers':p.quiz_answers,'failed_attempts':p.failed_attempts,'pass_percent':p.resource.quiz[0].get('pass_percent',80) if p.resource.kind=='test' and p.resource.quiz else None,'engaged_seconds':p.engaged_seconds,'page_seconds':p.page_seconds,'position_seconds':p.position_seconds,'completed_at':p.completed_at.isoformat() if p.completed_at else None} for p in progress],
            'attempts':[{'id':e.pk,'resource_id':str(e.resource_id),'created_at':e.created_at.isoformat(),'passed':e.action=='quiz_passed',**e.metadata} for e in attempts],
        }
        assignment.save(update_fields=['outcome','ended_at','result_snapshot'])
        Event.objects.create(assignment=assignment,resource_id=failed.resource_id if failed else None,action='script_failed' if failed else 'script_completed',metadata={'outcome':outcome,'reason':assignment.result_snapshot['reason'],'backfilled':True})


class Migration(migrations.Migration):
    dependencies=[('learning','0020_scriptassignment_ended_at_scriptassignment_outcome_and_more')]
    operations=[migrations.RunPython(finalize_existing,migrations.RunPython.noop)]
