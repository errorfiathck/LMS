"""Leave eligibility and attendance-scoped restriction settings."""
import hashlib,json
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q,Exists,OuterRef,Value
from django.db.models.functions import Concat
from rest_framework import serializers
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from .personnel import require,audit
from .personnel_models import Team,TeamMembership
from .models import AttendancePolicy,ScriptAssignment
from .access import allowed
from .phones import normalize_phone_number
from .equipment import phone_search
from .personnel_filters import filter_directory,filter_employment_status


def unfinished_assignments(user):
    return ScriptAssignment.objects.filter(user=user,script__archived_at__isnull=True).exclude(outcome='completed',ended_at__isnull=False)


def eligibility(user,policy,minutes=None,*,sos=False):
    reasons=[]
    paths=list(unfinished_assignments(user).values_list('script__title',flat=True)[:5])
    if paths and not sos and (not policy.active_script_hourly_leave or minutes is not None and minutes >= 480):reasons.append('تا زمان تکمیل اسکریپت‌های آموزشی اختصاص‌یافته، امکان ثبت مرخصی ندارید: '+ '، '.join(paths))
    if not policy._state.adding:
        if policy.leave_blocked_users.filter(pk=user.pk).exists():reasons.append('ثبت درخواست مرخصی برای حساب شما توسط مدیریت غیرفعال شده است.')
        if TeamMembership.objects.filter(user=user,ended_at__isnull=True,team__deleted_at__isnull=True,team__in=policy.leave_blocked_teams.all()).exists():
            reasons.append('ثبت درخواست مرخصی برای یکی از تیم‌های فعلی شما توسط مدیریت غیرفعال شده است.')
    return {'allowed':not reasons,'reasons':reasons,'active_script':bool(paths),'max_minutes':479 if paths and not sos else 480,'requires_manager':bool(paths) and not sos}


def review_administrators(policy):
    users=get_user_model().objects.filter(is_active=True,is_staff=True).order_by('first_name','last_name','pk')
    selected=set(policy.leave_review_admins.values_list('pk',flat=True)) if not policy._state.adding else set()
    eligible=[u for u in users if allowed(u,'attendance',write=True) and normalize_phone_number(u.username)]
    chosen=[u for u in eligible if u.pk in selected] if selected else eligible
    return chosen or eligible


def person(user):
    return {'id':user.pk,'name':user.get_full_name() or user.username,'phone':user.username,'active':user.is_active}


def version(policy):
    data=[list(getattr(policy,k).order_by('pk').values_list('pk',flat=True)) for k in ('leave_blocked_users','leave_blocked_teams','leave_review_admins')]
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()


def settings_payload(policy):
    return {'version':version(policy),'blocked_users':[person(u) for u in policy.leave_blocked_users.order_by('first_name','last_name','pk')],
        'blocked_team_ids':list(policy.leave_blocked_teams.filter(deleted_at__isnull=True).values_list('pk',flat=True)),
        'review_admin_ids':[u.pk for u in policy.leave_review_admins.filter(is_staff=True,is_active=True) if allowed(u,'attendance',write=True) and normalize_phone_number(u.username)],
        'teams':list(Team.objects.filter(deleted_at__isnull=True).values('id','name')),
        'admins':[{**person(u),'valid_phone':bool(normalize_phone_number(u.username))} for u in get_user_model().objects.filter(is_staff=True,is_active=True).order_by('first_name','last_name','pk') if allowed(u,'attendance',write=True)],
        'review_url':'https://l.mrmahmudi.ir/#admin-leave'}


@api_view(['GET','PUT'])
@permission_classes([IsAdminUser])
@transaction.atomic
def settings(request):
    require(request,'attendance',request.method=='PUT')
    # Same write lock as submissions, so changing a restriction cannot race eligibility.
    from .leave_requests import locked_policy
    policy=locked_policy()
    if request.method=='PUT':
        class Input(serializers.Serializer):
            version=serializers.CharField(max_length=64)
            blocked_user_ids=serializers.ListField(child=serializers.IntegerField(min_value=1,max_value=2**63-1),max_length=5000)
            blocked_team_ids=serializers.ListField(child=serializers.IntegerField(min_value=1,max_value=2**63-1),max_length=1000)
            review_admin_ids=serializers.ListField(child=serializers.IntegerField(min_value=1,max_value=2**63-1),max_length=1000)
        form=Input(data=request.data);form.is_valid(raise_exception=True);v=form.validated_data
        if v['version']!=version(policy):return Response({'detail':'تنظیمات توسط مدیر دیگری تغییر کرده است. ابتدا دوباره بارگذاری کنید.'},status=409)
        users=set(v['blocked_user_ids']);teams=set(v['blocked_team_ids']);admins=set(v['review_admin_ids'])
        if get_user_model().objects.filter(pk__in=users).count()!=len(users):raise serializers.ValidationError('پرسنل انتخاب‌شده معتبر نیستند.')
        if Team.objects.filter(pk__in=teams,deleted_at__isnull=True).count()!=len(teams):raise serializers.ValidationError('تیم انتخاب‌شده حذف شده است. فهرست را تازه کنید.')
        eligible={u.pk for u in get_user_model().objects.filter(is_active=True,is_staff=True) if allowed(u,'attendance',write=True) and normalize_phone_number(u.username)}
        if not admins<=eligible:raise serializers.ValidationError('گیرنده پیامک باید مدیر فعال با دسترسی بررسی مرخصی و شماره همراه معتبر باشد.')
        policy.leave_blocked_users.set(users);policy.leave_blocked_teams.set(teams);policy.leave_review_admins.set(admins)
        audit(request,'leave_access_updated',policy,{'blocked_user_ids':sorted(users),'blocked_team_ids':sorted(teams),'review_admin_ids':sorted(admins)})
    return Response(settings_payload(policy),headers={'Cache-Control':'private, no-store'})


@api_view(['GET'])
@permission_classes([IsAdminUser])
def people(request):
    require(request,'attendance')
    class Filters(serializers.Serializer):
        search=serializers.CharField(max_length=100,default='',allow_blank=True)
        team=serializers.IntegerField(min_value=1,max_value=2**63-1,required=False)
        page=serializers.IntegerField(min_value=1,max_value=1000000,default=1)
        page_size=serializers.ChoiceField(choices=[12,30,50,100,500],default=12)
        training=serializers.ChoiceField(choices=['','unfinished','completed','none'],default='')
    f=Filters(data=request.query_params);f.is_valid(raise_exception=True);v=f.validated_data
    users=filter_directory(filter_employment_status(get_user_model().objects.all(),request.query_params),request.query_params)
    if v.get('team'):users=users.filter(team_memberships__team_id=v['team'],team_memberships__ended_at__isnull=True,team_memberships__team__deleted_at__isnull=True)
    query=v['search'].strip().translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يك','01234567890123456789یک'))
    if query:users=users.annotate(full_name=Concat('first_name',Value(' '),'last_name')).filter(Q(full_name__icontains=query)|phone_search('username',query))
    assignments=ScriptAssignment.objects.filter(user_id=OuterRef('pk'),script__archived_at__isnull=True)
    users=users.annotate(unfinished_training=Exists(assignments.exclude(outcome='completed',ended_at__isnull=False)),has_training=Exists(assignments))
    if v['training']=='unfinished':users=users.filter(unfinished_training=True)
    elif v['training']=='completed':users=users.filter(has_training=True,unfinished_training=False)
    elif v['training']=='none':users=users.filter(has_training=False)
    users=users.distinct().order_by('first_name','last_name','pk');count=users.count();size=int(v['page_size']);offset=(v['page']-1)*size
    return Response({'count':count,'results':[{**person(u),'unfinished_training':u.unfinished_training} for u in users[offset:offset+size]]},headers={'Cache-Control':'private, no-store'})
