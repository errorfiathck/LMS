"""Owner-only profile editing and capability-protected personnel details."""
import secrets
from datetime import timedelta
from pathlib import Path
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password, check_password
from django.db import transaction, IntegrityError
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.utils.module_loading import import_string
from django.views.decorators.debug import sensitive_variables
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.response import Response
from .access import ScopedAdmin
from .models import UserProfile, ProfilePhoneChallenge, OTPChallenge, AuditLog
from .profile_data import ProfileEdit, apply_fields, payload, refresh_completion, issue_due_penalty, protected_changes, lock_admin_fields, current_profile_value
from .otp import RequestOTPSerializer, VerifyOTPSerializer, OTPRequestThrottle, OTPVerifyThrottle, session_hash


def profile_response(request, pk=None):
    new_path=None
    try:
        with transaction.atomic():
            user=get_object_or_404(get_user_model().objects.select_for_update(),pk=pk or request.user.pk)
            if pk and request.method=='PATCH' and user.is_staff and user.pk!=request.user.pk and not request.user.is_superuser:
                return Response({'detail':'ویرایش مدیر ارشد مجاز نیست.'},status=403)
            profile,_=UserProfile.objects.select_for_update().get_or_create(user=user)
            issue_due_penalty(user,profile)
            if request.method=='PATCH':
                serializer=ProfileEdit(data=request.data,partial=True,context={'existing_bank_account':profile.bank_account});serializer.is_valid(raise_exception=True)
                values=serializer.validated_data
                blocked=protected_changes(user,profile,values) if pk is None else []
                if blocked:return Response({'detail':'این اطلاعات توسط مدیر ثبت شده است؛ برای تغییر، درخواست اصلاح ارسال کنید.','locked_fields':blocked,'requires_approval':True},status=403)
                if values.get('phone_number',user.username)!=user.username:
                    return Response({'phone_number':['برای تغییر شماره، ابتدا شماره جدید را با کد تأیید کنید.']},status=400)
                admin_fields=[k for k,v in values.items() if k=='identity_document' or v not in ('',None) or v!=current_profile_value(user,profile,k)]
                new_path=apply_fields(user,profile,values)
                if pk is not None:lock_admin_fields(profile,admin_fields)
                AuditLog.objects.create(actor=request.user,action='personal_profile_updated',object_type='auth.User',object_id=str(user.pk),metadata={'fields':sorted(values)})
            refresh_completion(user,profile,start=pk is None)
            result=payload(user,profile,admin=pk is not None)
    except Exception:
        if new_path:new_path.unlink(missing_ok=True)
        raise
    return Response(result,headers={'Cache-Control':'private, no-store'})

@api_view(['GET','PATCH'])
def own_profile(request):return profile_response(request)

@api_view(['GET','PATCH'])
@permission_classes([ScopedAdmin])
def admin_profile(request,pk):return profile_response(request,pk)


def document_response(user_id):
    profile=get_object_or_404(UserProfile,user_id=user_id)
    root=Path(settings.VIDEO_ROOT).resolve();path=(root/profile.identity_key).resolve()
    if not profile.identity_key or not path.is_relative_to(root) or not path.is_file():raise Http404
    response=FileResponse(path.open('rb'),content_type=profile.identity_mime,filename='identity-document'+path.suffix)
    response['Cache-Control']='private, no-store';response['X-Content-Type-Options']='nosniff';response['Content-Security-Policy']="default-src 'none'; sandbox"
    return response

@api_view(['GET'])
def own_document(request):return document_response(request.user.pk)

@api_view(['GET'])
@permission_classes([ScopedAdmin])
def admin_document(request,pk):return document_response(pk)

@api_view(['POST'])
@throttle_classes([OTPRequestThrottle])
@sensitive_variables()
def phone_request(request):
    serializer=RequestOTPSerializer(data=request.data);serializer.is_valid(raise_exception=True)
    phone=serializer.validated_data['phone_number'];now=timezone.now();mode=settings.OTP_MODE
    if mode not in ('development','sms'):return Response({'detail':'سرویس تأیید پیکربندی نشده است.'},status=503)
    binding=session_hash(request)
    with transaction.atomic():
        user=get_user_model().objects.select_for_update().get(pk=request.user.pk)
        if phone==user.username or get_user_model().objects.filter(username=phone).exists():return Response({'detail':'شماره با حساب فعلی یکسان است یا قبلاً استفاده شده است.'},status=400)
        previous=ProfilePhoneChallenge.objects.filter(user=user).order_by('-created_at').first()
        if previous and (now-previous.created_at).total_seconds()<settings.OTP_RESEND_SECONDS:
            return Response({'detail':'برای دریافت مجدد کد کمی صبر کنید.'},status=429)
        ProfilePhoneChallenge.objects.filter(user=user,consumed_at__isnull=True).update(consumed_at=now)
        code=str(100000+secrets.randbelow(900000))
        challenge=ProfilePhoneChallenge.objects.create(user=user,phone_number=phone,code_hash=make_password(code),session_hash=binding,mode=mode,expires_at=now+timedelta(seconds=settings.OTP_TTL_SECONDS))
        if mode=='sms':
            try:import_string(settings.OTP_SMS_SENDER)(phone,code)
            except Exception:
                challenge.consumed_at=now;challenge.save(update_fields=['consumed_at'])
                return Response({'detail':'ارسال کد تأیید انجام نشد. بعداً دوباره تلاش کنید.'},status=503)
    return Response({'challenge_id':str(challenge.pk),'expires_at':challenge.expires_at,'mode':mode,'resend_after':settings.OTP_RESEND_SECONDS},status=202)

@api_view(['POST'])
@throttle_classes([OTPVerifyThrottle])
@sensitive_variables()
def phone_verify(request):
    serializer=VerifyOTPSerializer(data=request.data);serializer.is_valid(raise_exception=True)
    values=serializer.validated_data;now=timezone.now();binding=session_hash(request)
    with transaction.atomic():
        user=get_user_model().objects.select_for_update().get(pk=request.user.pk)
        challenge=ProfilePhoneChallenge.objects.select_for_update().filter(pk=values['challenge_id'],user=user).first()
        if not challenge or not constant_time_compare(challenge.session_hash,binding):return Response({'detail':'درخواست تأیید معتبر نیست.'},status=400)
        if challenge.consumed_at or challenge.expires_at<=now or challenge.attempts>=settings.OTP_MAX_ATTEMPTS or challenge.mode!=settings.OTP_MODE:return Response({'detail':'درخواست منقضی شده است. کد جدید دریافت کنید.','restart_required':True},status=400)
        challenge.attempts+=1
        accepted=challenge.mode=='development' or len(values['code'])==6 and check_password(values['code'],challenge.code_hash)
        if not accepted:
            if challenge.attempts>=settings.OTP_MAX_ATTEMPTS:challenge.consumed_at=now
            challenge.save(update_fields=['attempts','consumed_at'])
            return Response({'detail':'کد تأیید صحیح نیست.','restart_required':bool(challenge.consumed_at)},status=400)
        # Verification proves ownership; only administrator approval changes login.
        challenge.verified_at=now;challenge.consumed_at=now
        challenge.expires_at=now+timedelta(minutes=30)
        challenge.save(update_fields=['attempts','verified_at','consumed_at','expires_at'])
    return Response({'phone_number':challenge.phone_number,'requires_approval':True,'verification_id':str(challenge.pk),'expires_at':challenge.expires_at})

