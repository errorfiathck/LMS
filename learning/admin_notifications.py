"""Scoped administrative inbox backed by the original records, not duplicated alerts."""
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.exceptions import PermissionDenied,ValidationError
from rest_framework.response import Response
from .access import allowed
from .models import ProfileChangeRequest,QuizAttempt,Notification,QuizQuestionReport
from . import question_reports
from .personnel_models import PersonnelRecord,SMSOutbox
from .profile_requests import pack

LABELS={'question_reports':'گزارش پرسش آزمون','corrections':'اصلاح اطلاعات','leave':'درخواست مرخصی','requests':'سایر درخواست‌های پرسنلی','fines':'جریمه‌ها','exams':'نتایج آزمون','sms':'وضعیت پیامک'}
def sources(user):
 result={}
 if question_reports.can_view(user):result['question_reports']=QuizQuestionReport.objects.select_related('user')
 if allowed(user,'accounts'):result['corrections']=ProfileChangeRequest.objects.select_related('user')
 if allowed(user,'attendance'):result['leave']=PersonnelRecord.objects.filter(kind='leave',archived_at__isnull=True).select_related('user')
 from .personnel import KIND_SCOPE
 kinds=[k for k,s in KIND_SCOPE.items() if k not in ('leave','penalty') and allowed(user,s)]
 if kinds:result['requests']=PersonnelRecord.objects.filter(kind__in=kinds,archived_at__isnull=True,status__in=['pending','approved','rejected']).select_related('user')
 if allowed(user,'personnel'):result['fines']=PersonnelRecord.objects.filter(kind='penalty',archived_at__isnull=True).select_related('user')
 if allowed(user,'reports'):result['exams']=QuizAttempt.objects.filter(finished_at__isnull=False).select_related('assignment__user','resource')
 if allowed(user,'broadcasts'):result['sms']=SMSOutbox.objects.select_related('user','broadcast')
 return result

def attention(kind,qs):
 if kind=='question_reports':return qs.filter(reviewed_at__isnull=True)
 return qs.filter(status__in=['failed','uncertain']) if kind=='sms' else qs.none() if kind=='exams' else qs.filter(status='pending')

@api_view(['GET'])
@permission_classes([IsAdminUser])
def inbox(request):
 qsmap=sources(request.user);kind=request.query_params.get('type','all');state=request.query_params.get('status','attention');search=request.query_params.get('search','').strip()[:200]
 if kind!='all' and kind not in LABELS:raise ValidationError('نوع اعلان معتبر نیست.')
 if kind!='all' and kind not in qsmap:raise PermissionDenied('به این نوع اعلان دسترسی ندارید.')
 if state not in ('attention','all','resolved'):raise ValidationError('وضعیت معتبر نیست.')
 try:page=int(request.query_params.get('page',1))
 except ValueError:raise ValidationError('صفحه معتبر نیست.')
 if not 1<=page<=1000000:raise ValidationError('صفحه معتبر نیست.')
 counts={key:attention(key,qs).count() for key,qs in qsmap.items()};refs=[];filtered={}
 for key,qs in qsmap.items():
  if kind!='all' and kind!=key:continue
  if state=='attention':qs=attention(key,qs)
  elif state=='resolved':qs=qs.exclude(pk__in=attention(key,qs).values('pk'))
  if search:
   prefix='assignment__user__' if key=='exams' else 'user__'
   for term in search.split():
    match=Q(**{prefix+'first_name__icontains':term})|Q(**{prefix+'last_name__icontains':term})
    if key in ('leave','requests','fines'):match|=Q(title__icontains=term)
    if key=='exams':match|=Q(resource__title__icontains=term)
    if key=='question_reports':match|=Q(quiz_title__icontains=term)|Q(script_title__icontains=term)|Q(description__icontains=term)
    if key=='sms':match|=Q(broadcast__title__icontains=term)
    qs=qs.filter(match)
  filtered[key]=qs
  field='started_at' if key=='exams' else 'broadcast__created_at' if key=='sms' else 'created_at'
  refs.extend((at,key,str(pk)) for pk,at in qs.values_list('pk',field))
 refs.sort(reverse=True);count=len(refs);chosen=refs[(page-1)*20:page*20];items={}
 for key,qs in filtered.items():
  for obj in qs.filter(pk__in=[pk for _,k,pk in chosen if k==key]):items[(key,str(obj.pk))]=obj
 results=[]
 for at,key,pk in chosen:
  o=items.get((key,pk))
  if o is None:continue
  user=o.assignment.user if key=='exams' else o.user;row={'id':pk,'type':key,'label':LABELS[key],'person':user.get_full_name() or f'عضو {user.pk}','created_at':at,'can_review':False}
  if key=='question_reports':
   row.update(title=o.quiz_title,status='reviewed' if o.reviewed_at else 'pending',details=o.description,
    question_report={'number':o.question_index+1,'script':o.script_title,'attempt_id':str(o.attempt_id),**o.question},
    can_review=not o.reviewed_at and question_reports.can_review(request.user))
  elif key=='corrections':row.update(title='درخواست اصلاح اطلاعات',status=o.status,details=o.reason,change=pack(o,request.user,True))
  elif key=='sms':row.update(title=o.broadcast.title,status=o.status,details='وضعیت ارسال: '+o.status+'؛ تعداد تلاش: '+str(o.attempts))
  elif key=='exams':row.update(title=o.resource.title,status='passed' if o.passed else 'failed',details=f'نمره: {o.score}٪؛ علت پایان: '+{'absence':'پایان مهلت بازگشت','timeout':'پایان زمان','submitted':'ثبت پاسخ‌ها','cheating':'تقلب'}.get(o.reason,o.reason))
  else:
   row.update(title=o.title,status=o.status,details=o.details)
   if key=='fines':row['details']=f'مبلغ: {o.amount or 0} تومان\n'+o.details
   if key=='leave':row.update(start=o.occurred_at,end=o.ended_at,minutes=o.minutes,can_review=allowed(request.user,'attendance',True) and o.user_id!=request.user.pk and o.status=='pending' and not o.source)
  results.append(row)
 response=Response({'results':results,'count':count,'page':page,'pages':max(1,(count+19)//20),'attention_count':sum(counts.values()),'types':[{'key':key,'label':LABELS[key],'attention':counts[key]} for key in qsmap]});response['Cache-Control']='private, no-store';return response

@api_view(['POST'])
@permission_classes([IsAdminUser])
@transaction.atomic
def review_leave(request,pk):
 if not allowed(request.user,'attendance',True):raise PermissionDenied('مجوز بررسی مرخصی ندارید.')
 from .leave_requests import locked_policy
 locked_policy()
 obj=get_object_or_404(PersonnelRecord.objects.select_for_update(),pk=pk,kind='leave',archived_at__isnull=True)
 if obj.user_id==request.user.pk or obj.source:raise PermissionDenied('این درخواست باید از مسیر مجاز دیگری بررسی شود.')
 if obj.status!='pending':return Response({'detail':'این درخواست قبلاً بررسی شده است.'},status=409)
 decision=request.data.get('decision')
 if decision not in ('approve','reject'):raise ValidationError('تصمیم معتبر نیست.')
 from .personnel import audit,RecordSerializer
 serializer=RecordSerializer(obj,data={'status':'approved' if decision=='approve' else 'rejected'},partial=True);serializer.is_valid(raise_exception=True);serializer.save();audit(request,'leave_reviewed',obj,{'decision':decision})
 Notification.objects.get_or_create(dedupe_key=f'leave-review:{obj.pk}',defaults={'user':obj.user,'kind':'leave_reviewed','title':'نتیجه درخواست مرخصی','body':obj.title+'؛ '+obj.get_status_display()})
 return Response({'status':obj.status})
