from django.db import migrations

def acknowledge_started(apps,schema_editor):
    Assignment=apps.get_model('learning','ScriptAssignment')
    Progress=apps.get_model('learning','ScriptResourceProgress')
    db=schema_editor.connection.alias
    ids=Progress.objects.using(db).filter(state__in=['in_progress','completed']).values_list('assignment_id',flat=True).distinct()
    for assignment in Assignment.objects.using(db).filter(pk__in=ids,acknowledged_at__isnull=True).iterator():
        progress=Progress.objects.using(db).filter(assignment=assignment)
        if not progress.exclude(state='completed').exists() and progress.count()==assignment.script.resources.using(db).count():
            Assignment.objects.using(db).filter(pk=assignment.pk).update(acknowledged_at=assignment.assigned_at)

class Migration(migrations.Migration):
    dependencies=[('learning','0013_scriptassignment_acknowledged_at_and_more')]
    operations=[migrations.RunPython(acknowledge_started,migrations.RunPython.noop)]
