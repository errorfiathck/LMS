"""Explicit, audited management actions for completed repeated absence days."""
from datetime import datetime,time,timedelta
from types import SimpleNamespace
from django.db import transaction
from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from .personnel import require,audit
from .attendance_penalties import TZ
from .attendance_roster import roster_data
from .models import AttendanceSuspension,AuditLog
from .personnel_models import PersonnelRecord
from .leave_requests import locked_policy,allowance

@api_view(['POST'])
@permission_classes([IsAdminUser])
def resolve(request):
    require(request,'attendance',True)
    class Input(serializers.Serializer):
        user_id=serializers.IntegerField(min_value=1)
        day=serializers.DateField()
        action=serializers.ChoiceField(choices=['leave','suspend','terminate'])
        description=serializers.CharField(max_length=500,allow_blank=True,default='')
        confirm=serializers.BooleanField(default=False)
        request_id=serializers.UUIDField()
    form=Input(data=request.data);form.is_valid(raise_exception=True);v=form.validated_data
    if v['action']=='terminate':require(request,'personnel',True)
    with transaction.atomic():
        policy=locked_policy();user=get_object_or_404(get_user_model().objects.select_for_update(),pk=v['user_id'])
        key=str(v['request_id'])
        old=AuditLog.objects.filter(action='absence_resolution',metadata__request_id=key).first()
        if old:
            if old.metadata['user_id']!=user.pk or old.metadata['action']!=v['action']:raise serializers.ValidationError('شناسه درخواست تکراری نامعتبر است.')
            return Response({'done':True,'result':old.metadata})
        now=timezone.now().astimezone(TZ);days=[]
        if v['day']>now.date():raise serializers.ValidationError('تاریخ آینده مجاز نیست.')
        for offset in range(14):
            day=v['day']-timedelta(days=offset)
            if day==now.date() and now.time()<time(18):continue
            result=roster_data(SimpleNamespace(query_params={'day':str(day),'active':'1','status':'all'},user=request.user),paginate=False).data
            person=next((p for p in result['results'] if p['id']==user.pk),None)
            if not person:break
            if person['status']=='holiday':continue
            if person['status']!='absent':break
            days.append(day)
        if len(days)<3:raise serializers.ValidationError('زنجیره حداقل سه روز غیبت تکمیل‌شده دیگر معتبر نیست؛ گزارش را تازه کنید.')
        paid=unpaid=0;plan=[];remaining={}
        for day in sorted(days):
            month=day.strftime('%Y-%m') # actual allowance is independently computed by Iranian month
            from .leave_requests import month_bounds
            month=str(month_bounds(day)[0])
            if month not in remaining:remaining[month]=allowance(user,day)['remaining_minutes']
            used=min(480,remaining[month]);remaining[month]-=used;paid+=used;unpaid+=480-used
            plan.append((day,used))
        result={'user_id':user.pk,'action':v['action'],'days':[str(d) for d in sorted(days)],'paid_minutes':paid,'unpaid_minutes':unpaid,'description':v['description'],'request_id':key}
        if not v['confirm']:return Response({'done':False,'result':result})
        if user.pk==request.user.pk and v['action']=='terminate':raise serializers.ValidationError('پایان همکاری حساب خودتان مجاز نیست.')
        if v['action']=='terminate':
            user.is_active=False;user.save(update_fields=['is_active'])
        elif v['action']=='suspend':
            AttendanceSuspension.objects.get_or_create(user=user,end_date__isnull=True,defaults={'start_date':now.date(),'note':v['description']})
        else:
            for day,used in plan:
                start=datetime.combine(day,policy.start_time,TZ)
                if used:
                    PersonnelRecord.objects.create(user=user,kind='leave',status='approved',source='absence_resolution',external_id=f'{key}:{day}',title='مرخصی جبرانی غیبت',occurred_at=start,ended_at=start+timedelta(minutes=used),minutes=used,details=v['description'],created_by=request.user)
                if used<480:
                    AttendanceSuspension.objects.create(user=user,start_date=day,end_date=day,note=f'مرخصی بدون حقوق · {480-used} دقیقه · '+v['description'][:400])
                fines=PersonnelRecord.objects.select_for_update().filter(user=user,source='attendance_absence',kind='penalty',status='active',archived_at__isnull=True,external_id=f'{user.pk}:{day}')
                for fine in fines:
                    fine.status='rejected';fine.details+='\nلغو با ثبت مرخصی جبرانی: '+v['description'];fine.save()
        audit(request,'absence_resolution',user,result)
        return Response({'done':True,'result':result})
