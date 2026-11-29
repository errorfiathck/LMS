"""Personnel account registration-date corrections with optimistic locking."""
from django.contrib.auth import get_user_model
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError, PermissionDenied
from .access import ScopedAdmin, allowed
from .iranian_dates import parse_jalali, jalali_string, TEHRAN
from .models import AuditLog

@api_view(['GET','PATCH'])
@permission_classes([ScopedAdmin])
@transaction.atomic
def registration_date(request,pk):
    user=get_object_or_404(get_user_model().objects.select_for_update(),pk=pk)
    if request.method=='PATCH':
        if user.is_superuser and not request.user.is_superuser:raise PermissionDenied('ویرایش حساب مدیر ارشد فقط توسط مدیر ارشد مجاز است.')
        if set(request.data)-{'date_jalali','expected_timestamp'}:raise ValidationError('فیلد نامعتبر است.')
        try:expected=parse_datetime(str(request.data.get('expected_timestamp','')))
        except (ValueError,TypeError):expected=None
        if expected!=user.date_joined:return Response({'detail':'تاریخ توسط مدیر دیگری تغییر کرده است. صفحه را تازه کنید.'},status=409)
        value=request.data.get('date_jalali','')
        day=parse_jalali(value)
        if day.date()>timezone.now().astimezone(TEHRAN).date():raise ValidationError({'date_jalali':'تاریخ ثبت‌نام نمی‌تواند در آینده باشد.'})
        before=user.date_joined
        local=before.astimezone(TEHRAN)
        after=day.replace(hour=local.hour,minute=local.minute,second=local.second,microsecond=local.microsecond)
        if after>timezone.now():raise ValidationError({'date_jalali':'زمان ثبت‌نام نمی‌تواند در آینده باشد.'})
        if after!=before:
            user.date_joined=after;user.save(update_fields=['date_joined'])
            AuditLog.objects.create(actor=request.user,action='registration_date_updated',object_type='auth.User',object_id=str(user.pk),metadata={'before':before.isoformat(),'after':after.isoformat(),'before_jalali':jalali_string(before),'after_jalali':jalali_string(after)})
    return Response({'date_jalali':jalali_string(user.date_joined),'timestamp':user.date_joined.isoformat(),'can_edit':request.user.is_superuser or (not user.is_superuser and allowed(request.user,'accounts',True))})
