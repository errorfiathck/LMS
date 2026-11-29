"""Personnel directory filters share the real completion policy; reads never start deadlines."""
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from .models import UserProfile
from .profile_data import missing_fields

def filter_directory(users,params):
 from datetime import timedelta
 from .iranian_dates import parse_jalali
 boundaries={}
 for key in ('registered_from','registered_to'):
  if params.get(key):
   try:boundaries[key]=parse_jalali(params[key]).replace(hour=0)
   except ValidationError as exc:raise ValidationError({key:exc.detail})
 if len(boundaries)==2 and boundaries['registered_from']>boundaries['registered_to']:
  raise ValidationError({'registered_to':'تاریخ پایان نباید قبل از تاریخ شروع باشد.'})
 if 'registered_from' in boundaries:users=users.filter(date_joined__gte=boundaries['registered_from'])
 if 'registered_to' in boundaries:users=users.filter(date_joined__lt=boundaries['registered_to']+timedelta(days=1))
 for key,choices in {'profile_status':('','complete','incomplete','overdue'),'script_status':('','assigned','unassigned'),'login_status':('','never','logged_in'),'device_code_status':('','entered','missing')}.items():
  if params.get(key,'') not in choices:raise ValidationError({key:'فیلتر معتبر نیست.'})
 device_code=params.get('device_code_status','')
 if device_code:
  from django.db.models import Exists,OuterRef
  from .models import ClockIdentity
  users=users.alias(has_device_code=Exists(ClockIdentity.objects.filter(user_id=OuterRef('pk')))).filter(has_device_code=device_code=='entered')
 script=params.get('script_status','')
 if script:
  from django.db.models import Exists,OuterRef
  from .models import ScriptAssignment
  users=users.alias(has_script=Exists(ScriptAssignment.objects.filter(user_id=OuterRef('pk'),script__archived_at__isnull=True))).filter(has_script=script=='assigned')
 login=params.get('login_status','')
 if login:
  from django.db.models import Exists,OuterRef,Q
  from .models import AuditLog
  users=users.alias(confirmed_login=Exists(AuditLog.objects.filter(actor_id=OuterRef('pk'),action__in=['otp_login','login'])))
  evidence=Q(last_login__isnull=False)|Q(confirmed_login=True)
  users=users.filter(evidence) if login=='logged_in' else users.exclude(evidence)
 status=params.get('profile_status','')
 if status:
  ids=[];now=timezone.now()
  for user in users.select_related('personal_profile').iterator(chunk_size=500):
   try:profile=user.personal_profile
   except UserProfile.DoesNotExist:profile=UserProfile(user=user)
   incomplete=bool(missing_fields(user,profile))
   match=not incomplete if status=='complete' else incomplete
   if status=='overdue':match=incomplete and profile.completion_due_at is not None and profile.completion_due_at<=now
   if match:ids.append(user.pk)
  users=users.filter(pk__in=ids)
 return users


def filter_employment_status(users,params,default='1'):
 status=params.get('active',default)
 if status not in ('','1','0'):raise ValidationError({'active':'وضعیت همکاری معتبر نیست.'})
 return users.filter(is_active=status=='1') if status else users
