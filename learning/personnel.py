"""Team management, personnel ledgers, reports, broadcasts and sales intake."""
import csv
import io
import secrets
import uuid
from datetime import datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction, IntegrityError
from django.db.models import Q, Count, Sum
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes, authentication_classes
from rest_framework.permissions import IsAdminUser, AllowAny
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied, ValidationError
from .access import SCOPES, grants_for
from .personnel_models import Team, TeamMembership, AdminAccess, PersonnelRecord as Record, PersonnelAttachment, PersonnelBroadcast, SMSOutbox
from .models import AuditLog, Notification, DirectMessage
from .phones import normalize_phone_number
from .equipment_identity import aliases
from .uploads import store_private_upload

KIND_SCOPE={k:('payroll' if k in ['salary','payment','payslip','receipt'] else 'assets' if k in ['sim','phone','desk','chair','instagram'] else 'attendance' if k in ['attendance','leave','tardiness'] else 'sales' if k=='sale' else 'personnel') for k,_ in Record.Kind.choices}

RECORD_CATEGORIES={'payroll':['salary','payment','payslip','receipt'],'documents':['contract','agreement','promissory','check'],'assets':['sim','phone','desk','chair','instagram'],'attendance':['attendance','leave','tardiness'],'penalties':['penalty'],'sales':['sale']}

def has_scope(request,scope,write=False):
    if not hasattr(request,'_personnel_grants'):request._personnel_grants=grants_for(request.user)
    level=request._personnel_grants.get(scope)
    return level=='write' if write else level in ('read','write')

def require(request,scope,write=False):
    if not has_scope(request,scope,write):raise PermissionDenied('سطح دسترسی لازم برای این بخش را ندارید.')

def audit(request,action,obj,metadata=None):
    values=dict(metadata or {})
    if hasattr(obj,'user_id'):values.setdefault('user',obj.user_id)
    elif isinstance(obj,PersonnelAttachment):values.setdefault('user',obj.record.user_id)
    AuditLog.objects.create(actor=request.user,action=action,object_type=obj._meta.label,object_id=str(obj.pk),metadata=values)

class TeamSerializer(serializers.ModelSerializer):
    members=serializers.SerializerMethodField()
    class Meta:model=Team;fields=['id','name','active','members']
    def get_members(self,obj):return obj.memberships.filter(ended_at__isnull=True).count()
    def validate_name(self,value):
        value=value.strip()
        if not value:raise ValidationError('نام تیم را وارد کنید.')
        if Team.objects.filter(name=value,deleted_at__isnull=True).exclude(pk=self.instance.pk if self.instance else None).exists():raise ValidationError('تیمی با این نام وجود دارد.')
        return value

class RecordSerializer(serializers.ModelSerializer):
    attachment=serializers.FileField(required=False,write_only=True)
    amount=serializers.DecimalField(max_digits=18,decimal_places=2,required=False,allow_null=True)
    attachments=serializers.SerializerMethodField()
    class Meta:
        model=Record
        fields=['id','user','kind','title','occurred_at','ended_at','period','amount','minutes','reference','status','details','archived_at','created_at','updated_at','source','external_id','attachments','attachment']
        read_only_fields=['user','archived_at','created_at','updated_at','source','external_id']
        extra_kwargs={'details':{'max_length':20000}}
    def get_attachments(self,obj):return [{'id':str(a.pk),'name':a.name,'size':a.size,'mime_type':a.mime_type,'url':f'/api/admin/personnel/attachments/{a.pk}/'} for a in obj.attachments.all()]
    def validate(self,attrs):
        obj=self.instance
        def v(k,default=None):return attrs.get(k,getattr(obj,k,default))
        if attrs.get('attachment'):
            from .personnel_files import validate_document
            validate_document(attrs['attachment'],v('kind'))
        kind=v('kind');start=v('occurred_at');end=v('ended_at');status=v('status','active')
        if obj and kind!=obj.kind:raise ValidationError({'kind':'نوع سابقه قابل تغییر نیست.'})
        if not v('title','').strip():raise ValidationError({'title':'عنوان را وارد کنید.'})
        if end and start and end<start:raise ValidationError({'ended_at':'پایان باید پس از شروع باشد.'})
        amount=v('amount')
        if amount is not None and amount<0:raise ValidationError({'amount':'مبلغ منفی مجاز نیست.'})
        if kind in ['salary','payment','penalty','sale','check','promissory'] and amount is None:raise ValidationError({'amount':'مبلغ را به تومان وارد کنید.'})
        if kind in ['salary','payment','payslip','receipt'] and not v('period'):raise ValidationError({'period':'ماه حقوقی را وارد کنید (YYYY-MM میلادی).'})
        if v('period'):
            try:
                if len(v('period'))!=7:raise ValueError()
                datetime.strptime(v('period'),'%Y-%m')
            except ValueError:raise ValidationError({'period':'ماه میلادی معتبر با قالب YYYY-MM وارد کنید.'})
        if kind in ['sim','phone','desk','chair','instagram','check','promissory'] and not v('reference','').strip():raise ValidationError({'reference':'شماره یا شناسه یکتا الزامی است.'})
        if kind=='leave' and status not in ['pending','approved','rejected']:raise ValidationError({'status':'مرخصی باید در انتظار، تأیید یا رد باشد.'})
        if kind == 'attendance':
            if not end:
                raise ValidationError({'ended_at': 'زمان خروج الزامی است.'})
            if end - start < timedelta(minutes=10) and (not obj or start != obj.occurred_at or end != obj.ended_at):
                raise ValidationError({'ended_at': 'خروج باید دست‌کم ۱۰ دقیقه پس از ورود باشد.'})
        if kind in ['leave','tardiness'] and not v('minutes',0):raise ValidationError({'minutes':'مدت را به دقیقه وارد کنید.'})
        if kind=='leave' and (not end or end==start):raise ValidationError({'ended_at':'پایان مرخصی الزامی است.'})
        if kind in ['sim','phone','desk','chair','instagram'] and status not in ['active','closed']:raise ValidationError({'status':'اموال و دسترسی باید فعال یا بسته باشند.'})
        if kind in ['sim','phone','desk','chair','instagram'] and status=='closed' and not end:raise ValidationError({'ended_at':'تاریخ تحویل یا لغو دسترسی را وارد کنید.'})
        if kind in ['sim','phone','desk','chair','instagram'] and status=='active' and end:raise ValidationError({'status':'سابقه دارای پایان باید بسته شود.'})
        if kind in ['sim','phone','desk','chair'] and status=='active' and Record.objects.filter(kind=kind,reference__in=aliases(kind,v('reference')),status='active',archived_at__isnull=True).exclude(pk=obj.pk if obj else None).exists():raise ValidationError({'reference':'این دارایی اکنون به فرد دیگری تحویل داده شده است.'})
        user=self.context.get('user') or (obj.user if obj else None)
        if kind == 'leave' and status == 'approved' and user and (
            not obj or (status, start, end, v('minutes')) != (obj.status, obj.occurred_at, obj.ended_at, obj.minutes)
        ):
            from .leave_requests import validate_approval
            from .attendance_report import current_policy
            validate_approval(current_policy(), user, start, end, v('minutes'), obj.pk if obj else None)
        if kind=='attendance' and user and start and end and Record.objects.filter(user=user,kind='attendance',archived_at__isnull=True,occurred_at__lt=end,ended_at__gt=start).exclude(pk=obj.pk if obj else None).exists():raise ValidationError({'occurred_at':'این بازه با حضور ثبت‌شده هم‌پوشانی دارد.'})
        return attrs

    def save_attachment(self,obj,upload):
        if upload:
            from .personnel_files import save_document
            attachment,self.stored_attachment_path=save_document(obj,upload)
            self.saved_attachment=attachment
        return obj

    def create(self,validated_data):
        upload=validated_data.pop('attachment',None)
        return self.save_attachment(super().create(validated_data),upload)

    def update(self,instance,validated_data):
        upload=validated_data.pop('attachment',None)
        return self.save_attachment(super().update(instance,validated_data),upload)

@api_view(['GET'])
@permission_classes([IsAdminUser])
def capabilities(request):
    return Response({'grants':grants_for(request.user),'scopes':SCOPES,'superuser':request.user.is_superuser})

@api_view(['GET','POST','PATCH'])
@permission_classes([IsAdminUser])
def teams(request):
    require(request,'accounts',request.method!='GET')
    if request.method=='GET':return Response(TeamSerializer(Team.objects.filter(deleted_at__isnull=True),many=True).data)
    with transaction.atomic():
        obj=get_object_or_404(Team.objects.select_for_update(),pk=request.data.get('id'),deleted_at__isnull=True) if request.method=='PATCH' else None
        serializer=TeamSerializer(obj,data=request.data,partial=obj is not None);serializer.is_valid(raise_exception=True)
        if obj and serializer.validated_data.get('active') is False and obj.memberships.filter(ended_at__isnull=True).exists():raise ValidationError('ابتدا اعضای تیم را منتقل یا خارج کنید.')
        try:
            with transaction.atomic():team=serializer.save()
        except IntegrityError:raise ValidationError('تیمی با این نام وجود دارد.')
        audit(request,'team_saved',team)
    return Response(serializer.data,status=200 if obj else 201)

def change_membership(request,user,team,remove=False):
    # Destination team and user are locked by callers. Other teams are preserved.
    rows=TeamMembership.objects.select_for_update().filter(user=user,ended_at__isnull=True)
    if team is not None:rows=rows.filter(team=team)
    if remove or team is None:
        ids=list(rows.values_list('team_id',flat=True))
        if not ids:return
        rows.update(ended_at=timezone.now())
        audit(request,'team_membership_changed',user,{'removed':ids})
    elif not rows.exists():
        TeamMembership.objects.create(user=user,team=team,started_at=timezone.now(),changed_by=request.user)
        audit(request,'team_membership_changed',user,{'added':team.pk})

@api_view(['DELETE'])
@permission_classes([IsAdminUser])
def team_detail(request,team_id):
    require(request,'accounts',True)
    if request.data.get('confirm') is not True:raise ValidationError('حذف تیم و خروج اعضا از آن را تأیید کنید.')
    with transaction.atomic():
        team=get_object_or_404(Team.objects.select_for_update(),pk=team_id,deleted_at__isnull=True)
        ids=list(team.memberships.filter(ended_at__isnull=True).values_list('user_id',flat=True))
        users=list(get_user_model().objects.select_for_update().filter(pk__in=ids).order_by('pk'))
        removed=0
        for user in users:
            # A transfer may have completed while waiting for the user lock.
            if TeamMembership.objects.filter(user=user,team=team,ended_at__isnull=True).exists():
                change_membership(request,user,team,remove=True);removed+=1
        team.active=False;team.deleted_at=timezone.now();team.save(update_fields=['active','deleted_at'])
        audit(request,'team_deleted',team,{'name':team.name,'members_removed':removed})
    return Response(status=204)

@api_view(['PUT','DELETE'])
@permission_classes([IsAdminUser])
def team_members(request,team_id):
    require(request,'accounts',True)
    class Input(serializers.Serializer):user_id=serializers.IntegerField(min_value=1)
    values=Input(data=request.data);values.is_valid(raise_exception=True)
    with transaction.atomic():
        team=get_object_or_404(Team.objects.select_for_update(),pk=team_id,deleted_at__isnull=True)
        user=get_object_or_404(get_user_model().objects.select_for_update(),pk=values.validated_data['user_id'])
        if request.method=='PUT':
            if not team.active:raise ValidationError('ابتدا تیم را فعال کنید.')
            change_membership(request,user,team)
        else:
            if not TeamMembership.objects.filter(user=user,team=team,ended_at__isnull=True).exists():return Response({'detail':'عضو دیگر در این تیم نیست؛ فهرست را به‌روزرسانی کنید.'},status=409)
            change_membership(request,user,team,remove=True)
    return Response({'user_id':user.pk,'team_id':team.pk if request.method=='PUT' else None})

@api_view(['GET','PUT'])
@permission_classes([IsAdminUser])
def membership(request,pk):
    require(request,'accounts',request.method=='PUT');user=get_object_or_404(get_user_model(),pk=pk)
    if request.method=='PUT':
        class Input(serializers.Serializer):team_id=serializers.IntegerField(allow_null=True)
        data=Input(data=request.data);data.is_valid(raise_exception=True)
        with transaction.atomic():
            team=get_object_or_404(Team.objects.select_for_update(),pk=data.validated_data['team_id'],active=True,deleted_at__isnull=True) if data.validated_data['team_id'] is not None else None
            get_user_model().objects.select_for_update().get(pk=pk)
            change_membership(request,user,team)
    rows=TeamMembership.objects.filter(user=user).select_related('team','changed_by')
    return Response([{'id':m.pk,'team_id':m.team_id,'team':m.team.name,'started_at':m.started_at,'ended_at':m.ended_at,'changed_by':m.changed_by_id} for m in rows])

@api_view(['GET','POST'])
@permission_classes([IsAdminUser])
def records(request,pk):
    user=get_object_or_404(get_user_model(),pk=pk)
    if request.method=='POST':
        kind = request.data.get('kind')
        if not isinstance(kind, str) or kind not in KIND_SCOPE:
            raise ValidationError({'kind':'نوع سابقه نامعتبر است.'})
        require(request,KIND_SCOPE[kind],True)
        serializer = None
        try:
            with transaction.atomic():
                if kind == 'leave':
                    from .leave_requests import locked_policy
                    locked_policy()
                get_user_model().objects.select_for_update().get(pk=pk)
                serializer=RecordSerializer(data=request.data,context={'user':user});serializer.is_valid(raise_exception=True)
                record=serializer.save(user=user,created_by=request.user);audit(request,'personnel_record_created',record,{'user':pk,'kind':record.kind})
        except Exception as error:
            stored=getattr(serializer,'stored_attachment_path',None)
            if stored:stored.unlink(missing_ok=True)
            if isinstance(error,IntegrityError):raise ValidationError('این دارایی یا شناسه قبلاً ثبت شده است.') from None
            raise
        return Response(serializer.data,status=201)
    permitted=[k for k,s in KIND_SCOPE.items() if has_scope(request,s)]
    if not permitted:raise PermissionDenied()
    rows=Record.objects.filter(user=user,kind__in=permitted)
    if request.query_params.get('archived')!='1':rows=rows.filter(archived_at__isnull=True)
    # Counts describe the authorized archive view, independently of search/type.
    kind_counts=dict(rows.values('kind').annotate(total=Count('pk')).values_list('kind','total'))
    counts={category:sum(kind_counts.get(kind,0) for kind in kinds) for category,kinds in RECORD_CATEGORIES.items() if any(kind in permitted for kind in kinds)}
    periods=list(rows.filter(kind__in=RECORD_CATEGORIES['payroll']).exclude(period='').order_by('-period').values_list('period',flat=True).distinct()) if has_scope(request,'payroll') else []
    category=request.query_params.get('category','')
    if category:
        if category not in RECORD_CATEGORIES:raise ValidationError('دسته‌بندی سابقه نامعتبر است.')
        if not any(kind in permitted for kind in RECORD_CATEGORIES[category]):raise PermissionDenied()
        rows=rows.filter(kind__in=RECORD_CATEGORIES[category])
    kind=request.query_params.get('kind','')
    if kind:
        if kind not in KIND_SCOPE:raise ValidationError('نوع سابقه نامعتبر است.')
        require(request,KIND_SCOPE[kind])
        rows=rows.filter(kind=kind)
    search=request.query_params.get('search','').strip()
    if len(search)>200:raise ValidationError('متن جست‌وجو بیش از حد طولانی است.')
    if search:rows=rows.filter(Q(title__icontains=search)|Q(reference__icontains=search)|Q(details__icontains=search))
    period=request.query_params.get('period','')
    if period:
        try:
            if len(period)!=7:raise ValueError()
            datetime.strptime(period,'%Y-%m')
        except ValueError:raise ValidationError('ماه حقوقی باید با قالب YYYY-MM باشد.')
        rows=rows.filter(period=period)
    from .personnel_record_filters import filter_records
    rows=filter_records(rows,request.query_params)
    if request.query_params.get('summary')=='1':return Response({'count':0,'next':None,'previous':None,'results':[],'category_counts':counts,'payroll_periods':periods})
    from rest_framework.pagination import PageNumberPagination
    paginator=PageNumberPagination();paginator.page_size=30
    page=paginator.paginate_queryset(rows.prefetch_related('attachments'),request)
    response=paginator.get_paginated_response(RecordSerializer(page,many=True).data)
    response.data['category_counts']=counts
    response.data['payroll_periods']=periods
    totals=rows.aggregate(total=Sum('amount_minor'))
    response.data['filtered_total_rials']=str(Decimal(totals['total'] or 0)/10)
    return response

@api_view(['PATCH','DELETE'])
@permission_classes([IsAdminUser])
def record_detail(request,record_id):
    original = get_object_or_404(Record, pk=record_id)
    require(request,KIND_SCOPE[original.kind],True)
    with transaction.atomic():
        if original.kind == 'leave':
            from .leave_requests import locked_policy
            locked_policy()
        obj=get_object_or_404(Record.objects.select_for_update(),pk=record_id)
        get_user_model().objects.select_for_update().get(pk=obj.user_id)
        if obj.archived_at:
            if request.method=='DELETE':return Response(status=204)
            raise ValidationError('سابقه بایگانی‌شده قابل ویرایش نیست.')
        if obj.source and obj.kind not in ('penalty','tardiness'):raise ValidationError('سوابق واردشده فقط توسط سامانه مبدأ اصلاح می‌شوند.')
        previous_amount=obj.amount_minor
        if request.method=='DELETE':
            obj.archived_at=timezone.now();obj.save(update_fields=['archived_at']);audit(request,'personnel_record_archived',obj,{'source':obj.source,'kind':obj.kind,'amount_minor':previous_amount})
            return Response(status=204)
        serializer=RecordSerializer(obj,data=request.data,partial=True);serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():serializer.save();audit(request,'personnel_record_updated',obj,{'fields':list(serializer.validated_data),'source':obj.source,'amount_minor_before':previous_amount,'amount_minor_after':obj.amount_minor})
        except Exception as error:
            stored=getattr(serializer,'stored_attachment_path',None)
            if stored:stored.unlink(missing_ok=True)
            if isinstance(error,IntegrityError):raise ValidationError('دارایی هم‌اکنون به شخص دیگری اختصاص دارد.') from None
            raise
        return Response(serializer.data)

@api_view(['POST'])
@permission_classes([IsAdminUser])
def transfer(request,record_id):
    require(request,'assets',True)
    class Input(serializers.Serializer):
        user_id=serializers.IntegerField()
        occurred_at=serializers.DateTimeField()
        details=serializers.CharField(max_length=20000,allow_blank=True,default='')
    data=Input(data=request.data);data.is_valid(raise_exception=True);values=data.validated_data
    target=get_object_or_404(get_user_model(),pk=values['user_id'],is_active=True)
    with transaction.atomic():
        obj=get_object_or_404(Record.objects.select_for_update(),pk=record_id,kind__in=['sim','phone','desk','chair','instagram'],status='active',archived_at__isnull=True)
        if target.pk==obj.user_id:raise ValidationError('گیرنده باید فرد دیگری باشد.')
        if values['occurred_at']<obj.occurred_at or values['occurred_at']>timezone.now():raise ValidationError('زمان انتقال باید بین زمان تحویل و اکنون باشد.')
        if obj.kind=='instagram' and Record.objects.filter(user=target,kind='instagram',reference=obj.reference,status='active',archived_at__isnull=True).exists():raise ValidationError('گیرنده از قبل به این حساب دسترسی فعال دارد.')
        obj.status='closed';obj.ended_at=values['occurred_at'];obj.save(update_fields=['status','ended_at','updated_at'])
        try:
            new=Record.objects.create(user=target,kind=obj.kind,title=obj.title,reference=obj.reference,occurred_at=values['occurred_at'],details=values['details'],created_by=request.user)
        except IntegrityError:raise ValidationError('دسترسی یا دارایی هم‌زمان توسط درخواست دیگری ثبت شد؛ دوباره بررسی کنید.')
        audit(request,'personnel_asset_transferred',new,{'previous_record':str(obj.pk),'from_user':obj.user_id,'to_user':target.pk})
    return Response(RecordSerializer(new).data,status=201)

@api_view(['POST'])
@permission_classes([IsAdminUser])
def attachments(request,record_id):
    obj=get_object_or_404(Record,pk=record_id,archived_at__isnull=True);require(request,KIND_SCOPE[obj.kind],True)
    from .personnel_files import validate_document,save_document
    upload=request.FILES.get('file');validate_document(upload,obj.kind)
    path=None
    try:
        with transaction.atomic():
            obj=get_object_or_404(Record.objects.select_for_update(),pk=record_id,archived_at__isnull=True)
            attachment,path=save_document(obj,upload)
            audit(request,'personnel_attachment_added',attachment,{'record':str(obj.pk)})
    except Exception:
        if path:path.unlink(missing_ok=True)
        raise
    return Response(RecordSerializer(obj).data,status=201)

@api_view(['GET'])
@permission_classes([IsAdminUser])
def attachment_content(request,attachment_id):
    obj=get_object_or_404(PersonnelAttachment.objects.select_related('record'),pk=attachment_id);require(request,KIND_SCOPE[obj.record.kind])
    root=Path(settings.VIDEO_ROOT).resolve();path=(root/obj.storage_key).resolve()
    if not path.is_relative_to(root) or not path.is_file():return Response({'detail':'فایل یافت نشد.'},status=404)
    audit(request,'personnel_attachment_viewed',obj)
    inline=obj.mime_type in ('application/pdf','image/png','image/jpeg','image/webp') and request.query_params.get('download')!='1'
    response=FileResponse(path.open('rb'),as_attachment=not inline,filename=obj.name,content_type=obj.mime_type)
    response['Cache-Control']='private, no-store';response['X-Content-Type-Options']='nosniff';response['X-Frame-Options']='SAMEORIGIN';response['Content-Security-Policy']="default-src 'none'; frame-ancestors 'self'; sandbox"
    return response

@api_view(['GET','PUT'])
@permission_classes([IsAdminUser])
def admin_access(request,pk):
    if not request.user.is_superuser:raise PermissionDenied('فقط مدیر ارشد می‌تواند دسترسی مدیران را تغییر دهد.')
    target=get_object_or_404(get_user_model(),pk=pk)
    if request.method=='PUT':
        class Input(serializers.Serializer):
            is_admin=serializers.BooleanField()
            grants=serializers.DictField(child=serializers.ChoiceField(choices=['read','write']))
        data=Input(data=request.data);data.is_valid(raise_exception=True);v=data.validated_data
        if set(v['grants'])-set(SCOPES):raise ValidationError('حوزه دسترسی نامعتبر است.')
        if any(k in v['grants'] for k in ['personnel','payroll','attendance','assets','sales','broadcasts']):v['grants'].setdefault('accounts','read')
        if target.is_superuser:raise ValidationError('دسترسی مدیر ارشد از این بخش قابل تغییر نیست.')
        with transaction.atomic():
            target=get_user_model().objects.select_for_update().get(pk=pk)
            target.is_staff=v['is_admin'];target.save(update_fields=['is_staff'])
            AdminAccess.objects.update_or_create(user=target,defaults={'grants':v['grants'] if v['is_admin'] else {}})
            audit(request,'admin_access_changed',target,{'is_admin':target.is_staff,'grants':v['grants']})
    return Response({'is_admin':target.is_staff,'superuser':target.is_superuser,'grants':grants_for(target),'scopes':SCOPES})

class ReportRange(serializers.Serializer):
    start=serializers.DateField()
    end=serializers.DateField()
    team=serializers.IntegerField(required=False)
    user=serializers.IntegerField(required=False)
    def validate(self,v):
        if v['end']<v['start'] or (v['end']-v['start']).days>=366:raise ValidationError('بازه باید حداکثر ۳۶۶ روز و پایان پس از شروع باشد.')
        return v

@api_view(['GET'])
@permission_classes([IsAdminUser])
def report(request):
    require(request,'personnel');data=ReportRange(data=request.query_params);data.is_valid(raise_exception=True);v=data.validated_data
    start=timezone.make_aware(datetime.combine(v['start'],time.min));end=timezone.make_aware(datetime.combine(v['end']+timedelta(days=1),time.min))
    users=get_user_model().objects.order_by('pk')
    if v.get('user'):users=users.filter(pk=v['user'])
    if v.get('team'):
        # Team membership at any point in the selected period, not just today's team.
        users=users.filter(Q(team_memberships__ended_at__isnull=True)|Q(team_memberships__ended_at__gt=start),team_memberships__team_id=v['team'],team_memberships__started_at__lt=end).distinct()
    if users.count()>5000:raise ValidationError('برای گزارش، تیم یا فرد را انتخاب کنید.')
    permitted=[k for k,s in KIND_SCOPE.items() if has_scope(request,s)]
    rows=Record.objects.filter(user__in=users,archived_at__isnull=True,kind__in=permitted,occurred_at__lt=end).filter(Q(occurred_at__gte=start)|Q(kind__in=['attendance','leave'],ended_at__gt=start))
    grouped={}
    for r in rows:grouped.setdefault(r.user_id,[]).append(r)
    result=[]
    for user in users:
        records=[r for r in grouped.get(user.pk,[]) if r.status not in ['pending','rejected'] or r.kind=='leave']
        item={'id':user.pk,'name':user.get_full_name() or user.username}
        if has_scope(request,'attendance'):
            attendance=[r for r in records if r.kind=='attendance' and r.status not in ['rejected','pending']]
            leaves=[r for r in records if r.kind=='leave' and r.status=='approved']
            item.update(attendance_minutes=round(sum((min(r.ended_at,end)-max(r.occurred_at,start)).total_seconds()/60 for r in attendance)),leave_minutes=round(sum(r.minutes * (min(r.ended_at,end)-max(r.occurred_at,start)).total_seconds()/max(1,(r.ended_at-r.occurred_at).total_seconds()) for r in leaves)),tardiness_minutes=sum(r.minutes for r in records if r.kind=='tardiness' and r.status!='rejected'),attendance=[{'in':r.occurred_at,'out':r.ended_at,'title':r.title} for r in attendance])
        if has_scope(request,'payroll'):item.update(salary_tomans=sum((r.amount or Decimal(0) for r in records if r.kind=='salary'),Decimal(0)),paid_tomans=sum((r.amount or Decimal(0) for r in records if r.kind=='payment'),Decimal(0)))
        item['penalty_tomans']=sum((r.amount or Decimal(0) for r in records if r.kind=='penalty' and r.status!='rejected'),Decimal(0))
        if has_scope(request,'sales'):item.update(revenue_tomans=sum((r.amount or Decimal(0) for r in records if r.kind=='sale'),Decimal(0)),sales_count=sum(r.kind=='sale' for r in records))
        for key in ['salary_tomans','paid_tomans','penalty_tomans','revenue_tomans']:
            if key in item:item[key]=str(item[key])
        result.append(item)
    audit(request,'personnel_report_generated',request.user,{'start':str(v['start']),'end':str(v['end']),'count':len(result)})
    if request.query_params.get('export')=='csv':
        output=io.StringIO();fields=[k for k in result[0] if k!='attendance'] if result else ['id','name'];writer=csv.DictWriter(output,fieldnames=fields);writer.writeheader()
        for row in result:
            writer.writerow({k:("'"+str(row[k]) if isinstance(row[k],str) and row[k].startswith(('=','+','-','@','\t','\r')) else row[k]) for k in fields})
        response=HttpResponse('\ufeff'+output.getvalue(),content_type='text/csv; charset=utf-8');response['Content-Disposition']='attachment; filename=personnel-report.csv';response['Cache-Control']='private, no-store';return response
    return Response({'start':v['start'],'end':v['end'],'generated_at':timezone.now(),'currency':'TOMAN','results':result})

class BroadcastInput(serializers.Serializer):
    title=serializers.CharField(max_length=200)
    body=serializers.CharField(max_length=5000)
    channel=serializers.ChoiceField(choices=['announcement','message'])
    audience=serializers.ChoiceField(choices=['all','teams','users'])
    ids=serializers.ListField(child=serializers.IntegerField(min_value=1),max_length=1000,default=list)
    sms=serializers.BooleanField(default=False)
    request_key=serializers.UUIDField()
    def validate(self,v):
        if v['audience']!='all' and not v['ids']:raise ValidationError('گیرندگان را انتخاب کنید.')
        if v['audience']=='all' and v['ids']:raise ValidationError('ارسال همگانی نباید شناسه گیرنده داشته باشد.')
        return v

@api_view(['GET','POST'])
@permission_classes([IsAdminUser])
def broadcasts(request):
    require(request,'broadcasts',request.method=='POST')
    if request.method=='GET':
        return Response([{'id':str(b.pk),'title':b.title,'created_at':b.created_at,'channel':b.channel,'sms':b.sms,'audience':b.audience,'sms_status':list(b.deliveries.values('status').annotate(count=Count('pk')))} for b in PersonnelBroadcast.objects.order_by('-created_at')[:50]])
    data=BroadcastInput(data=request.data);data.is_valid(raise_exception=True);v=data.validated_data
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        existing=PersonnelBroadcast.objects.filter(request_key=v['request_key']).first()
        if existing:
            if existing.created_by_id!=request.user.pk:raise ValidationError('شناسه درخواست تکراری است.')
            if any([existing.title!=v['title'],existing.body!=v['body'],existing.channel!=v['channel'],existing.sms!=v['sms'],existing.audience['type']!=v['audience'],set(existing.audience['ids'])!=set(v['ids'])]):raise ValidationError('این شناسه برای متن یا مخاطبان دیگری استفاده شده است. فرم ارسال جدیدی باز کنید.')
            return Response({'id':str(existing.pk),'duplicate':True})
        users=get_user_model().objects.filter(is_active=True)
        ids=set(v['ids'])
        if v['audience']=='teams':
            if set(Team.objects.filter(pk__in=ids,active=True,deleted_at__isnull=True).values_list('pk',flat=True))!=ids:raise ValidationError('تیم انتخاب‌شده معتبر نیست.')
            users=users.filter(team_memberships__team_id__in=ids,team_memberships__ended_at__isnull=True).distinct()
        elif v['audience']=='users':
            users=users.filter(pk__in=ids)
            if set(users.values_list('pk',flat=True))!=ids:raise ValidationError('کاربر انتخاب‌شده پایان همکاری داشته یا نامعتبر است.')
        recipients=list(users)
        if not recipients:raise ValidationError('گیرنده فعالی پیدا نشد.')
        b=PersonnelBroadcast.objects.create(title=v['title'],body=v['body'],channel=v['channel'],audience={'type':v['audience'],'ids':v['ids'],'recipients':[u.pk for u in recipients]},sms=v['sms'],created_by=request.user,request_key=v['request_key'])
        if b.channel=='announcement':Notification.objects.bulk_create([Notification(user=u,kind='personnel_announcement',title=b.title,body=b.body,dedupe_key=f'personnel:{b.pk}:{u.pk}') for u in recipients])
        else:DirectMessage.objects.bulk_create([DirectMessage(user=u,sent_by=request.user,title=b.title,body=b.body) for u in recipients])
        if b.sms:
            SMSOutbox.objects.bulk_create([SMSOutbox(broadcast=b,user=u,phone=normalize_phone_number(u.username) or '',status='pending' if normalize_phone_number(u.username) else 'failed',error='' if normalize_phone_number(u.username) else 'invalid_phone') for u in recipients])
        audit(request,'personnel_broadcast_created',b,{'count':len(recipients),'sms':b.sms})
    return Response({'id':str(b.pk),'recipients':len(recipients),'sms_queued':b.sms},status=201)

@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def sales_import(request):
    token=settings.SALES_IMPORT_TOKEN
    if not token or not secrets.compare_digest(request.headers.get('Authorization','').encode('utf-8'),f'Bearer {token}'.encode('utf-8')):raise PermissionDenied('توکن اتصال معتبر نیست.')
    class Sale(serializers.Serializer):
        external_id=serializers.CharField(max_length=160)
        user_id=serializers.IntegerField(min_value=1)
        occurred_at=serializers.DateTimeField()
        amount=serializers.DecimalField(max_digits=18,decimal_places=2,min_value=Decimal(0))
        title=serializers.CharField(max_length=200)
    class Batch(serializers.Serializer):
        source=serializers.RegexField(r'^[a-zA-Z0-9_-]{1,80}$')
        sales=Sale(many=True,allow_empty=False,max_length=500)
    data=Batch(data=request.data);data.is_valid(raise_exception=True);v=data.validated_data
    ids=[r['external_id'] for r in v['sales']]
    if len(ids)!=len(set(ids)):raise ValidationError('شناسه فروش در بسته تکراری است.')
    user_ids={r['user_id'] for r in v['sales']}
    if set(get_user_model().objects.filter(pk__in=user_ids).values_list('pk',flat=True))!=user_ids:raise ValidationError('شناسه پرسنل معتبر نیست؛ هیچ رکوردی وارد نشد.')
    created=updated=0
    with transaction.atomic():
        for sale in v['sales']:
            obj,new=Record.objects.update_or_create(source=v['source'],external_id=sale['external_id'],defaults={**{k:sale[k] for k in ['user_id','occurred_at','amount','title']},'kind':'sale'})
            created+=new;updated+=not new
        AuditLog.objects.create(action='personnel_sales_imported',object_type='sales',object_id=v['source'],metadata={'created':created,'updated':updated})
    return Response({'created':created,'updated':updated,'currency':'TOMAN'})


@api_view(['POST'])
@permission_classes([IsAdminUser])
def equipment_handover(request,pk):
    require(request,'assets',True)
    class Input(serializers.Serializer):
        desk_number=serializers.CharField(max_length=200,required=False,allow_blank=True)
        chair_number=serializers.CharField(max_length=200,required=False,allow_blank=True)
        phone_serial=serializers.CharField(max_length=200,required=False,allow_blank=True)
        handed_over_at=serializers.DateTimeField()
        details=serializers.CharField(max_length=5000,required=False,allow_blank=True)
    data=Input(data=request.data);data.is_valid(raise_exception=True);values=data.validated_data
    items=[(kind,values.get(field,'')) for kind,field in [('desk','desk_number'),('chair','chair_number'),('phone','phone_serial')] if values.get(field)]
    if not items:raise ValidationError('شماره میز، صندلی یا سریال گوشی را وارد کنید.')
    rows=[]
    try:
        with transaction.atomic():
            user=get_object_or_404(get_user_model().objects.select_for_update(),pk=pk)
            for kind,reference in items:
                serializer=RecordSerializer(data={'kind':kind,'title':dict(Record.Kind.choices)[kind]+' تحویلی','occurred_at':values['handed_over_at'],'reference':reference,'status':'active','details':values.get('details','')},context={'user':user})
                serializer.is_valid(raise_exception=True)
                record=serializer.save(user=user,created_by=request.user)
                audit(request,'personnel_record_created',record,{'kind':kind,'handover':True})
                rows.append(record)
    except IntegrityError:raise ValidationError('یکی از تجهیزات هم‌اکنون تحویل فرد دیگری است؛ هیچ تغییری ذخیره نشد.') from None
    return Response(RecordSerializer(rows,many=True).data,status=201)
