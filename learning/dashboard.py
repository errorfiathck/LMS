"""Read-only operational overview. No quiz/penalty/SMS side effects on reads."""
from collections import defaultdict
from django.db.models import Prefetch, Q, Count, Avg
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError, PermissionDenied
from .access import allowed
from .models import Script, ScriptResource, ScriptAssignment, ScriptActivityEvent, QuizAttempt, ProfileChangeRequest
from .personnel_models import TeamMembership, SMSOutbox, Team
from . import dashboard_personnel as personnel

SECTIONS=[
 ('users','فراگیران دارای تخصیص','هر فرد فقط یک‌بار؛ همراه با تمام مسیرهای تخصیص‌یافته','اسکریپت'),
 ('assignments','تخصیص اسکریپت','هر مسیر اختصاص‌یافته به یک فرد، یک تخصیص است','اسکریپت'),
 ('scripts','اسکریپت‌ها','مسیرهای منتشرشده و پیش‌نویس','اسکریپت'),
 ('completed','تخصیص‌های تکمیل‌شده','تمام مراحل الزامی تکمیل شده‌اند','اسکریپت'),
 ('incomplete','تخصیص‌های ناتمام','مسیرهای باقی‌مانده برای پیگیری','پیگیری'),
 ('unstarted','آموزش‌های شروع‌نشده','هنوز هیچ مرحله‌ای شروع نشده است','پیگیری'),
 ('engagement','زمان تعامل ثبت‌شده','جمع زمان تعامل مراحل؛ این مقدار ساعت حضور کاری نیست','اسکریپت'),
 ('events','رویدادهای یادگیری','رویدادهای آموزشی ثبت‌شده، از جدید به قدیم','اسکریپت'),
 ('active_exams','آزمون‌های باز','تلاش‌هایی که هنوز نتیجه نهایی ندارند؛ زمان پایان نیز نمایش داده می‌شود','آزمون'),
 ('exam_results','نتایج آزمون','قبولی، مردودی و علت پایان هر تلاش','آزمون'),
 ('absences','خروج طولانی از آزمون','سوابق آزمون‌های پایان‌یافته به دلیل بازنگشتن در مهلت مجاز؛ هشدار یا جریمه','پیگیری'),
 ('profile_requests','درخواست‌های اصلاح پروفایل','درخواست‌های در انتظار بررسی مدیر','پرسنل'),
 ('sms_attention','پیامک‌های نیازمند بررسی','ناموفق یا وضعیت ارسال نامشخص؛ ارسال مجدد خودکار انجام نمی‌شود','ارتباطات'),
]

def visible_sections(user):
 return personnel.sections(user)+[s for s in SECTIONS if (s[0]!='profile_requests' or allowed(user,'accounts')) and (s[0]!='sms_attention' or allowed(user,'broadcasts'))]

def name(user):return user.get_full_name().strip() or f'عضو {user.pk}'

def facts(**values):return [{'label':k,'value':v} for k,v in values.items()]

from .performance_highlights import performance_highlight,combine_highlights

def assignments():
 rows=list(ScriptAssignment.objects.filter(script__archived_at__isnull=True).select_related('user','script').prefetch_related('progress',Prefetch('script__resources',queryset=ScriptResource.objects.filter(parent__isnull=True),to_attr='overview_resources')).order_by('-assigned_at','pk'))
 scores={r['assignment_id']:r['average'] for r in QuizAttempt.objects.filter(assignment_id__in=[a.pk for a in rows],finished_at__isnull=False).values('assignment_id').annotate(average=Avg('score'))}
 for a in rows:
  resources=a.script.overview_resources;required=[r for r in resources if r.required] or resources
  progress=list(a.progress.all());by_id={p.resource_id:p for p in progress}
  count=sum(bool(by_id.get(r.pk) and by_id[r.pk].state=='completed') for r in required)
  a.overview_done=bool(required) and count==len(required)
  a.overview_percent=round(count*100/len(required)) if required else 0
  a.overview_seconds=round(sum(p.engaged_seconds for p in progress))
  a.overview_started=any(p.started_at or p.state in ('in_progress','completed') for p in progress)
  a.overview_performance=performance_highlight(started=a.overview_started,completed=a.overview_done,average=scores.get(a.pk),failed=a.outcome=='failed')
 return rows

def summary(user):
 rows=assignments();done=sum(a.overview_done for a in rows)
 counts={'users':len({a.user_id for a in rows}),'assignments':len(rows),'scripts':Script.objects.count(),'completed':done,'incomplete':len(rows)-done,'unstarted':sum(not a.overview_started and not a.overview_done for a in rows),'engagement':sum(a.overview_seconds for a in rows),'events':ScriptActivityEvent.objects.count(),'active_exams':QuizAttempt.objects.filter(finished_at__isnull=True).count(),'exam_results':QuizAttempt.objects.filter(finished_at__isnull=False).count(),'absences':QuizAttempt.objects.filter(reason='absence',finished_at__isnull=False).count()}
 if allowed(user,'accounts'):counts['profile_requests']=ProfileChangeRequest.objects.filter(status='pending').count()
 if allowed(user,'broadcasts'):counts['sms_attention']=SMSOutbox.objects.filter(status__in=['failed','uncertain']).count()
 counts.update(personnel.counts(user))
 return {**{'users':counts['users'],'assignments':counts['assignments'],'video_assignments':counts['scripts'],'completed':done,'incomplete':counts['incomplete'],'verified_seconds':counts['engagement'],'sessions':counts['events']},'generated_at':timezone.now(),'sections':[{'key':key,'title':title,'hint':hint,'group':group,'value':counts[key],'unit':'seconds' if key=='engagement' else 'count'} for key,title,hint,group in visible_sections(user)]}

def detail(request):
 key=request.query_params.get('section','users');visible={s[0]:s for s in visible_sections(request.user)}
 if key not in {s[0] for s in SECTIONS}|{'teams','staff',*personnel.GROUPS}:raise ValidationError('بخش گزارش معتبر نیست.')
 if key not in visible:raise PermissionDenied('دسترسی به این گزارش ندارید.')
 try:page=int(request.query_params.get('page',1))
 except ValueError:raise ValidationError('شماره صفحه معتبر نیست.')
 if page<1 or page>1000000:raise ValidationError('شماره صفحه معتبر نیست.')
 query=request.query_params.get('search','').strip()[:200];show_phone=allowed(request.user,'accounts')
 from .member_pagination import overview_page_size
 size=overview_page_size(request)
 def person(user):return {'person':name(user),'phone':user.username if show_phone else '',**({'user_id':user.pk} if show_phone else {})}
 def row(id,title,subtitle='',user=None,at=None,fields=None):return {'id':str(id),'title':title,'subtitle':subtitle,'at':at,'fields':fields or [],**(person(user) if user else {})}
 def matches(r):return not query or query.casefold() in ' '.join(str(v) for v in [r.get('title'),r.get('subtitle'),r.get('person'),r.get('phone'),*[f['value'] for f in r['fields']]]).casefold()
 rows=[];offset=(page-1)*size
 if key in ('users','assignments','completed','incomplete','unstarted','engagement'):
  all_rows=assignments()
  if key=='users':
   from .personnel_filters import filter_employment_status
   from django.contrib.auth import get_user_model
   ids=set(filter_employment_status(get_user_model().objects.all(),request.query_params).values_list('pk',flat=True))
   all_rows=[a for a in all_rows if a.user_id in ids]
  team_names=defaultdict(list)
  for m in TeamMembership.objects.filter(ended_at__isnull=True,team__deleted_at__isnull=True).select_related('team').order_by('team__name'):team_names[m.user_id].append(m.team.name)
  teams={uid:'، '.join(names) for uid,names in team_names.items()}
  if key=='users':
   grouped=defaultdict(list)
   for a in all_rows:grouped[a.user_id].append(a)
   for items in grouped.values():
    u=items[0].user
    rows.append(row(u.pk,name(u),teams.get(u.pk,'بدون تیم'),u,fields=facts(**{'وضعیت حساب':'فعال' if u.is_active else 'پایان همکاری','تعداد مسیر':len(items),'مسیرهای تخصیص‌یافته':'\n'.join(f'{a.script.title} — {a.overview_percent}٪'+(' · تکمیل‌شده' if a.overview_done else ' · ناتمام') for a in items)})))
    rows[-1]['performance']=combine_highlights(a.overview_performance for a in items)
  else:
   for a in all_rows:
    if key=='completed' and not a.overview_done or key=='incomplete' and a.overview_done or key=='unstarted' and (a.overview_started or a.overview_done):continue
    rows.append(row(a.pk,a.script.title,teams.get(a.user_id,'بدون تیم'),a.user,a.assigned_at,facts(**{'پیشرفت':f'{a.overview_percent}٪','وضعیت':'تکمیل‌شده' if a.overview_done else 'در حال یادگیری' if a.overview_started else 'شروع‌نشده','انتشار':'منتشرشده' if a.script.is_published else 'پیش‌نویس','تعامل (دقیقه)':round(a.overview_seconds/60,1)})))
    rows[-1]['script_id']=str(a.script_id)
    rows[-1]['performance']=a.overview_performance
  rows=[r for r in rows if matches(r)];total=len(rows);results=rows[offset:offset+size]
 else:
  if key=='teams':
   qs=Team.objects.filter(deleted_at__isnull=True).annotate(member_count=Count('memberships',filter=Q(memberships__ended_at__isnull=True))).order_by('name','pk')
   if query:qs=qs.filter(name__icontains=query)
   render=lambda t:{**row(t.pk,t.name,'فعال' if t.active else 'بایگانی‌شده'),'member_count':t.member_count}
  elif key=='staff':
   from django.contrib.auth import get_user_model
   from .personnel_filters import filter_employment_status
   qs=filter_employment_status(get_user_model().objects.all(),request.query_params).order_by('first_name','last_name','pk')
   if query:
    names=Q()
    for term in query.split():names &= Q(first_name__icontains=term)|Q(last_name__icontains=term)
    qs=qs.filter(names|Q(username__icontains=query))
   render=lambda u:row(u.pk,name(u),'فعال' if u.is_active else 'پایان همکاری',u,u.date_joined,facts(**{'نقش':'مدیر ارشد' if u.is_superuser else 'مدیر' if u.is_staff else 'عضو تیم'}))
  elif key in personnel.GROUPS:
   qs=personnel.records(key).select_related('user').order_by('-occurred_at','pk')
   for term in query.split():qs=qs.filter(Q(title__icontains=term)|Q(user__first_name__icontains=term)|Q(user__last_name__icontains=term))
   render=lambda r:row(r.pk,r.title,r.get_kind_display(),r.user,r.occurred_at,facts(**{'وضعیت':r.get_status_display(),'مبلغ (تومان)':r.amount if r.amount is not None else '—','شرح':r.details or '—'}))
  elif key=='scripts':
   qs=Script.objects.annotate(members=Count('assignments')).order_by('-created_at','pk')
   if query:qs=qs.filter(title__icontains=query)
   render=lambda s:row(s.pk,s.title,'منتشرشده' if s.is_published else 'پیش‌نویس',at=s.created_at,fields=facts(**{'تعداد تخصیص':s.members}))
  elif key=='profile_requests':
   qs=ProfileChangeRequest.objects.filter(status='pending').select_related('user').order_by('-created_at','pk')
   if query:qs=qs.filter(Q(user__first_name__icontains=query)|Q(user__last_name__icontains=query)|Q(user__username__icontains=query))
   render=lambda r:row(r.pk,'درخواست اصلاح پروفایل','در انتظار بررسی',r.user,r.created_at,facts(**{'علت درخواست':r.reason or 'ثبت نشده'}))
  elif key=='sms_attention':
   qs=SMSOutbox.objects.filter(status__in=['failed','uncertain']).select_related('user','broadcast').order_by('-pk')
   if query:qs=qs.filter(Q(user__first_name__icontains=query)|Q(user__last_name__icontains=query)|Q(broadcast__title__icontains=query))
   render=lambda s:row(s.pk,s.broadcast.title,'ناموفق' if s.status=='failed' else 'ارسال نامشخص؛ قبل از ارسال مجدد بررسی شود',s.user,s.broadcast.created_at,facts(**{'تعداد تلاش':s.attempts,'وضعیت':s.status}))
  else:
   if key=='events':qs=ScriptActivityEvent.objects.select_related('assignment__user','assignment__script','resource').order_by('-created_at','pk')
   else:
    qs=QuizAttempt.objects.select_related('assignment__user','assignment__script','resource','penalty').order_by('-started_at','pk')
    qs=qs.filter(finished_at__isnull=key=='active_exams')
    if key=='absences':qs=qs.filter(reason='absence')
   if query:
    search=Q(assignment__user__first_name__icontains=query)|Q(assignment__user__last_name__icontains=query)|Q(assignment__script__title__icontains=query)|Q(resource__title__icontains=query)
    if show_phone:search|=Q(assignment__user__username__icontains=query)
    qs=qs.filter(search)
   if key=='events':
    render=lambda e:row(e.pk,e.resource.title if e.resource else e.assignment.script.title,e.assignment.script.title,e.assignment.user,e.created_at,facts(**{'رویداد':{'open':'باز کردن مرحله','complete':'تکمیل مرحله','heartbeat':'ثبت حضور آموزشی','quiz_started':'شروع آزمون','quiz_passed':'قبولی در آزمون','quiz_failed':'مردودی در آزمون','quiz_away':'خروج از برگه آزمون','quiz_returned':'بازگشت به آزمون','quiz_absence':'پایان آزمون پس از خروج طولانی','quiz_timeout':'پایان زمان آزمون','script_restarted':'مرور دوباره آموزش','penalty_applied':'ثبت جریمه','skip':'این مرحله را می‌دانم'}.get(e.action,e.action)}))
   else:
    from .quiz_flow import serialize_attempt
    def render(a):
     fields=facts(**{'نتیجه':('قبول' if a.passed else 'مردود') if a.finished_at else 'در انتظار نتیجه','نمره':f'{a.score}٪' if a.finished_at else '—','علت پایان':{'absence':'پایان مهلت بازگشت','timeout':'پایان زمان','submitted':'ثبت پاسخ‌ها','cheating':'تقلب'}.get(a.reason,'آزمون باز')})
     if a.finished_at:fields+=facts(**{'جریمه (تومان)':serialize_attempt(a)['penalty_tomans']})
     else:fields.append({'label':'مهلت آزمون','value':a.expires_at,'type':'date'})
     return row(a.pk,a.resource.title,a.assignment.script.title,a.assignment.user,a.finished_at or a.started_at,fields)
  total=qs.count();objects=list(qs[offset:offset+size]);results=[render(x) for x in objects]
  for obj,result in zip(objects,results):
   if key=='scripts':result['script_id']=str(obj.pk)
   elif key in ('events','active_exams','exam_results','absences'):result['script_id']=str(obj.assignment.script_id)
 extra={}
 if key=='teams':
  from django.contrib.auth import get_user_model
  extra['unassigned_count']=get_user_model().objects.exclude(pk__in=TeamMembership.objects.filter(ended_at__isnull=True,team__deleted_at__isnull=True).values('user_id')).count()
 response=Response({**extra,'section':key,'title':visible[key][1],'count':total,'page':page,'page_size':size,'pages':max(1,(total+size-1)//size),'results':results})
 response['Cache-Control']='private, no-store'
 return response
