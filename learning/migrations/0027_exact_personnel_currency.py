from decimal import Decimal
from django.db import migrations, models


def to_minor_units(apps,schema_editor):
    Record=apps.get_model('learning','PersonnelRecord')
    for row in Record.objects.exclude(amount__isnull=True).iterator():
        Record.objects.filter(pk=row.pk).update(amount_minor=int(Decimal(str(row.amount))*100))

class Migration(migrations.Migration):
    dependencies=[('learning','0026_preserve_existing_admin_scopes')]
    operations=[
        migrations.AddField(model_name='personnelrecord',name='amount_minor',field=models.BigIntegerField(blank=True,null=True,help_text='Hundredths of a toman; exact across SQLite and PostgreSQL')),
        migrations.RunPython(to_minor_units),
        migrations.RemoveConstraint(model_name='personnelrecord',name='personnel_amount_nonnegative'),
        migrations.RemoveField(model_name='personnelrecord',name='amount'),
        migrations.AddConstraint(model_name='personnelrecord',constraint=models.CheckConstraint(condition=models.Q(amount_minor__isnull=True)|models.Q(amount_minor__gte=0),name='personnel_amount_nonnegative')),
    ]
