from django.conf import settings
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.debug import sensitive_variables
from rest_framework import permissions, serializers
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.response import Response

from .authentication import CsrfEnforcingAuthentication
from .models import AuditLog, OTPChallenge
from .otp import OTPRequestThrottle, OTPVerifyThrottle, issue_challenge, session_hash, verify_challenge
from .phones import normalize_phone_number


class NewPasswordSerializer(serializers.Serializer):
    new_password = serializers.CharField(max_length=1024, trim_whitespace=False, write_only=True)


class ChangePasswordSerializer(NewPasswordSerializer):
    current_password = serializers.CharField(max_length=1024, trim_whitespace=False, write_only=True, required=False)


class ResetPasswordSerializer(NewPasswordSerializer):
    challenge_id = serializers.UUIDField()


def has_password(user):
    return bool(user.password) and user.has_usable_password()


def password_errors(password, user):
    if not password.strip():
        return Response({'new_password':['گذرواژه نمی‌تواند فقط شامل فاصله باشد.']},status=400)
    try:
        validate_password(password, user)
    except ValidationError as error:
        return Response({'new_password':error.messages},status=400)


@sensitive_variables()
def store_password(user, password, action):
    user.set_password(password)
    user.save(update_fields=['password'])
    OTPChallenge.objects.filter(user=user, consumed_at__isnull=True).update(consumed_at=timezone.now())
    AuditLog.objects.create(actor=user, action=action, object_type='auth.User', object_id=str(user.pk))


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
@authentication_classes([CsrfEnforcingAuthentication])
@throttle_classes([OTPRequestThrottle])
def request_recovery(request):
    return issue_challenge(request, recovery=True)


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
@authentication_classes([CsrfEnforcingAuthentication])
@throttle_classes([OTPVerifyThrottle])
def verify_recovery(request):
    return verify_challenge(request, recovery=True)


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
@authentication_classes([CsrfEnforcingAuthentication])
@throttle_classes([OTPVerifyThrottle])
@sensitive_variables()
def reset_password(request):
    form = ResetPasswordSerializer(data=request.data)
    form.is_valid(raise_exception=True)
    binding = session_hash(request)
    with transaction.atomic():
        challenge = OTPChallenge.objects.select_for_update().filter(pk=form.validated_data['challenge_id']).first()
        if (not challenge or not constant_time_compare(challenge.session_hash,binding)
                or challenge.mode != 'reset_ready' or challenge.consumed_at
                or challenge.expires_at <= timezone.now() or settings.OTP_MODE != 'sms'):
            return Response({'detail':'درخواست بازیابی معتبر نیست. دوباره کد دریافت کنید.','restart_required':True},status=400)
        user = get_user_model().objects.select_for_update().filter(pk=challenge.user_id,
            username=challenge.phone_number,is_active=True).first()
        if not user:
            return Response({'detail':'درخواست بازیابی معتبر نیست. دوباره کد دریافت کنید.','restart_required':True},status=400)
        error = password_errors(form.validated_data['new_password'], user)
        if error is not None:
            return error
        store_password(user, form.validated_data['new_password'], 'password_reset')
    return Response(status=204)


@api_view(['GET','POST'])
@throttle_classes([OTPVerifyThrottle])
@sensitive_variables()
def own_password(request):
    if not normalize_phone_number(request.user.get_username()):
        return Response({'detail':'برای ورود با گذرواژه، ابتدا شماره تلفن حساب را ثبت کنید.'},status=400)
    if request.method == 'GET':
        return Response({'has_password':has_password(request.user)})
    form = ChangePasswordSerializer(data=request.data)
    form.is_valid(raise_exception=True)
    values = form.validated_data
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
        if has_password(user) and not user.check_password(values.get('current_password','')):
            return Response({'detail':'گذرواژه فعلی درست نیست.'},status=400)
        error = password_errors(values['new_password'], user)
        if error is not None:
            return error
        store_password(user, values['new_password'], 'password_changed')
    update_session_auth_hash(request, user)
    return Response({'has_password':True})
