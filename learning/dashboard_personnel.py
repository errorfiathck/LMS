"""Permission-scoped personnel overview; all endpoints are strictly read-only."""
from django.contrib.auth import get_user_model
from django.db.models import Q, Count
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError, NotFound
from rest_framework.response import Response
from .access import allowed
from .personnel_models import Team, TeamMembership, PersonnelRecord

GROUPS={
 'personnel_files':('پرونده و تعهدات','personnel',['contract','agreement','promissory','check','penalty']),
 'payroll_records':('حقوق و پرداخت‌ها','payroll',['salary','payment','payslip','receipt']),
 'attendance_records':('حضور، مرخصی و تأخیر','attendance',['attendance','leave','tardiness']),
 'asset_records':('اموال و دسترسی‌ها','assets',['sim','phone','desk','chair','instagram']),
 'sales_records':('سوابق فروش','sales',['sale']),
}

def sections(user):
 result=[]
 if allowed(user,'accounts'):result.extend([('teams','تیم‌های سازمان','درخت تیم‌ها ← اعضا ← مشخصات و خلاصه پرونده','پرسنل'),('staff','تمام پرسنل','همه حساب‌ها؛ شامل مدیران و اعضای بدون تیم','پرسنل')])
 for key,(title,scope,kinds) in GROUPS.items():
  if allowed(user,scope):result.append((key,title,'سوابق ثبت‌شده و بایگانی‌نشده؛ برای مدیریت جزئیات به پرسنل بروید','پرسنل'))
 return result

def records(key):return PersonnelRecord.objects.filter(kind__in=GROUPS[key][2],archived_at__isnull=True)

def counts(user):
 result={}
 if allowed(user,'accounts'):result.update(teams=Team.objects.filter(deleted_at__isnull=True).count(),staff=get_user_model().objects.count())
 for key,(_,scope,_) in GROUPS.items():
  if allowed(user,scope):result[key]=records(key).count()
 return result

def members(request):
 if not allowed(request.user,'accounts'):raise PermissionDenied('دسترسی به اطلاعات پرسنل ندارید.')
 team=request.query_params.get('team','');search=request.query_params.get('search','').strip()[:200]
 try:page=int(request.query_params.get('page',1))
 except ValueError:raise ValidationError('شماره صفحه معتبر نیست.')
 if not 1<=page<=1000000:raise ValidationError('شماره صفحه معتبر نیست.')
 current=TeamMembership.objects.filter(ended_at__isnull=True,team__deleted_at__isnull=True)
 if team=='unassigned':qs=get_user_model().objects.exclude(pk__in=current.values('user_id'));title='بدون تیم'
 else:
  try:obj=Team.objects.get(pk=int(team),deleted_at__isnull=True)
  except (ValueError,TypeError,Team.DoesNotExist):raise NotFound('تیم یافت نشد.')
  title=obj.name;qs=get_user_model().objects.filter(pk__in=current.filter(team=obj).values('user_id'))
 from .personnel_filters import filter_employment_status
 qs=filter_employment_status(qs,request.query_params)
 if search:
  names=Q()
  for term in search.split():names &= Q(first_name__icontains=term)|Q(last_name__icontains=term)
  qs=qs.filter(names|Q(username__icontains=search))
 from .member_pagination import overview_page_size
 size=overview_page_size(request)
 total=qs.count();users=list(qs.order_by('first_name','last_name','pk')[(page-1)*size:page*size]);ids=[u.pk for u in users]
 from .models import ScriptAssignment
 training={r['user_id']:r['n'] for r in ScriptAssignment.objects.filter(user_id__in=ids).values('user_id').annotate(n=Count('pk'))}
 membership={m.user_id:m for m in current.filter(user_id__in=ids,team_id=obj.pk)} if team!='unassigned' else {}
 kinds=[k for _,scope,ks in GROUPS.values() if allowed(request.user,scope) for k in ks]
 ledger={}
 for r in PersonnelRecord.objects.filter(user_id__in=ids,kind__in=kinds,archived_at__isnull=True).values('user_id','kind').annotate(n=Count('pk')):ledger[(r['user_id'],r['kind'])]=r['n']
 result=[]
 for u in users:
  fields=[{'label':'شماره تماس','value':u.username},{'label':'وضعیت حساب','value':'فعال' if u.is_active else 'پایان همکاری'},{'label':'نقش','value':'مدیر ارشد' if u.is_superuser else 'مدیر' if u.is_staff else 'عضو تیم'},{'label':'ایجاد حساب','value':u.date_joined,'type':'date'}]
  if u.pk in membership:fields.append({'label':'عضویت از','value':membership[u.pk].started_at,'type':'date'})
  if allowed(request.user,'training'):fields.append({'label':'مسیرهای تخصیص‌یافته','value':training.get(u.pk,0)})
  for _,(label,scope,ks) in GROUPS.items():
   if allowed(request.user,scope):fields.append({'label':label,'value':sum(ledger.get((u.pk,k),0) for k in ks)})
  result.append({'id':str(u.pk),'name':u.get_full_name().strip() or f'عضو {u.pk}','active':u.is_active,'fields':fields})
 response=Response({'team':team,'title':title,'count':total,'page':page,'page_size':size,'pages':max(1,(total+size-1)//size),'results':result})
 response['Cache-Control']='private, no-store';return response
