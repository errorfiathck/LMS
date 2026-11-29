"""Private account information and session-bound phone-change verification."""
import uuid
from django.conf import settings
from django.db import models

class UserProfile(models.Model):
    user=models.OneToOneField(settings.AUTH_USER_MODEL,on_delete=models.CASCADE,related_name='personal_profile')
    father_name=models.CharField(max_length=150,blank=True)
    birth_certificate_number=models.CharField(max_length=20,blank=True)
    national_id=models.CharField(max_length=10,blank=True)
    education=models.CharField(max_length=200,blank=True)
    address=models.TextField(blank=True,max_length=2000)
    postal_code=models.CharField(max_length=10,blank=True)
    marital_status=models.CharField(max_length=12,blank=True,choices=[('single','مجرد'),('married','متأهل')])
    children_count=models.PositiveSmallIntegerField(null=True,blank=True)
    bank_account=models.CharField(max_length=40,blank=True)
    identity_key=models.CharField(max_length=500,blank=True)
    identity_mime=models.CharField(max_length=30,blank=True)
    completion_started_at=models.DateTimeField(null=True,blank=True)
    completion_due_at=models.DateTimeField(null=True,blank=True,db_index=True)
    completion_cycle=models.UUIDField(default=uuid.uuid4,editable=False)
    completed_at=models.DateTimeField(null=True,blank=True)
    penalty_issued_at=models.DateTimeField(null=True,blank=True)
    account_created_at=models.DateTimeField(null=True,editable=False)
    locked_fields=models.JSONField(default=list,blank=True)
    updated_at=models.DateTimeField(auto_now=True)

    def save(self,*args,**kwargs):
        if self.account_created_at is None and self.user_id:
            self.account_created_at=self.user.date_joined
        super().save(*args,**kwargs)

class ProfilePhoneChallenge(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    user=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    phone_number=models.CharField(max_length=16,db_index=True)
    code_hash=models.CharField(max_length=256)
    session_hash=models.CharField(max_length=64)
    mode=models.CharField(max_length=12)
    attempts=models.PositiveSmallIntegerField(default=0)
    created_at=models.DateTimeField(auto_now_add=True)
    expires_at=models.DateTimeField()
    consumed_at=models.DateTimeField(null=True,blank=True)
    verified_at=models.DateTimeField(null=True,blank=True)

class ProfileChangeRequest(models.Model):
    class Status(models.TextChoices):
        PENDING='pending','در انتظار بررسی'
        APPROVED='approved','تأییدشده'
        REJECTED='rejected','ردشده'
        CANCELLED='cancelled','لغوشده'
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    user=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='profile_change_requests')
    changes=models.JSONField(default=dict)
    original_values=models.JSONField(default=dict)
    reason=models.CharField(max_length=2000,blank=True)
    document_key=models.CharField(max_length=500,blank=True)
    document_mime=models.CharField(max_length=30,blank=True)
    phone_verification=models.OneToOneField(ProfilePhoneChallenge,on_delete=models.SET_NULL,null=True,blank=True)
    status=models.CharField(max_length=12,choices=Status.choices,default=Status.PENDING,db_index=True)
    created_at=models.DateTimeField(auto_now_add=True)
    reviewed_at=models.DateTimeField(null=True,blank=True)
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='reviewed_profile_changes')
    review_note=models.CharField(max_length=2000,blank=True)
    class Meta:
        ordering=['-created_at','-pk']
        constraints=[models.UniqueConstraint(fields=['user'],condition=models.Q(status='pending'),name='one_pending_profile_change_per_user')]
