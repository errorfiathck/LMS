from django.conf import settings
from django.db import migrations

def provision(apps,schema_editor):
    User=apps.get_model(*settings.AUTH_USER_MODEL.split('.'))
    Access=apps.get_model('learning','AdminAccess')
    for user in User.objects.filter(is_staff=True,is_superuser=False).iterator():
        Access.objects.get_or_create(user=user,defaults={'grants':{key:'write' for key in ['accounts','training','messaging','reports']}})

class Migration(migrations.Migration):
    dependencies=[('learning','0025_retain_training_penalties')]
    operations=[migrations.RunPython(provision,migrations.RunPython.noop)]
