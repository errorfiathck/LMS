"""Personnel ledgers: dated records, retained evidence and explicit access policies."""
import uuid
from decimal import Decimal
from django.conf import settings
from django.db import models
from django.db.models import Q

class Team(models.Model):
    name=models.CharField(max_length=120)
    active=models.BooleanField(default=True)
    deleted_at=models.DateTimeField(null=True,blank=True)
    class Meta:
        ordering=['name','pk']
        constraints=[models.UniqueConstraint(fields=['name'],condition=Q(deleted_at__isnull=True),name='unique_current_team_name')]

class TeamMembership(models.Model):
    user=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='team_memberships')
    team=models.ForeignKey(Team,on_delete=models.PROTECT,related_name='memberships')
    started_at=models.DateTimeField()
    ended_at=models.DateTimeField(null=True,blank=True)
    changed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.SET_NULL,null=True,related_name='+')
    class Meta:
        ordering=['-started_at','-pk']
        constraints=[models.UniqueConstraint(fields=['user','team'],condition=Q(ended_at__isnull=True),name='one_current_membership_per_team')]

class AdminAccess(models.Model):
    user=models.OneToOneField(settings.AUTH_USER_MODEL,on_delete=models.CASCADE,related_name='admin_access')
    grants=models.JSONField(default=dict)
    updated_at=models.DateTimeField(auto_now=True)

class PersonnelRecord(models.Model):
    class Kind(models.TextChoices):
        SALARY='salary','حقوق'; PAYMENT='payment','پرداخت'; PAYSLIP='payslip','فیش حقوقی'; RECEIPT='receipt','رسید'
        CONTRACT='contract','قرارداد استخدام'; AGREEMENT='agreement','تعهد و توافق'; PROMISSORY='promissory','سفته'; CHECK='check','چک'
        DESK='desk','میز'; CHAIR='chair','صندلی'; SIM='sim','سیم‌کارت'; PHONE='phone','گوشی'; INSTAGRAM='instagram','دسترسی اینستاگرام'
        PENALTY='penalty','جریمه'; TARDINESS='tardiness','تأخیر'; ATTENDANCE='attendance','حضور'; LEAVE='leave','مرخصی'
        SALE='sale','فروش'
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    user=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='personnel_records')
    kind=models.CharField(max_length=20,choices=Kind.choices)
    title=models.CharField(max_length=200)
    occurred_at=models.DateTimeField(db_index=True)
    ended_at=models.DateTimeField(null=True,blank=True)
    period=models.CharField(max_length=7,blank=True,help_text='Gregorian payroll month YYYY-MM')
    amount_minor=models.BigIntegerField(null=True,blank=True,help_text='Hundredths of a toman; exact across SQLite and PostgreSQL')
    minutes=models.PositiveIntegerField(default=0)
    reference=models.CharField(max_length=200,blank=True)
    status=models.CharField(max_length=20,default='active',choices=[('active','فعال'),('closed','بسته'),('pending','در انتظار'),('approved','تأیید'),('rejected','رد')])
    details=models.TextField(blank=True)
    archived_at=models.DateTimeField(null=True,blank=True)
    created_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.SET_NULL,null=True,related_name='+')
    created_at=models.DateTimeField(auto_now_add=True)
    updated_at=models.DateTimeField(auto_now=True)
    source=models.CharField(max_length=80,blank=True)
    external_id=models.CharField(max_length=160,blank=True)
    def save(self,*args,**kwargs):
        if self.kind=='penalty':
            from django.db import transaction
            # The fine and its notification/outbox commit or roll back together.
            with transaction.atomic():return super().save(*args,**kwargs)
        return super().save(*args,**kwargs)

    @property
    def amount(self):
        return Decimal(self.amount_minor).scaleb(-2) if self.amount_minor is not None else None

    @amount.setter
    def amount(self,value):
        self.amount_minor=int(Decimal(str(value))*100) if value is not None else None

    class Meta:
        ordering=['-occurred_at','-created_at','-pk']
        indexes=[models.Index(fields=['user','kind','occurred_at'])]
        constraints=[
            models.CheckConstraint(condition=Q(amount_minor__isnull=True)|Q(amount_minor__gte=0),name='personnel_amount_nonnegative'),
            models.CheckConstraint(condition=Q(ended_at__isnull=True)|Q(ended_at__gte=models.F('occurred_at')),name='personnel_valid_interval'),
            models.UniqueConstraint(fields=['kind','reference'],condition=Q(kind__in=['sim','phone','desk','chair'],status='active',archived_at__isnull=True),name='one_current_asset_custodian'),
            models.UniqueConstraint(fields=['user','reference'],condition=Q(kind='instagram',status='active',archived_at__isnull=True),name='one_current_instagram_access'),
            models.UniqueConstraint(fields=['source','external_id'],condition=~Q(source='')&~Q(external_id=''),name='personnel_sales_import_identity'),
        ]

class PersonnelAttachment(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    record=models.ForeignKey(PersonnelRecord,on_delete=models.PROTECT,related_name='attachments')
    name=models.CharField(max_length=200)
    storage_key=models.CharField(max_length=300)
    mime_type=models.CharField(max_length=100)
    size=models.PositiveIntegerField()
    created_at=models.DateTimeField(auto_now_add=True)

class PersonnelBroadcast(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    title=models.CharField(max_length=200)
    body=models.TextField()
    channel=models.CharField(max_length=20,choices=[('announcement','اعلان'),('message','پیام')])
    audience=models.JSONField(default=dict)
    sms=models.BooleanField(default=False)
    created_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.SET_NULL,null=True,related_name='+')
    created_at=models.DateTimeField(auto_now_add=True)
    request_key=models.UUIDField(unique=True)

class SMSOutbox(models.Model):
    broadcast=models.ForeignKey(PersonnelBroadcast,on_delete=models.PROTECT,related_name='deliveries')
    user=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    phone=models.CharField(max_length=40)
    status=models.CharField(max_length=20,default='pending')
    attempts=models.PositiveIntegerField(default=0)
    error=models.CharField(max_length=100,blank=True)
    sent_at=models.DateTimeField(null=True)
    class Meta: constraints=[models.UniqueConstraint(fields=['broadcast','user'],name='one_broadcast_sms_per_user')]

class EquipmentItem(models.Model):
    """Inventory identity; custody stays in the existing personnel ledger."""
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    kind=models.CharField(max_length=10,choices=[('sim','سیم‌کارت'),('phone','گوشی')])
    identifier=models.CharField(max_length=200)
    name=models.CharField(max_length=200,blank=True)
    registered_owner=models.CharField(max_length=200,blank=True,default='')
    provider=models.CharField(max_length=100,blank=True,db_default='')
    removed_at=models.DateTimeField(null=True,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering=['identifier','id']
        constraints=[models.UniqueConstraint(fields=['kind','identifier'],name='unique_equipment_identity')]

class EquipmentDocument(models.Model):
    """Documents received for an item before it has a custodian."""
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    item=models.ForeignKey(EquipmentItem,on_delete=models.PROTECT,related_name='documents')
    name=models.CharField(max_length=200)
    storage_key=models.CharField(max_length=300)
    mime_type=models.CharField(max_length=100)
    size=models.PositiveIntegerField()
    created_at=models.DateTimeField(auto_now_add=True)

class MemberBulkAction(models.Model):
    """Immutable receipt for an explicitly confirmed member-list operation."""
    request_key=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    actor=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.SET_NULL,null=True,related_name='+')
    kind=models.CharField(max_length=12,choices=[('sms','SMS'),('penalty','Penalty')])
    payload=models.JSONField()
    recipients=models.JSONField(default=list)
    result=models.JSONField(default=dict)
    created_at=models.DateTimeField(auto_now_add=True)

class EquipmentHistoryEntry(models.Model):
    """Dated notes about an inventory item, including notes recorded on return."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    item = models.ForeignKey(EquipmentItem, on_delete=models.PROTECT, related_name='history_entries')
    occurred_at = models.DateTimeField()
    title = models.CharField(max_length=200)
    details = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-occurred_at', '-created_at', '-pk']

class PenaltyTag(models.Model):
    name=models.CharField(max_length=100,unique=True)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering=['name','pk']
