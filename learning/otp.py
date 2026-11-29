"""Session-bound, expiring OTP challenges; SMS delivery is an injectable adapter."""
import secrets
import unicodedata
from datetime import timedelta
from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.contrib.auth.hashers import make_password, check_password
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac, constant_time_compare
from django.utils.module_loading import import_string
from django.views.decorators.debug import sensitive_variables
from rest_framework import permissions, serializers
from rest_framework.decorators import api_view, permission_classes, authentication_classes, throttle_classes
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from drf_spectacular.utils import extend_schema
from .authentication import CsrfEnforcingAuthentication
from .models import OTPChallenge, AuditLog
from .phones import normalize_phone_number


def numeric_text(value):
    if not isinstance(value, str) or not value or not value.isdecimal():
        return None
    return ''.join(str(unicodedata.decimal(c)) for c in value)

class RequestOTPSerializer(serializers.Serializer):
    phone_number = serializers.CharField(max_length=15, trim_whitespace=False)
    def validate_phone_number(self, value):
        digits = numeric_text(value)
        phone = normalize_phone_number(digits) if digits else None
        if not phone:
            raise serializers.ValidationError('شماره تلفن معتبر و فقط با ارقام وارد کنید؛ مانند 09123456789.')
        return phone

class VerifyOTPSerializer(serializers.Serializer):
    challenge_id = serializers.UUIDField()
    code = serializers.CharField(max_length=12, trim_whitespace=False)
    def validate_code(self, value):
        digits = numeric_text(value)
        if not digits:
            raise serializers.ValidationError('کد ورود باید فقط شامل ارقام باشد.')
        return digits

class OTPRequestThrottle(SimpleRateThrottle):
    scope = 'otp_request'
    def get_cache_key(self, request, view):
        return self.cache_format % {'scope':self.scope, 'ident':self.get_ident(request)}
class OTPVerifyThrottle(OTPRequestThrottle):
    scope = 'otp_verify'

def unconfigured_sms_sender(phone_number, code):
    """Configure OTP_SMS_SENDER with a callable (E.164 phone, plaintext code)."""
    raise RuntimeError('SMS sender has not been configured')

def session_hash(request):
    if not request.session.session_key:
        request.session.create()
    return salted_hmac('otp-browser-session', request.session.session_key).hexdigest()

@extend_schema(request=RequestOTPSerializer)
@api_view(['POST'])
@permission_classes([permissions.AllowAny])
@authentication_classes([CsrfEnforcingAuthentication])
@throttle_classes([OTPRequestThrottle])
@sensitive_variables()
def request_otp(request):
    return issue_challenge(request)


@sensitive_variables()
def issue_challenge(request, *, recovery=False):
    data=RequestOTPSerializer(data=request.data);data.is_valid(raise_exception=True)
    phone=data.validated_data['phone_number']
    mode=settings.OTP_MODE
    if recovery and mode!='sms':
        return Response({'detail':'بازیابی گذرواژه از طریق پیامک در دسترس نیست.'},status=503)
    if mode not in ('development','sms'):
        return Response({'detail':'روش ورود پیکربندی نشده است.'},status=503)
    binding=session_hash(request)
    now=timezone.now()
    with transaction.atomic():
        user=get_user_model().objects.select_for_update().filter(username=phone,is_active=True).first()
        previous=OTPChallenge.objects.select_for_update().filter(phone_number=phone).first()
        if previous:
            retry=max(0, int((previous.created_at+timedelta(seconds=settings.OTP_RESEND_SECONDS)-now).total_seconds()+.999))
            if retry:
                return Response({'detail':'برای درخواست دوباره کمی صبر کنید.','retry_after':retry},status=429,headers={'Retry-After':str(retry)})
        # Replace challenges of the same purpose while sharing the SMS cooldown.
        modes=('recovery','reset_ready') if recovery else ('development','sms')
        OTPChallenge.objects.filter(phone_number=phone,consumed_at__isnull=True,mode__in=modes).update(consumed_at=now)
        code=str(100_000+secrets.randbelow(900_000))
        challenge=OTPChallenge.objects.create(user=user,phone_number=phone,code_hash=make_password(code),session_hash=binding,mode='recovery' if recovery else mode,expires_at=now+timedelta(seconds=settings.OTP_TTL_SECONDS))
        if mode=='sms' and user:
            try:
                import_string(settings.OTP_SMS_SENDER)(phone,code)
            except Exception as error:
                from .ippanel import SMSDeliveryError
                from django.core.exceptions import ImproperlyConfigured
                reason=error.reason if isinstance(error,SMSDeliveryError) else 'configuration_error' if isinstance(error,ImproperlyConfigured) else 'unexpected_error'
                AuditLog.objects.create(actor=None,action='otp_sms_failed',object_type='auth.User',object_id=str(user.pk),metadata={'challenge_id':str(challenge.pk),'reason':reason,'http_status':getattr(error,'status',None),'provider_code':getattr(error,'provider_code',None)})
                # A provider may accept a send before the connection times out.
                # Never allow immediate retries to duplicate deliveries or charges.
                challenge.consumed_at=timezone.now()
                challenge.save(update_fields=['consumed_at'])
                detail='اعتبار سرویس پیامک کافی نیست. لطفاً با مدیر سامانه تماس بگیرید.' if reason=='insufficient_credit' else 'ارسال پیامک انجام نشد. لطفاً بعداً دوباره تلاش کنید.'
                return Response({'detail':detail,'retry_after':settings.OTP_RESEND_SECONDS,'restart_required':True},status=503,headers={'Retry-After':str(settings.OTP_RESEND_SECONDS)})
    return Response({'challenge_id':str(challenge.pk),'expires_at':challenge.expires_at,'resend_after':settings.OTP_RESEND_SECONDS,'mode':mode,'code_length':6 if mode=='sms' else None,'detail':'اگر حساب فعالی با این شماره وجود داشته باشد، می‌توانید مرحله ورود را ادامه دهید.'},status=202)

@extend_schema(request=VerifyOTPSerializer)
@api_view(['POST'])
@permission_classes([permissions.AllowAny])
@authentication_classes([CsrfEnforcingAuthentication])
@throttle_classes([OTPVerifyThrottle])
@sensitive_variables()
def verify_otp(request):
    return verify_challenge(request)


@sensitive_variables()
def verify_challenge(request, *, recovery=False):
    data=VerifyOTPSerializer(data=request.data);data.is_valid(raise_exception=True)
    values=data.validated_data
    binding=session_hash(request)
    now=timezone.now()
    with transaction.atomic():
        challenge=OTPChallenge.objects.select_for_update().filter(pk=values['challenge_id']).first()
        if not challenge or not constant_time_compare(challenge.session_hash,binding):
            return Response({'detail':'درخواست ورود معتبر نیست. دوباره کد دریافت کنید.'},status=400)
        if challenge.consumed_at or challenge.expires_at<=now or challenge.attempts>=settings.OTP_MAX_ATTEMPTS or challenge.mode!=('recovery' if recovery else settings.OTP_MODE) or recovery and settings.OTP_MODE!='sms':
            return Response({'detail':'این درخواست منقضی یا استفاده شده است. دوباره کد دریافت کنید.','restart_required':True},status=400)
        challenge.attempts+=1
        user=get_user_model().objects.select_for_update().filter(pk=challenge.user_id,is_active=True).first()
        accepted=bool(user) and user.username==challenge.phone_number and (challenge.mode=='development' or len(values['code'])==6 and check_password(values['code'],challenge.code_hash))
        if not accepted:
            if challenge.attempts>=settings.OTP_MAX_ATTEMPTS: challenge.consumed_at=now
            challenge.save(update_fields=['attempts','consumed_at'])
            return Response({'detail':'کد یا حساب کاربری معتبر نیست.','restart_required':challenge.attempts>=settings.OTP_MAX_ATTEMPTS},status=400)
        if recovery:
            challenge.mode='reset_ready'
            challenge.expires_at=now+timedelta(seconds=settings.OTP_TTL_SECONDS)
            challenge.save(update_fields=['mode','attempts','expires_at'])
            return Response({'expires_at':challenge.expires_at})
        challenge.consumed_at=now;challenge.save(update_fields=['attempts','consumed_at'])
        login(request,user,backend='django.contrib.auth.backends.ModelBackend')
        get_user_model().objects.filter(pk=user.pk).update(last_login=now)
        AuditLog.objects.create(actor=user,action='otp_login',object_type='auth.User',object_id=str(user.pk),metadata={'mode':challenge.mode})
    from .profile_data import profile_status
    profile_status(user)
    return Response({'id':user.pk,'username':user.username,'first_name':user.first_name,'last_name':user.last_name,'full_name':user.get_full_name(),'is_staff':user.is_staff,'is_superuser':user.is_superuser})
