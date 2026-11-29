"""Organization non-working dates, interpreted using Tehran calendar days."""
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response

from .models import AttendanceHoliday
from .personnel import audit, require
from .personnel_models import PersonnelRecord


def holiday_title(day):
    if day.weekday() == 4:
        return 'تعطیلی هفتگی جمعه'
    return AttendanceHoliday.objects.filter(day=day).values_list('title', flat=True).first()


def is_holiday(day):
    return holiday_title(day) is not None


def withdraw_holiday_fines(day=None):
    """Withdraw automatic attendance fines and cancel unsent alerts via existing signals."""
    rows = PersonnelRecord.objects.filter(
        source__in=['attendance_absence','attendance_tardiness','attendance_leave_return'],
        status='active', archived_at__isnull=True,
    )
    if day:
        from datetime import datetime, time, timedelta
        from .attendance_penalties import TZ
        start = datetime.combine(day,time.min,TZ)
        rows = rows.filter(occurred_at__gte=start,occurred_at__lt=start+timedelta(days=1))
    changed = 0
    from .attendance_penalties import TZ
    from .models import AuditLog
    for row in rows.select_for_update():
        actual_day = row.occurred_at.astimezone(TZ).date()
        if not is_holiday(actual_day):
            continue
        row.status = 'rejected'
        row.save(update_fields=['status','updated_at'])
        AuditLog.objects.create(action='attendance_holiday_fine_withdrawn',object_type=row._meta.label,
            object_id=str(row.pk),metadata={'day':str(actual_day),'source':row.source,'amount_minor':row.amount_minor})
        changed += 1
    return changed


@api_view(['GET','POST','DELETE'])
@permission_classes([IsAdminUser])
def holidays(request):
    require(request,'attendance',request.method!='GET')
    if request.method=='GET':
        return Response({'fridays_off':True,'results':list(AttendanceHoliday.objects.values('id','day','title'))},
            headers={'Cache-Control':'private, no-store'})

    class Input(serializers.Serializer):
        day = serializers.DateField()
        title = serializers.CharField(max_length=120,allow_blank=True,default='')

        def validate_day(self, day):
            if not 1900 <= day.year <= 2200:
                raise serializers.ValidationError('تاریخ خارج از محدوده است.')
            return day

    form=Input(data=request.data)
    form.is_valid(raise_exception=True)
    values=form.validated_data
    with transaction.atomic():
        from .leave_requests import locked_policy
        locked_policy()
        if request.method=='DELETE':
            row=get_object_or_404(AttendanceHoliday,day=values['day'])
            audit(request,'attendance_holiday_removed',row,{'day':str(row.day),'title':row.title})
            row.delete()
            return Response(status=204)
        if values['day'].weekday()==4:
            raise serializers.ValidationError('جمعه‌ها از قبل تعطیل هستند و نیازی به ثبت ندارند.')
        row,created=AttendanceHoliday.objects.get_or_create(day=values['day'],defaults={'title':values['title']})
        if created:
            audit(request,'attendance_holiday_added',row,{'day':str(row.day),'title':row.title})
        corrected=withdraw_holiday_fines(row.day)
        return Response({'id':row.pk,'day':row.day,'title':row.title,'corrected_fines':corrected},
            status=201 if created else 200)
