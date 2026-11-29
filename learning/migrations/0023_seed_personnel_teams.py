from django.db import migrations

def seed(apps,schema_editor):
    Team=apps.get_model('learning','Team')
    for name in ['فروش','تولید محتوا']:Team.objects.get_or_create(name=name)

class Migration(migrations.Migration):
    dependencies=[('learning','0022_team_adminaccess_personnelbroadcast_personnelrecord_and_more')]
    operations=[migrations.RunPython(seed,migrations.RunPython.noop)]
