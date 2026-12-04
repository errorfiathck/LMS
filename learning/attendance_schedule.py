"""Date-specific organization hours; individual departure settings retain priority."""
from datetime import time
from .models import AuditLog

def hours(policy,day,user=None):
    row=AuditLog.objects.filter(action='attendance_date_hours',metadata__day=day.isoformat()).order_by('-created_at','-pk').first()
    data=row.metadata if row else {}
    start=time.fromisoformat(data['start']) if data.get('start') else policy.start_time
    end=time.fromisoformat(data['end']) if data.get('end') else time(18)
    custom=(policy.departure_times or {}).get(str(user.pk)) if user else None
    if custom and not data.get('end'):end=time.fromisoformat(custom)
    return start,end

from django.db import transaction
from rest_framework import serializers
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from .personnel import require,audit

@api_view(['GET','POST'])
@permission_classes([IsAdminUser])
def settings(request):
    require(request,'attendance',request.method=='POST')
    if request.method=='POST':
        class Input(serializers.Serializer):
            day=serializers.DateField()
            start=serializers.TimeField(allow_null=True)
            end=serializers.TimeField(allow_null=True)
            note=serializers.CharField(max_length=500,allow_blank=True,default='')
        form=Input(data=request.data);form.is_valid(raise_exception=True);v=form.validated_data
        from .leave_requests import locked_policy
        with transaction.atomic():
            policy=locked_policy()
            start=v['start'] or policy.start_time;end=v['end'] or time(18)
            if end<=start:raise serializers.ValidationError('پایان کار باید بعد از شروع باشد.')
            audit(request,'attendance_date_hours',policy,{'day':v['day'].isoformat(),'start':v['start'].strftime('%H:%M') if v['start'] else None,'end':v['end'].strftime('%H:%M') if v['end'] else None,'note':v['note']})
    rows=AuditLog.objects.filter(action='attendance_date_hours').order_by('-created_at','-pk')
    latest={}
    for row in rows:
        latest.setdefault(row.metadata['day'],row.metadata)
    return Response({'results':sorted(latest.values(),key=lambda r:r['day'],reverse=True)},headers={'Cache-Control':'no-store'})
