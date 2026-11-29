"""Dated request rules, evaluated against the requested leave interval in Tehran."""
from datetime import datetime,time,timedelta
from django.contrib.auth import get_user_model
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from .attendance_penalties import TZ
from .models import AttendanceLeaveRule
from .personnel import audit,require
from .personnel_models import Team
from .personnel_filters import filter_directory,filter_employment_status


class Audience(serializers.Serializer):
    mode=serializers.ChoiceField(choices=['all','criteria','selected'])
    user_ids=serializers.ListField(child=serializers.IntegerField(min_value=1),default=list,max_length=5000)
    excluded_user_ids=serializers.ListField(child=serializers.IntegerField(min_value=1),default=list,max_length=5000)
    team_ids=serializers.ListField(child=serializers.IntegerField(min_value=1),default=list,max_length=1000)
    active=serializers.ChoiceField(choices=['','1','0'],default='1')
    role=serializers.ChoiceField(choices=['','staff','employee'],default='')
    training=serializers.ChoiceField(choices=['','unfinished','completed','none'],default='')
    profile_status=serializers.ChoiceField(choices=['','complete','incomplete','overdue'],default='')
    login_status=serializers.ChoiceField(choices=['','never','logged_in'],default='')
    device_code_status=serializers.ChoiceField(choices=['','entered','missing'],default='')
    registered_from=serializers.CharField(max_length=10,allow_blank=True,default='')
    registered_to=serializers.CharField(max_length=10,allow_blank=True,default='')

    def validate(self,values):
        if values['mode']=='selected' and not values['user_ids']:
            raise serializers.ValidationError('حداقل یک فرد را انتخاب کنید.')
        ids=set(values['user_ids'])|set(values['excluded_user_ids'])
        if get_user_model().objects.filter(pk__in=ids).count()!=len(ids):
            raise serializers.ValidationError('فرد انتخاب‌شده معتبر نیست.')
        teams=set(values['team_ids'])
        if Team.objects.filter(pk__in=teams,deleted_at__isnull=True).count()!=len(teams):
            raise serializers.ValidationError('تیم انتخاب‌شده معتبر نیست.')
        filter_directory(get_user_model().objects.none(),values)
        return values


def audience_users(values):
    users=get_user_model().objects.all()
    mode=values.get('mode','all')
    if mode=='selected':
        users=users.filter(pk__in=values.get('user_ids',[]))
    if mode!='all':
        users=filter_directory(filter_employment_status(users,values),values)
        teams=values.get('team_ids',[])
        if teams:
            users=users.filter(team_memberships__team_id__in=teams,
                team_memberships__ended_at__isnull=True,team_memberships__team__deleted_at__isnull=True)
        role=values.get('role')
        if role:users=users.filter(is_staff=role=='staff')
        training=values.get('training')
        if training:
            from .models import ScriptAssignment
            assigned=ScriptAssignment.objects.filter(script__archived_at__isnull=True)
            unfinished=assigned.exclude(outcome='completed',ended_at__isnull=False)
            if training=='unfinished':users=users.filter(pk__in=unfinished.values('user_id'))
            elif training=='none':users=users.exclude(pk__in=assigned.values('user_id'))
            else:users=users.filter(pk__in=assigned.values('user_id')).exclude(pk__in=unfinished.values('user_id'))
    return users.exclude(pk__in=values.get('excluded_user_ids',[])).distinct()


class RuleInput(serializers.Serializer):
    request_key=serializers.UUIDField(required=False)
    title=serializers.CharField(max_length=120)
    start_date=serializers.DateField()
    end_date=serializers.DateField()
    start_time=serializers.TimeField(input_formats=['%H:%M'],allow_null=True,default=None)
    end_time=serializers.TimeField(input_formats=['%H:%M'],allow_null=True,default=None)
    weekdays=serializers.ListField(child=serializers.IntegerField(min_value=0,max_value=6),default=list,max_length=7)
    action=serializers.ChoiceField(choices=['block','manual'])
    audience=Audience()
    enabled=serializers.BooleanField(default=True)

    def validate(self,values):
        if values['end_date']<values['start_date']:
            raise serializers.ValidationError('پایان بازه باید پس از شروع آن باشد.')
        if not 1900<=values['start_date'].year<=values['end_date'].year<=2200:
            raise serializers.ValidationError('تاریخ خارج از محدوده است.')
        start,end=values['start_time'],values['end_time']
        if (start is None)!=(end is None) or start is not None and end<=start:
            raise serializers.ValidationError('شروع و پایان ساعت را با هم و در یک روز وارد کنید؛ پایان باید بعد از شروع باشد.')
        values['weekdays']=sorted(set(values['weekdays']))
        return values


def rule_matches(rule,start,end):
    day=start.astimezone(TZ).date()
    last=(end-timedelta(microseconds=1)).astimezone(TZ).date()
    while day<=last:
        if rule.start_date<=day<=rule.end_date and (not rule.weekdays or day.weekday() in rule.weekdays):
            left=datetime.combine(day,rule.start_time or time.min,TZ)
            right=datetime.combine(day,rule.end_time,TZ) if rule.end_time else datetime.combine(day+timedelta(days=1),time.min,TZ)
            if start<right and end>left:return True
        day+=timedelta(days=1)
    return False


def request_rules(user,start,end):
    matched={'blocked':[],'manual':[]}
    rules=AttendanceLeaveRule.objects.filter(enabled=True,archived_at__isnull=True,
        start_date__lte=end.astimezone(TZ).date(),end_date__gte=start.astimezone(TZ).date())
    for rule in rules:
        if rule_matches(rule,start,end) and audience_users(rule.audience).filter(pk=user.pk).exists():
            matched['blocked' if rule.action=='block' else 'manual'].append(rule.title)
    return matched


def serialize(row):
    return {'id':row.pk,'request_key':str(row.request_key),'title':row.title,'start_date':row.start_date,'end_date':row.end_date,
        'start_time':row.start_time.strftime('%H:%M') if row.start_time else None,
        'end_time':row.end_time.strftime('%H:%M') if row.end_time else None,
        'weekdays':row.weekdays,'action':row.action,'audience':row.audience,'enabled':row.enabled,
        'updated_at':row.updated_at}


@api_view(['GET','POST','PUT','PATCH','DELETE'])
@permission_classes([IsAdminUser])
def management(request):
    require(request,'attendance',request.method!='GET')
    if request.method=='GET':
        rows=list(AttendanceLeaveRule.objects.filter(archived_at__isnull=True))
        ids=set()
        for row in rows:
            ids.update(row.audience.get('user_ids',[]))
            ids.update(row.audience.get('excluded_user_ids',[]))
        people=[{'id':u.pk,'name':u.get_full_name() or u.username} for u in get_user_model().objects.filter(pk__in=ids)]
        return Response({'results':[serialize(row) for row in rows],'people':people,
            'teams':list(Team.objects.filter(deleted_at__isnull=True).values('id','name'))},headers={'Cache-Control':'private, no-store'})
    if request.method=='POST' and request.data.get('preview') is True:
        form=Audience(data=request.data.get('audience',{}))
        form.is_valid(raise_exception=True)
        users=audience_users(form.validated_data).order_by('first_name','last_name','pk')
        return Response({'count':users.count(),'results':[{'id':u.pk,'name':u.get_full_name() or u.username} for u in users[:50]]})
    with transaction.atomic():
        from .leave_requests import locked_policy
        locked_policy()
        row=None
        if request.method in ('PUT','PATCH','DELETE'):
            class Version(serializers.Serializer):
                id=serializers.IntegerField(min_value=1)
                updated_at=serializers.DateTimeField()
            version=Version(data=request.data)
            version.is_valid(raise_exception=True)
            row=get_object_or_404(AttendanceLeaveRule.objects.select_for_update(),pk=version.validated_data['id'],archived_at__isnull=True)
            if row.updated_at!=version.validated_data['updated_at']:
                return Response({'detail':'قانون توسط مدیر دیگری تغییر کرده است؛ فهرست را دوباره بارگذاری کنید.'},status=409)
        if request.method=='PATCH':
            class Toggle(serializers.Serializer):
                enabled=serializers.BooleanField()
            toggle=Toggle(data=request.data)
            toggle.is_valid(raise_exception=True)
            row.enabled=toggle.validated_data['enabled']
            row.save(update_fields=['enabled','updated_at'])
            audit(request,'leave_rule_toggled',row,{'enabled':row.enabled})
            return Response(serialize(row))
        if request.method=='DELETE':
            audit(request,'leave_rule_archived',row,{'title':row.title})
            row.archived_at=timezone.now()
            row.save(update_fields=['archived_at','updated_at'])
            return Response(status=204)
        form=RuleInput(data=request.data)
        form.is_valid(raise_exception=True)
        values=dict(form.validated_data)
        request_key=values.pop('request_key',None)
        if request.method=='POST' and request_key:
            existing=AttendanceLeaveRule.objects.filter(request_key=request_key).first()
            if existing:
                if existing.archived_at or any(getattr(existing,key)!=value for key,value in values.items()):
                    return Response({'detail':'این درخواست قبلاً ثبت یا ویرایش شده است؛ فهرست را بارگذاری و قانون را ویرایش کنید.'},status=409)
                return Response(serialize(existing))
        before=serialize(row) if row else None
        if row:
            for key,value in values.items():setattr(row,key,value)
            row.save()
        else:
            row=AttendanceLeaveRule.objects.create(**values,**({'request_key':request_key} if request_key else {}))
        # AuditLog JSON must contain only JSON primitives.
        import json
        audit(request,'leave_rule_saved',row,json.loads(json.dumps({'before':before,'after':serialize(row)},default=str)))
        return Response(serialize(row),status=200 if before else 201)
