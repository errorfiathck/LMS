"""Management-approved retrospective leave, limited by available monthly hours."""
from datetime import datetime
from django.db import transaction
from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from .personnel import require,audit
from .leave_requests import locked_policy,allowance,serialize,apply_approval_effects
from .personnel_models import PersonnelRecord
from .attendance_penalties import TZ

@api_view(['GET','POST'])
@permission_classes([IsAdminUser])
def record_leave(request):
    require(request,'attendance',request.method=='POST')
    class Input(serializers.Serializer):
        user_id=serializers.IntegerField(min_value=1)
        day=serializers.DateField()
        start=serializers.TimeField(required=False)
        end=serializers.TimeField(required=False)
        note=serializers.CharField(max_length=2000,allow_blank=True,default='')
        request_id=serializers.UUIDField(required=False)
    form=Input(data=request.data if request.method=='POST' else request.query_params);form.is_valid(raise_exception=True);v=form.validated_data
    with transaction.atomic():
        policy=locked_policy();user=get_object_or_404(get_user_model().objects.select_for_update(),pk=v['user_id'])
        from .attendance_schedule import hours
        start,end=hours(policy,v['day'],user)
        if request.method=='GET':return Response({'allowance':allowance(user,v['day']),'start':start.strftime('%H:%M'),'end':end.strftime('%H:%M')},headers={'Cache-Control':'no-store'})
        if not all(k in v for k in ('start','end','request_id')):raise serializers.ValidationError('زمان شروع، پایان و شناسه درخواست الزامی است.')
        key=str(v['request_id'])
        old=PersonnelRecord.objects.filter(source='admin_absence_leave',external_id=key).first()
        if old:
            if old.user_id!=user.pk:raise serializers.ValidationError('شناسه درخواست معتبر نیست.')
            return Response(serialize(old))
        begin=datetime.combine(v['day'],v['start'],TZ);finish=datetime.combine(v['day'],v['end'],TZ)
        minutes=int((finish-begin).total_seconds()//60)
        if not 1<=minutes<=480:raise serializers.ValidationError('مدت باید بین ۱ تا ۴۸۰ دقیقه باشد.')
        if minutes>allowance(user,v['day'])['remaining_minutes']:raise serializers.ValidationError('مانده مرخصی این ماه کافی نیست.')
        if PersonnelRecord.objects.filter(user=user,kind='leave',status__in=['pending','approved'],archived_at__isnull=True,occurred_at__lt=finish,ended_at__gt=begin).exists():raise serializers.ValidationError('مرخصی هم‌پوشان وجود دارد.')
        row=PersonnelRecord.objects.create(user=user,kind='leave',status='approved',source='admin_absence_leave',external_id=key,title='مرخصی ثبت‌شده توسط مدیریت',occurred_at=begin,ended_at=finish,minutes=minutes,details=v['note'],created_by=request.user)
        apply_approval_effects(row)
        from .leave_notifications import notify_leave_decision
        notify_leave_decision(row)
        audit(request,'admin_absence_leave_recorded',row,{'user_id':user.pk,'day':str(v['day']),'minutes':minutes,'note':v['note']})
        return Response(serialize(row),status=201)
