from django.db import migrations

def require_real_acknowledgment(apps,schema_editor):
    Assignment=apps.get_model('learning','ScriptAssignment')
    Progress=apps.get_model('learning','ScriptResourceProgress')
    Event=apps.get_model('learning','ScriptActivityEvent')
    db=schema_editor.connection.alias
    for assignment in Assignment.objects.using(db).exclude(acknowledged_at=None).iterator():
        if assignment.acknowledged_at!=assignment.assigned_at:
            continue
        if Event.objects.using(db).filter(assignment=assignment,action='path_acknowledged').exists():
            continue
        progress=Progress.objects.using(db).filter(assignment=assignment)
        if progress.exclude(state='completed').exists() or progress.count()!=assignment.script.resources.using(db).count():
            Assignment.objects.using(db).filter(pk=assignment.pk).update(acknowledged_at=None)

class Migration(migrations.Migration):
    dependencies=[('learning','0014_acknowledge_existing_progress')]
    operations=[migrations.RunPython(require_real_acknowledgment,migrations.RunPython.noop)]
