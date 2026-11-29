"""Audited approval queue for staff changes to administrator-controlled details."""
from pathlib import Path
from datetime import timedelta
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction,IntegrityError
from django.http import FileResponse,Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view,permission_classes
from rest_framework.exceptions import ValidationError,PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from .access import ScopedAdmin,allowed
from .models import UserProfile,ProfileChangeRequest,ProfilePhoneChallenge,OTPChallenge,AuditLog,Notification
from .profile_data import ProfileEdit,LABELS,apply_fields,current_profile_value,lock_admin_fields,refresh_completion,issue_due_penalty
from .otp import session_hash
from .uploads import store_private_upload

FIELDS=set(LABELS)-{'identity_document'}

class Input(serializers.Serializer):
    changes=serializers.JSONField(required=False,default=dict)
    reason=serializers.CharField(max_length=2000,allow_blank=True,required=False,default='')
    identity_document=serializers.FileField(required=False)
    phone_verification_id=serializers.UUIDField(required=False)


def can_review(actor,item):
    return allowed(actor,'accounts',True) and actor.pk!=item.user_id and (not item.user.is_staff or actor.is_superuser)


def pack(item,actor,admin=False):
    original={key:(bool(value) if key=='identity_document' else value) for key,value in item.original_values.items()}
    base='/api/admin/profile-change-requests/' if admin else '/api/profile/change-requests/'
    return {'id':str(item.pk),'user_id':item.user_id,'user_name':item.user.get_full_name() or item.user.username,'changes':item.changes,'original_values':original,'field_labels':LABELS,'reason':item.reason,'status':item.status,'created_at':item.created_at,'reviewed_at':item.reviewed_at,'review_note':item.review_note,'can_review':can_review(actor,item) and item.status=='pending','document_url':base+str(item.pk)+'/document/' if item.document_key else None,'phone_verified':bool(item.phone_verification_id)}


def listing(request,admin=False):
    rows=ProfileChangeRequest.objects.select_related('user')
    if not admin:rows=rows.filter(user=request.user)
    pending=rows.filter(status='pending').count()
    status=request.query_params.get('status','pending' if admin else 'all')
    if status!='all':
        if status not in ProfileChangeRequest.Status.values:raise ValidationError('وضعیت درخواست معتبر نیست.')
        rows=rows.filter(status=status)
    pagination=PageNumberPagination();pagination.page_size=20
    page=pagination.paginate_queryset(rows,request)
    response=pagination.get_paginated_response([pack(item,request.user,admin) for item in page])
    response.data['pending_count']=pending;response['Cache-Control']='private, no-store'
    return response

@api_view(['GET','POST'])
def own_requests(request):
    if request.method=='GET':return listing(request)
    data=Input(data=request.data);data.is_valid(raise_exception=True);values=data.validated_data
    raw=values['changes']
    if not isinstance(raw,dict) or set(raw)-FIELDS:raise ValidationError('فقط اطلاعات پروفایل قابل درخواست است؛ نقش و سطح دسترسی از این مسیر تغییر نمی‌کند.')
    submitted={**raw}
    if values.get('identity_document'):submitted['identity_document']=values['identity_document']
    validator=ProfileEdit(data=submitted,partial=True);validator.is_valid(raise_exception=True)
    new_path=None
    try:
        with transaction.atomic():
            user=get_user_model().objects.select_for_update().get(pk=request.user.pk)
            profile,_=UserProfile.objects.select_for_update().get_or_create(user=user)
            if ProfileChangeRequest.objects.filter(user=user,status='pending').exists():return Response({'detail':'یک درخواست در انتظار بررسی دارید؛ ابتدا منتظر نتیجه بمانید یا آن را لغو کنید.'},status=409)
            changes={key:value for key,value in validator.validated_data.items() if key!='identity_document' and value!=current_profile_value(user,profile,key)}
            marital=changes.get('marital_status',profile.marital_status)
            if marital!='married' and changes.get('children_count') is not None:raise ValidationError({'children_count':'تعداد فرزندان فقط برای وضعیت متأهل ثبت می‌شود.'})
            if 'marital_status' in changes and marital!='married' and profile.children_count is not None:changes['children_count']=None
            upload=validator.validated_data.get('identity_document')
            if not changes and not upload:raise ValidationError('حداقل یک تغییر مشخص کنید.')
            proof=None
            if 'phone_number' in changes:
                proof=ProfilePhoneChallenge.objects.select_for_update().filter(pk=values.get('phone_verification_id'),user=user,phone_number=changes['phone_number'],verified_at__isnull=False,expires_at__gt=timezone.now(),profilechangerequest__isnull=True).first()
                if not proof or proof.session_hash!=session_hash(request):raise ValidationError({'phone_number':'ابتدا شماره جدید را در همین مرورگر تأیید کنید.'})
                if get_user_model().objects.filter(username=changes['phone_number']).exclude(pk=user.pk).exists():raise ValidationError({'phone_number':'شماره جدید قبلاً ثبت شده است.'})
            keys=set(changes)|({'identity_document'} if upload else set())
            if 'marital_status' in changes:keys.add('children_count')
            if 'children_count' in changes:keys.add('marital_status')
            originals={key:current_profile_value(user,profile,key) for key in keys}
            key=mime=''
            if upload:
                extension=Path(upload.name).suffix.lower()
                key,new_path=store_private_upload(upload,category='profile-requests',extension=extension)
                mime='image/jpeg' if extension in ('.jpg','.jpeg') else 'image/png' if extension=='.png' else 'image/webp'
                changes['identity_document']=True
            item=ProfileChangeRequest.objects.create(user=user,changes=changes,original_values=originals,reason=values['reason'],document_key=key,document_mime=mime,phone_verification=proof)
            AuditLog.objects.create(actor=user,action='profile_change_requested',object_type='learning.ProfileChangeRequest',object_id=str(item.pk),metadata={'user':user.pk,'fields':sorted(changes)})
    except Exception:
        if new_path:new_path.unlink(missing_ok=True)
        raise
    return Response(pack(item,request.user),status=201,headers={'Cache-Control':'private, no-store'})

@api_view(['GET'])
@permission_classes([ScopedAdmin])
def admin_requests(request):return listing(request,True)

@api_view(['POST'])
def cancel_request(request,pk):
    with transaction.atomic():
        user=get_user_model().objects.select_for_update().get(pk=request.user.pk)
        item=get_object_or_404(ProfileChangeRequest.objects.select_for_update().select_related('user'),pk=pk,user=user)
        if item.status=='cancelled':return Response(pack(item,request.user))
        if item.status!='pending':return Response({'detail':'این درخواست قبلاً بررسی شده است.'},status=409)
        item.status='cancelled';item.reviewed_at=timezone.now();item.save(update_fields=['status','reviewed_at'])
        AuditLog.objects.create(actor=user,action='profile_change_cancelled',object_type='learning.ProfileChangeRequest',object_id=str(item.pk),metadata={'user':user.pk})
    return Response(pack(item,request.user))

@api_view(['POST'])
@permission_classes([ScopedAdmin])
def review_request(request,pk):
    class Decision(serializers.Serializer):
        decision=serializers.ChoiceField(choices=['approve','reject'])
        note=serializers.CharField(max_length=2000,allow_blank=True,required=False,default='')
    data=Decision(data=request.data);data.is_valid(raise_exception=True);decision=data.validated_data
    reference=get_object_or_404(ProfileChangeRequest,pk=pk)
    try:
        with transaction.atomic():
            user=get_user_model().objects.select_for_update().get(pk=reference.user_id)
            profile,_=UserProfile.objects.select_for_update().get_or_create(user=user)
            item=get_object_or_404(ProfileChangeRequest.objects.select_for_update().select_related('user'),pk=pk)
            if not can_review(request.user,item):raise PermissionDenied('تأیید درخواست خودتان یا تغییر اطلاعات مدیران دیگر مجاز نیست.')
            outcome='approved' if decision['decision']=='approve' else 'rejected'
            if item.status==outcome:return Response(pack(item,request.user,True))
            if item.status!='pending':return Response({'detail':'این درخواست قبلاً تعیین تکلیف شده است.'},status=409)
            now=timezone.now()
            if outcome=='approved':
                if any(current_profile_value(user,profile,key)!=value for key,value in item.original_values.items()):return Response({'detail':'اطلاعات پس از ارسال درخواست تغییر کرده است؛ برای جلوگیری از بازنویسی اطلاعات جدید، درخواست تازه لازم است.'},status=409)
                values={key:value for key,value in item.changes.items() if key!='identity_document'}
                validator=ProfileEdit(data=values,partial=True);validator.is_valid(raise_exception=True)
                issue_due_penalty(user,profile)
                phone=values.pop('phone_number',None)
                if phone is not None:
                    user.username=phone;user.save(update_fields=['username'])
                    OTPChallenge.objects.filter(user=user,consumed_at__isnull=True).update(consumed_at=now)
                    ProfilePhoneChallenge.objects.filter(user=user,consumed_at__isnull=True).update(consumed_at=now)
                apply_fields(user,profile,values)
                if item.document_key:
                    root=Path(settings.VIDEO_ROOT).resolve();path=(root/item.document_key).resolve()
                    if not path.is_relative_to(root) or not path.is_file():raise ValidationError('مدرک درخواست‌شده یافت نشد؛ درخواست تازه لازم است.')
                    old_key=profile.identity_key;profile.identity_key=item.document_key;profile.identity_mime=item.document_mime;profile.save()
                    if old_key and old_key!=item.document_key:
                        from .profile_data import delete_private_key
                        transaction.on_commit(lambda:delete_private_key(old_key))
                lock_admin_fields(profile,item.changes)
                refresh_completion(user,profile,start=False)
            item.status=outcome;item.reviewed_at=now;item.reviewed_by=request.user;item.review_note=decision['note'];item.save()
            Notification.objects.get_or_create(dedupe_key='profile-change-result:'+str(item.pk),defaults={'user':user,'kind':'profile_change','title':'نتیجه درخواست اصلاح اطلاعات','body':'درخواست اصلاح اطلاعات شما '+('تأیید و اعمال شد.' if outcome=='approved' else 'رد شد.')})
            AuditLog.objects.create(actor=request.user,action='profile_change_'+outcome,object_type='learning.ProfileChangeRequest',object_id=str(item.pk),metadata={'user':user.pk,'fields':sorted(item.changes)})
    except IntegrityError:return Response({'detail':'شماره تلفن قبلاً ثبت شده یا درخواست هم‌زمان تغییر کرده است؛ دوباره بررسی کنید.'},status=409)
    return Response(pack(item,request.user,True))


def document(request,pk,admin=False):
    item=get_object_or_404(ProfileChangeRequest,pk=pk)
    if not admin and item.user_id!=request.user.pk:raise PermissionDenied()
    root=Path(settings.VIDEO_ROOT).resolve();path=(root/item.document_key).resolve()
    if not item.document_key or not path.is_relative_to(root) or not path.is_file():raise Http404
    response=FileResponse(path.open('rb'),content_type=item.document_mime,filename='requested-identity-document'+path.suffix)
    response['Cache-Control']='private, no-store';response['X-Content-Type-Options']='nosniff';response['Content-Security-Policy']="default-src 'none'; sandbox"
    return response

@api_view(['GET'])
def own_document(request,pk):return document(request,pk)

@api_view(['GET'])
@permission_classes([ScopedAdmin])
def admin_document(request,pk):return document(request,pk,True)
