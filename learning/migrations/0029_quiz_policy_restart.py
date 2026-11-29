from django.db import migrations

def apply_policy(apps,schema_editor):
    Resource=apps.get_model('learning','ScriptResource')
    Assignment=apps.get_model('learning','ScriptAssignment')
    Progress=apps.get_model('learning','ScriptResourceProgress')
    for assignment in Assignment.objects.filter(outcome='failed').iterator():
        rows=list(Progress.objects.filter(assignment=assignment).select_related('resource').order_by('resource__ordering','resource_id'))
        assignment.result_snapshot={**assignment.result_snapshot,'legacy_restart_snapshot':[{'resource_id':str(p.resource_id),'title':p.resource.title,'state':p.state,'quiz_score':p.quiz_score,'quiz_answers':p.quiz_answers,'failed_attempts':p.failed_attempts,'engaged_seconds':p.engaged_seconds,'page_seconds':p.page_seconds,'position_seconds':p.position_seconds,'questions':p.resource.quiz,'started_at':p.started_at.isoformat() if p.started_at else None,'completed_at':p.completed_at.isoformat() if p.completed_at else None} for p in rows]}
        top=next((p.resource_id for p in rows if not p.resource.parent_id),None)
        child=next((p.resource_id for p in rows if p.resource.parent_id==top),None)
        for p in rows:
            p.state='available' if p.resource_id in [top,child] else 'locked'
            p.engaged_seconds=p.page_seconds=p.position_seconds=0
            p.started_at=p.completed_at=p.last_heartbeat_at=p.last_page_heartbeat_at=None
            p.quiz_score=None;p.quiz_answers=[];p.save()
        assignment.outcome='active';assignment.ended_at=None;assignment.tracking_token=None;assignment.save(update_fields=['outcome','ended_at','tracking_token','result_snapshot'])
    for resource in Resource.objects.filter(kind='test').iterator():
        resource.quiz=[{**q,'pass_percent':75} for q in resource.quiz];resource.save(update_fields=['quiz'])

class Migration(migrations.Migration):
    dependencies=[('learning','0028_scriptresource_quiz_time_limit_seconds_and_more')]
    operations=[migrations.RunPython(apply_policy,migrations.RunPython.noop)]
