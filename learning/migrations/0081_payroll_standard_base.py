from django.db import migrations, models


def replace_previous_default(apps, schema_editor):
    PayrollMonth = apps.get_model('learning', 'PayrollMonth')
    AuditLog = apps.get_model('learning', 'AuditLog')
    database = schema_editor.connection.alias
    rows = PayrollMonth.objects.using(database).filter(base_salary=22322550).exclude(
        payment__completed_at__isnull=False,
    )
    for row in rows.iterator(chunk_size=500):
        previous = row.base_salary
        row.base_salary = 21825550
        row.revision += 1
        row.save(using=database, update_fields=['base_salary', 'revision', 'updated_at'])
        AuditLog.objects.using(database).create(
            action='payroll_base_revised', object_type='payroll', object_id=str(row.pk),
            metadata={'user': row.user_id, 'month': row.month,
                      'old_base_salary': previous, 'new_base_salary': row.base_salary},
        )


class Migration(migrations.Migration):
    dependencies = [('learning', '0080_payroll_rewards')]

    operations = [
        migrations.AlterField(
            model_name='payrollmonth',
            name='base_salary',
            field=models.PositiveBigIntegerField(default=21825550),
        ),
        migrations.RunPython(replace_previous_default, migrations.RunPython.noop),
    ]
