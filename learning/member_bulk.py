"""Previewed, bounded, atomic and replay-safe bulk actions from the member list."""
from decimal import Decimal
from types import SimpleNamespace
from urllib.parse import urlencode
from django.contrib.auth import get_user_model
from django.core import signing
from django.db import transaction
from django.http import QueryDict
from rest_framework import serializers
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.exceptions import PermissionDenied,ValidationError
from rest_framework.response import Response
from .access import allowed
from .phones import normalize_phone_number
from .iranian_dates import parse_jalali,jalali_string
from .personnel_models import MemberBulkAction,PersonnelRecord,PersonnelBroadcast,SMSOutbox

SALT='learning.member-bulk.v1'
LIMIT=1000
FILTERS={'registered_from','registered_to','search','role','active','team','profile_status','script_status','login_status','device_code_status'}
def permission(user,kind,script_id=None):
 if kind not in ('sms','penalty'):raise ValidationError('نوع عملیات معتبر نیست.')
 if script_id and kind!='sms':raise ValidationError('این عملیات فقط برای پیامک اسکریپت است.')
 if not allowed(user,'training' if script_id else 'accounts') or not allowed(user,'broadcasts' if kind=='sms' else 'personnel',True):raise PermissionDenied('مجوز این عملیات را ندارید.')

class PreviewInput(serializers.Serializer):
 kind=serializers.ChoiceField(choices=['sms','penalty'])
 scope=serializers.ChoiceField(choices=['all','page'])
 page_size=serializers.IntegerField(min_value=1,max_value=500,default=12)
 page=serializers.IntegerField(min_value=1,max_value=1000000,default=1)
 filters=serializers.DictField(child=serializers.CharField(allow_blank=True,max_length=500))
 script_id=serializers.UUIDField(required=False)
 request_key=serializers.UUIDField()
 body=serializers.CharField(max_length=5000,required=False)
 description=serializers.CharField(max_length=2000,required=False)
 amount=serializers.DecimalField(max_digits=18,decimal_places=2,min_value=Decimal('0.01'),required=False)
 tag_id=serializers.IntegerField(required=False,min_value=1)
 user_ids=serializers.ListField(child=serializers.IntegerField(min_value=1),required=False,min_length=1,max_length=1000)
 date_jalali=serializers.CharField(max_length=20,required=False)
 def validate(self,v):
  if v.get('script_id'):
   from .script_progress import ProgressFilters
   if set(v['filters'])-(set(ProgressFilters().fields)-{'page','page_size','export'}):raise ValidationError('فیلتر نامعتبر است.')
  elif set(v['filters'])-FILTERS:raise ValidationError('فیلتر نامعتبر است.')
  required=['body'] if v['kind']=='sms' else ['description','amount','date_jalali']
  for key in required:
   if key not in v:raise ValidationError({key:'این مقدار الزامی است.'})
  if v['kind']=='penalty':
   v['date_jalali']=jalali_string(parse_jalali(v['date_jalali']))
   if v.get('tag_id'):
    from .personnel_models import PenaltyTag
    tag=PenaltyTag.objects.filter(pk=v['tag_id']).first()
    if not tag:raise ValidationError('برچسب معتبر نیست.')
    v['tag_name']=tag.name
  return v

def selected(user,v):
 if v.get('script_id'):
  from .models import Script
  from .script_progress import ProgressFilters, progress_rows
  script=Script.objects.filter(pk=v['script_id']).first()
  if not script:raise ValidationError('اسکریپت پیدا نشد.')
  filters=ProgressFilters(data=v['filters']);filters.is_valid(raise_exception=True)
  rows,_,_=progress_rows(script,filters.validated_data)
  if v['scope']=='page':rows=rows[(v['page']-1)*v['page_size']:v['page']*v['page_size']]
  ids=[row['user_id'] for row in rows[:LIMIT+1]]
  if len(ids)>LIMIT:raise ValidationError('حداکثر ۱۰۰۰ نفر در هر عملیات مجاز است. فیلترها را محدود کنید.')
  if not ids:raise ValidationError('هیچ عضوی مطابق این انتخاب وجود ندارد.')
  users=get_user_model().objects.in_bulk(ids)
  return [users[pk] for pk in ids if pk in users]
 from .views import AdminUserList
 view=AdminUserList();view.request=SimpleNamespace(user=user,query_params=QueryDict(urlencode(v['filters'])))
 qs=view.filter_queryset(view.get_queryset())
 if v.get('user_ids'):qs=qs.filter(pk__in=v['user_ids'])
 if v['scope']=='page':qs=qs[(v['page']-1)*v.get('page_size',12):v['page']*v.get('page_size',12)]
 users=list(qs[:LIMIT+1])
 if len(users)>LIMIT:raise ValidationError('حداکثر ۱۰۰۰ نفر در هر عملیات مجاز است. فیلترها را محدود کنید.')
 if not users:raise ValidationError('هیچ عضوی مطابق این انتخاب وجود ندارد.')
 return users

@api_view(['POST'])
@permission_classes([IsAdminUser])
def preview(request):
 data=PreviewInput(data=request.data);data.is_valid(raise_exception=True);v=data.validated_data;permission(request.user,v['kind'],v.get('script_id'))
 users=selected(request.user,v);rows=[];phones=set()
 for u in users:
  reason='پایان همکاری' if not u.is_active else 'شماره تماس نامعتبر' if not normalize_phone_number(u.username) else ''
  if v['kind']=='sms' and not reason:
   phone=normalize_phone_number(u.username)
   if phone in phones:reason='شماره تکراری در انتخاب'
   else:phones.add(phone)
  rows.append({'id':u.pk,'name':u.get_full_name().strip() or f'عضو {u.pk}','phone':u.username,'active':u.is_active,'eligible':not reason if v['kind']=='sms' else True,'skip_reason':reason if v['kind']=='sms' else ''})
 eligible=sum(r['eligible'] for r in rows)
 if not eligible:raise ValidationError('هیچ شماره فعال و معتبری برای ارسال وجود ندارد.')
 payload={k:str(v[k]) for k in (['body'] if v['kind']=='sms' else ['description','amount','date_jalali'])}
 ticket={'actor':request.user.pk,'kind':v['kind'],'request_key':str(v['request_key']),'filters':v['filters'],'scope':v['scope'],'page':v['page'],'page_size':v['page_size'],'payload':payload,'recipients':rows}
 if v.get('user_ids'):ticket['user_ids']=v['user_ids']
 if v.get('tag_name'):payload['tag_name']=v['tag_name']
 if v.get('script_id'):ticket['script_id']=str(v['script_id'])
 response=Response({'token':signing.dumps(ticket,salt=SALT,compress=True),'request_key':str(v['request_key']),'kind':v['kind'],'scope':v['scope'],'count':len(rows),'eligible':eligible,'skipped':len(rows)-eligible,'recipients':rows,'payload':payload,'total_amount':str(v['amount']*eligible) if v['kind']=='penalty' else None,'expires_in':600})
 response['Cache-Control']='private, no-store';return response

@api_view(['POST'])
@permission_classes([IsAdminUser])
@transaction.atomic
def commit(request):
 token=request.data.get('token')
 if not isinstance(token,str) or len(token)>500000:raise ValidationError('پیش‌نمایش معتبر نیست.')
 try:ticket=signing.loads(token,salt=SALT)
 except signing.BadSignature:raise ValidationError('پیش‌نمایش معتبر نیست.')
 if ticket['actor']!=request.user.pk:raise PermissionDenied('این پیش‌نمایش متعلق به شما نیست.')
 permission(request.user,ticket['kind'],ticket.get('script_id'))
 if ticket.get('script_id'):
  from .models import Script
  Script.objects.select_for_update().filter(pk=ticket['script_id']).first()
 actor=get_user_model().objects.select_for_update().get(pk=request.user.pk)
 if not actor.is_active or not actor.is_staff:raise PermissionDenied('دسترسی مدیریتی این حساب فعال نیست.')
 permission(actor,ticket['kind'],ticket.get('script_id'))
 existing=MemberBulkAction.objects.filter(pk=ticket['request_key']).first()
 if existing:
  if existing.actor_id!=request.user.pk or existing.payload!=ticket:raise ValidationError('شناسه عملیات برای انتخاب دیگری استفاده شده است.')
  return Response({**existing.result,'duplicate':True})
 try:signing.loads(token,salt=SALT,max_age=600)
 except signing.SignatureExpired:return Response({'detail':'پیش‌نمایش منقضی شده است. دوباره آن را تهیه کنید.'},status=409)
 rows=ticket['recipients'];ids=[r['id'] for r in rows]
 try:current_ids={u.pk for u in selected(request.user,ticket)}
 except ValidationError:current_ids=set()
 if current_ids!=set(ids):return Response({'detail':'فهرست مطابق فیلترها تغییر کرده است. پیش‌نمایش را دوباره تهیه و بررسی کنید.'},status=409)
 users={u.pk:u for u in get_user_model().objects.select_for_update().filter(pk__in=ids).order_by('pk')}
 if any(r['id'] not in users or users[r['id']].username!=r['phone'] or users[r['id']].is_active!=r['active'] or (users[r['id']].get_full_name().strip() or f'عضو {r["id"]}')!=r['name'] for r in rows):return Response({'detail':'حساب یا شماره برخی اعضا تغییر کرده است. پیش‌نمایش را دوباره بررسی کنید.'},status=409)
 batch=MemberBulkAction.objects.create(request_key=ticket['request_key'],actor=request.user,kind=ticket['kind'],payload=ticket,recipients=ids)
 eligible=[r for r in rows if r['eligible']];payload=ticket['payload'];result={'request_key':str(batch.pk),'kind':batch.kind,'count':len(eligible),'skipped':len(rows)-len(eligible)}
 if batch.kind=='sms':
  broadcast=PersonnelBroadcast.objects.create(title='پیامک اعضای اسکریپت' if ticket.get('script_id') else 'پیامک گروهی پرسنل',body=payload['body'],channel='message',sms=True,created_by=request.user,request_key=batch.pk,audience={'purpose':'member_bulk_sms',**({'script_id':ticket['script_id']} if ticket.get('script_id') else {}),'type':'users','ids':[r['id'] for r in eligible],'recipients':[r['id'] for r in eligible]})
  SMSOutbox.objects.bulk_create([SMSOutbox(broadcast=broadcast,user_id=r['id'],phone=normalize_phone_number(r['phone']),status='pending') for r in eligible])
  result.update(sms_queued=len(eligible),broadcast_id=str(broadcast.pk))
 else:
  when=parse_jalali(payload['date_jalali']);amount=Decimal(payload['amount']);record_ids=[]
  for r in eligible:
   record=PersonnelRecord.objects.create(user_id=r['id'],kind='penalty',title=payload.get('tag_name') or 'جریمه گروهی پرسنل',details=payload['description'],amount=amount,occurred_at=when,status='active',created_by=request.user,source='member_bulk_penalty',external_id=f'{batch.pk}:{r["id"]}')
   record_ids.append(str(record.pk))
  result.update(amount_per_person=str(amount),total_amount=str(amount*len(eligible)),date_jalali=payload['date_jalali'],records=record_ids)
 batch.result=result;batch.save(update_fields=['result'])
 from .models import AuditLog
 AuditLog.objects.create(actor=request.user,action='member_bulk_'+batch.kind,object_type='learning.MemberBulkAction',object_id=str(batch.pk),metadata={'count':len(eligible),'skipped':result['skipped'],'filters':ticket['filters'],'scope':ticket['scope'],**({'script_id':ticket['script_id']} if ticket.get('script_id') else {})})
 return Response({**result,'duplicate':False},status=201)
