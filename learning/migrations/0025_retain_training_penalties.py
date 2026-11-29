from django.db import migrations

def retain(apps,schema_editor):
    Record=apps.get_model('learning','PersonnelRecord')
    for p in apps.get_model('learning','ScriptPenalty').objects.select_related('assignment__script').iterator():
        Record.objects.get_or_create(source='learning_penalty',external_id=str(p.pk),defaults={
            'user_id':p.assignment.user_id,'kind':'penalty','title':'جریمه آزمون: '+p.assignment.script.title[:170],
            'occurred_at':p.created_at,'amount':p.amount_tomans,'reference':str(p.assignment_id),
            'details':'پایان مسیر آموزشی پس از دو تلاش ناموفق؛ مبلغ توسط سامانه آموزش ثبت شده است.'})

class Migration(migrations.Migration):
    dependencies=[('learning','0024_personnelrecord_one_current_instagram_access')]
    operations=[migrations.RunPython(retain,migrations.RunPython.noop)]
