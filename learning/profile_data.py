"""Validation, deadline policy and private serialization for account profiles."""
import io
import re
import uuid
from datetime import timedelta
from pathlib import Path
from django.conf import settings
from django.db import transaction
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework import serializers
from .models import UserProfile,PersonnelRecord,AuditLog
from .phones import normalize_phone_number
from .uploads import store_private_upload

FIELDS=['father_name','birth_certificate_number','national_id','education','address','postal_code','marital_status','children_count','bank_account']
LABELS={'first_name':'نام','last_name':'نام خانوادگی','phone_number':'شماره تلفن','father_name':'نام پدر','birth_certificate_number':'شماره شناسنامه','national_id':'کد ملی','education':'مدرک تحصیلی','address':'نشانی محل سکونت','postal_code':'کد پستی','marital_status':'وضعیت تأهل','children_count':'تعداد فرزندان','bank_account':'شماره شبا','identity_document':'تصویر کارت ملی یا شناسنامه'}
def digits(value):return str(value).translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩','01234567890123456789'))

class ProfileFields(serializers.Serializer):
    father_name=serializers.CharField(max_length=150,required=False,allow_blank=True)
    birth_certificate_number=serializers.CharField(max_length=20,required=False,allow_blank=True)
    national_id=serializers.CharField(max_length=10,required=False,allow_blank=True)
    education=serializers.CharField(max_length=200,required=False,allow_blank=True)
    address=serializers.CharField(max_length=2000,required=False,allow_blank=True)
    postal_code=serializers.CharField(max_length=10,required=False,allow_blank=True)
    marital_status=serializers.ChoiceField(choices=['','single','married'],required=False)
    children_count=serializers.IntegerField(min_value=0,max_value=30,allow_null=True,required=False)
    bank_account=serializers.CharField(max_length=40,required=False,allow_blank=True)
    identity_document=serializers.FileField(required=False,write_only=True)
    def validate_national_id(self,value):
        value=digits(value)
        if value and not re.fullmatch(r'[0-9]{10}',value):raise serializers.ValidationError('کد ملی باید ۱۰ رقم باشد.')
        return value
    def validate_postal_code(self,value):
        value=digits(value)
        if value and not re.fullmatch(r'[0-9]{10}',value):raise serializers.ValidationError('کد پستی باید ۱۰ رقم باشد.')
        return value
    def validate_birth_certificate_number(self,value):
        value=digits(value)
        if value and not re.fullmatch(r'[0-9]{1,20}',value):raise serializers.ValidationError('شماره شناسنامه باید فقط شامل ارقام باشد.')
        return value
    def validate_bank_account(self,value):
        from .sheba import normalize_sheba,valid_sheba
        normalized=normalize_sheba(value)
        if normalized and not valid_sheba(normalized):
            # Preserve untouched legacy account numbers while editing other details.
            # New registrations and correction requests never receive this context.
            if value and value==self.context.get('existing_bank_account'):return value
            raise serializers.ValidationError('شماره شبای معتبر وارد کنید: IR به‌همراه ۲۴ رقم؛ شماره حساب یا کارت پذیرفته نیست.')
        return normalized
    def validate_identity_document(self,upload):
        if not 0<upload.size<=5_000_000:raise serializers.ValidationError('تصویر باید حداکثر ۵ مگابایت باشد.')
        suffix=Path(upload.name).suffix.lower();header=upload.read(16);upload.seek(0)
        valid={'.jpg':('image/jpeg',header.startswith(b'\xff\xd8\xff')),'.jpeg':('image/jpeg',header.startswith(b'\xff\xd8\xff')),'.png':('image/png',header.startswith(b'\x89PNG\r\n\x1a\n')),'.webp':('image/webp',header.startswith(b'RIFF') and header[8:12]==b'WEBP')}
        mime,match=valid.get(suffix,('',False))
        if not match or upload.content_type not in (mime,'application/octet-stream'):raise serializers.ValidationError('تصویر JPG، PNG یا WebP معتبر انتخاب کنید.')
        try:
            import av
            with av.open(io.BytesIO(upload.read())) as image:
                stream=image.streams.video[0]
                if not 0<stream.codec_context.width*stream.codec_context.height<=12_000_000:raise ValueError()
                next(image.decode(stream))
        except Exception:raise serializers.ValidationError('محتوای تصویر قابل خواندن نیست یا ابعاد آن بیش از حد بزرگ است.') from None
        finally:upload.seek(0)
        return upload

class ProfileEdit(ProfileFields):
    first_name=serializers.CharField(max_length=150,required=False,allow_blank=True)
    last_name=serializers.CharField(max_length=150,required=False,allow_blank=True)
    phone_number=serializers.CharField(max_length=40,required=False)
    def validate_phone_number(self,value):
        value=normalize_phone_number(value)
        if not value:raise serializers.ValidationError('شماره تلفن معتبر وارد کنید.')
        return value

def missing_fields(user,profile):
    missing=[key for key in ['first_name','last_name'] if not getattr(user,key).strip()]
    if not normalize_phone_number(user.username):missing.append('phone_number')
    missing += [key for key in FIELDS if key!='children_count' and not getattr(profile,key)]
    if profile.marital_status=='married' and profile.children_count is None:missing.append('children_count')
    if not profile.identity_key:missing.append('identity_document')
    return missing

def refresh_completion(user,profile,start=False,now=None):
    now=now or timezone.now();missing=missing_fields(user,profile)
    if not missing:
        if not profile.completed_at:profile.completed_at=now
        profile.completion_due_at=None
    else:
        if profile.completed_at:
            profile.completed_at=None;profile.completion_started_at=None;profile.completion_due_at=None;profile.penalty_issued_at=None;profile.completion_cycle=uuid.uuid4()
        if start and not profile.completion_due_at:
            profile.completion_started_at=now;profile.completion_due_at=now+timedelta(hours=24)
    profile.save()
    return missing

def issue_due_penalty(user,profile,now=None):
    now=now or timezone.now()
    if not user.is_active or profile.penalty_issued_at or not profile.completion_due_at or profile.completion_due_at>now or not missing_fields(user,profile):return False
    _,created=PersonnelRecord.objects.get_or_create(source='profile_completion',external_id=str(profile.completion_cycle),defaults={'user':user,'kind':'penalty','title':'عدم تکمیل اطلاعات حساب در مهلت ۲۴ ساعت','occurred_at':profile.completion_due_at,'amount':250000,'details':'جریمه عدم تکمیل اطلاعات حساب در مهلت ۲۴ ساعت از نخستین ورود ناقص.'})
    profile.penalty_issued_at=now;profile.save(update_fields=['penalty_issued_at'])
    if created:AuditLog.objects.create(actor=None,action='profile_completion_penalty',object_type='auth.User',object_id=str(user.pk),metadata={'user':user.pk,'amount_tomans':250000,'cycle':str(profile.completion_cycle)})
    return created

def profile_status(user,start=True):
    with transaction.atomic():
        user=get_user_model().objects.select_for_update().get(pk=user.pk)
        profile,_=UserProfile.objects.select_for_update().get_or_create(user=user)
        issue_due_penalty(user,profile);missing=refresh_completion(user,profile,start=start)
        return status_payload(user,profile,missing)

def status_payload(user,profile,missing=None):
    missing=missing if missing is not None else missing_fields(user,profile)
    penalty=PersonnelRecord.objects.filter(source='profile_completion',external_id=str(profile.completion_cycle)).first() if profile.penalty_issued_at else None
    recorded_amount=(penalty.amount or 0) if penalty and not penalty.archived_at and penalty.status!='rejected' else 0
    return {'show_reminder':not user.is_superuser,'recorded_penalty_tomans':recorded_amount,'penalty_removed':bool(profile.penalty_issued_at and penalty and (penalty.archived_at or penalty.status=='rejected')),'complete':not missing,'missing_fields':missing,'missing_labels':[LABELS[k] for k in missing], 'due_at':profile.completion_due_at,'completed_at':profile.completed_at,'penalty_issued_at':profile.penalty_issued_at,'penalty_tomans':250000,'server_now':timezone.now()}

def payload(user,profile,admin=False):
    base=f'/api/admin/users/{user.pk}/personal-profile/' if admin else '/api/profile/'
    return {'account_created_at':profile.account_created_at or user.date_joined,'locked_fields':sorted(set(profile.locked_fields or [])|{'phone_number'}),'first_name':user.first_name,'last_name':user.last_name,'phone_number':user.username,**{key:getattr(profile,key) for key in FIELDS},'identity_document_url':base+'identity-document/' if profile.identity_key else None,'completion':status_payload(user,profile)}

def delete_private_key(key):
    root=Path(settings.VIDEO_ROOT).resolve();path=(root/key).resolve()
    if key and path.is_relative_to(root):
        from .models import ProfileChangeRequest
        if not ProfileChangeRequest.objects.filter(document_key=key).exists():path.unlink(missing_ok=True)

def apply_fields(user,profile,values):
    old_key=profile.identity_key;new_path=None
    try:
        upload=values.get('identity_document')
        if upload:
            key,new_path=store_private_upload(upload,category='identity',extension=Path(upload.name).suffix.lower())
            profile.identity_key=key;profile.identity_mime='image/jpeg' if Path(upload.name).suffix.lower() in ('.jpg','.jpeg') else 'image/png' if Path(upload.name).suffix.lower()=='.png' else 'image/webp'
        for key in FIELDS:
            if key in values:setattr(profile,key,values[key])
        if profile.marital_status!='married':profile.children_count=None
        for key in ('first_name','last_name'):
            if key in values:setattr(user,key,values[key])
        user.save(update_fields=['first_name','last_name']);profile.save()
    except Exception:
        if new_path:new_path.unlink(missing_ok=True)
        raise
    if upload and old_key:transaction.on_commit(lambda:delete_private_key(old_key))
    return new_path

def process_due_profiles():
    count=0
    for user_id in UserProfile.objects.filter(completion_due_at__lte=timezone.now(),completed_at__isnull=True,penalty_issued_at__isnull=True,user__is_active=True).values_list('user_id',flat=True).iterator():
        with transaction.atomic():
            user=get_user_model().objects.select_for_update().filter(pk=user_id,is_active=True).first()
            if not user:continue
            profile=UserProfile.objects.select_for_update().filter(user=user).first()
            if profile:count+=int(issue_due_penalty(user,profile))
    return count


def lock_admin_fields(profile,fields):
    allowed=set(LABELS)
    normalized={'phone_number' if key=='username' else key for key in fields}
    if 'marital_status' in normalized and profile.marital_status!='married':normalized.add('children_count')
    profile.locked_fields=sorted(set(profile.locked_fields or [])|(normalized&allowed))
    profile.save(update_fields=['locked_fields'])


def current_profile_value(user,profile,key):
    if key=='identity_document':return profile.identity_key
    if key=='phone_number':return user.username
    if key in ('first_name','last_name'):return getattr(user,key)
    return getattr(profile,key)


def protected_changes(user,profile,values):
    locked=set(profile.locked_fields or [])|{'phone_number'}
    changed=[key for key,value in values.items() if key in locked and (key=='identity_document' or value!=current_profile_value(user,profile,key))]
    if values.get('marital_status',profile.marital_status)!='married' and profile.children_count is not None and 'children_count' in locked:
        changed.append('children_count')
    return sorted(set(changed))
