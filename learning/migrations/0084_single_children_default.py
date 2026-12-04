from django.db import migrations

def fill_missing(apps,schema_editor):
    apps.get_model('learning','UserProfile').objects.filter(marital_status='single',children_count__isnull=True).update(children_count=0)

class Migration(migrations.Migration):
    dependencies=[('learning','0083_payroll_policy')]
    operations=[migrations.RunPython(fill_missing,migrations.RunPython.noop)]
