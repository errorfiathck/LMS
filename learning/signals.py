from django.db.models.signals import post_save
from django.dispatch import receiver
from .models import Enrollment, Notification

@receiver(post_save, sender=Enrollment, dispatch_uid="learning.enrollment_welcome_notification")
def create_welcome_notification(sender, instance, created, **kwargs):
    if not created:
        return
    Notification.objects.get_or_create(
        dedupe_key=f"welcome:{instance.pk}",
        defaults={
            "user": instance.user,
            "enrollment": instance,
            "kind": "course_assigned",
            "title": "دوره جدید به شما اختصاص یافت",
            "body": f"دوره «{instance.course.title}» در مسیر یادگیری شما قرار گرفت.",
        },
    )

from .models import ScriptPenalty, PersonnelRecord

@receiver(post_save,sender=ScriptPenalty,dispatch_uid='learning.personnel_quiz_penalty')
def retain_personnel_penalty(sender,instance,created,**kwargs):
    if not created:return
    PersonnelRecord.objects.get_or_create(source='learning_penalty',external_id=str(instance.pk),defaults={
        'user_id':instance.assignment.user_id,'kind':'penalty','title':'جریمه آزمون: '+instance.assignment.script.title[:170],
        'occurred_at':instance.created_at,'amount':instance.amount_tomans,'reference':str(instance.assignment_id),
        'details':'جریمه آزمون؛ علت و نتیجه در سابقه تلاش آزمون ثبت شده است.'})


from django.db.models.signals import post_delete
from .profile_models import UserProfile
@receiver(post_delete,sender=UserProfile)
def delete_profile_document(sender,instance,**kwargs):
    from .profile_data import delete_private_key
    from django.db import transaction
    key=instance.identity_key
    if key:transaction.on_commit(lambda:delete_private_key(key))

# Keep legacy personnel-ledger entry points reflected in the inventory too.
from django.db.models.signals import post_save
from .personnel_models import PersonnelRecord, EquipmentItem
@receiver(post_save, sender=PersonnelRecord)
def register_inventory_identity(sender,instance,raw=False,**kwargs):
    if not raw and instance.kind in ('sim','phone') and instance.reference.strip():
        from .equipment_identity import aliases
        if not EquipmentItem.objects.filter(kind=instance.kind,identifier__in=aliases(instance.kind,instance.reference)).exists():
            EquipmentItem.objects.get_or_create(kind=instance.kind,identifier=instance.reference,defaults={'name':instance.title[:200]})

from django.db.models.signals import pre_save
@receiver(pre_save,sender=PersonnelRecord,dispatch_uid='learning.fine_activation')
def fine_activation(sender,instance,raw=False,**kwargs):
    instance._fine_activation=False
    if raw or instance.kind!='penalty' or instance._state.adding:return
    previous=PersonnelRecord.objects.filter(pk=instance.pk).values('status','amount_minor','archived_at').first()
    if previous:
        instance._fine_activation=(previous['status'] in ('pending','rejected') or not previous['amount_minor']) and not previous['archived_at']

@receiver(post_save,sender=PersonnelRecord,dispatch_uid='learning.fine_alerts')
def fine_alerts(sender,instance,created,raw=False,**kwargs):
    if not raw and instance.kind=='penalty':
        from .fine_notifications import sync_fine_alert
        sync_fine_alert(instance,allow_issue=created or getattr(instance,'_fine_activation',False))

from .models import ScriptAssignment
@receiver(post_save, sender=ScriptAssignment, dispatch_uid='learning.daily_stage_rule_start')
def initialize_daily_stage_rule(sender, instance, created, raw=False, **kwargs):
    if created and not raw:
        from .daily_stage_targets import synchronize
        synchronize(instance)
