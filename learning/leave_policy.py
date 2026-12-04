"""Explicit, validated leave policy; monetary settings are in Rials."""
from rest_framework import serializers
class Options(serializers.Serializer):
    monthly_minutes=serializers.IntegerField(min_value=0,max_value=44640,default=1200)
    team_limits=serializers.DictField(child=serializers.IntegerField(min_value=0,max_value=1000),default=dict)
    sos_exempt_capacity=serializers.BooleanField(default=True)
    sos_exceed_allowance=serializers.BooleanField(default=True)
    sos_first_fee_rials=serializers.IntegerField(min_value=0,max_value=2147483647,default=10000000)
    sos_repeat_fee_rials=serializers.IntegerField(min_value=0,max_value=2147483647,default=5541850)
    terms=serializers.CharField(max_length=4000,allow_blank=True,default='')
    def validate_team_limits(self,value):
        from .personnel_models import Team
        ids=set(str(x) for x in Team.objects.filter(deleted_at__isnull=True).values_list('pk',flat=True))
        if any(k not in ids for k in value):raise serializers.ValidationError('تیم معتبر انتخاب کنید.')
        return value

def options(policy):
    raw=dict(policy.leave_options)
    if 'team_limits' not in raw:
        from .personnel_models import Team
        raw['team_limits']={str(t.pk):3 for t in Team.objects.filter(deleted_at__isnull=True,name__icontains='فروش')}
    form=Options(data=raw);form.is_valid(raise_exception=True)
    return form.validated_data

def capacity(policy,user_id,day,exclude=None):
    from datetime import datetime,time,timedelta
    from .attendance_penalties import TZ
    from .personnel_models import PersonnelRecord,TeamMembership
    from .leave_requests import SOS_NOTE
    config=options(policy);start=datetime.combine(day,time.min,TZ)
    rows=PersonnelRecord.objects.filter(kind='leave',status='approved',archived_at__isnull=True,occurred_at__lt=start+timedelta(days=1),ended_at__gt=start).exclude(pk=exclude)
    if config['sos_exempt_capacity']:rows=rows.exclude(reference=SOS_NOTE)
    people=set(rows.values_list('user_id',flat=True))
    for team_id,limit in config['team_limits'].items():
        members=set(TeamMembership.objects.filter(team_id=team_id,ended_at__isnull=True).values_list('user_id',flat=True))
        if user_id in members and user_id not in people and len(people & members)>=limit:return False
    return True
