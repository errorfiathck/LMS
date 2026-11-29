from datetime import datetime,date,timedelta
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.utils import timezone
from .models import AttendancePolicy,ClockEvent,AttendanceHoliday,AttendanceSuspension
from .personnel_models import PersonnelRecord,SMSOutbox
from .attendance_penalties import TZ
from .missing_checkout import reconcile,SOURCE

class MissingCheckoutTests(TestCase):
 def setUp(self):
  self.user=get_user_model().objects.create_user(username='+989121234567')
  self.policy=AttendancePolicy.objects.create(checkout_effective_date=date(2026,11,22))
 def at(self,v,day='2026-11-22'):return datetime.fromisoformat(day+'T'+v).replace(tzinfo=TZ)
 def scan(self,v,day='2026-11-22'):
  at=self.at(v,day);return ClockEvent.objects.create(user=self.user,source='zamanpardaz',serial_number='clock',external_id=at.isoformat(),enrollid=1,time=at,attendance_at=at,mode=8,inout=0,event=0)
 def test_exact_cutoff_idempotence_withdrawal_sms_and_next_day(self):
  self.scan('10:00:00');self.scan('17:00:00') # Unauthorized exit leaves session open.
  self.assertEqual(reconcile(self.at('20:59:59')),(0,0))
  self.assertEqual(reconcile(self.at('21:00:00')),(1,0))
  fine=PersonnelRecord.objects.get(source=SOURCE);self.assertEqual(fine.amount_minor,15000000)
  self.assertEqual(SMSOutbox.objects.count(),1)
  self.assertIn('21:00',SMSOutbox.objects.get().broadcast.body)
  self.assertIn('ثبت نشدن خروج',SMSOutbox.objects.get().broadcast.body)
  self.assertEqual(reconcile(self.at('21:01:00')),(0,0))
  self.scan('21:30:00');self.assertEqual(reconcile(self.at('21:30:00')),(0,1))
  fine.refresh_from_db();self.assertEqual(fine.status,'rejected')
  self.assertEqual(SMSOutbox.objects.filter(broadcast__audience__purpose='missing_checkout_withdrawn').count(),1)
  self.assertIn('21:30:00',SMSOutbox.objects.get(broadcast__audience__purpose='missing_checkout_withdrawn').broadcast.body)
  self.assertEqual(reconcile(self.at('22:00:00')),(0,0))
  self.assertEqual(reconcile(self.at('10:00:00','2026-11-23')),(0,0))
 def test_closed_leave_and_absent_no_penalty(self):
  self.assertEqual(reconcile(self.at('21:00:00')),(0,0))
  self.scan('10:00:00');self.scan('16:00:00')
  PersonnelRecord.objects.create(user=self.user,kind='leave',status='approved',title='Leave',occurred_at=self.at('16:00:00'),ended_at=self.at('18:00:00'),minutes=120)
  self.assertEqual(reconcile(self.at('21:00:00')),(0,0))
 def test_exemptions_holiday_suspension(self):
  self.scan('10:00:00')
  for name in ['checkout_exempt_users','absence_exempt_users','tardiness_exempt_users']:
   relation=getattr(self.policy,name);relation.add(self.user)
   self.assertEqual(reconcile(self.at('21:00:00')),(0,0));relation.clear()
  AttendanceHoliday.objects.create(day=date(2026,11,22),title='Holiday')
  self.assertEqual(reconcile(self.at('21:00:00')),(0,0))
 def test_settings_and_disable_does_not_prevent_late_correction(self):
  self.scan('10:00:00');self.policy.checkout_deadline=datetime.strptime('20:30','%H:%M').time();self.policy.checkout_penalty_tomans=200000;self.policy.save()
  self.assertEqual(reconcile(self.at('20:30:00')),(1,0))
  self.assertEqual(PersonnelRecord.objects.get(source=SOURCE).amount_minor,20000000)
  self.policy.checkout_enabled=False;self.policy.save();self.scan('22:00:00')
  self.assertEqual(reconcile(self.at('22:00:00')),(0,1))
 def test_next_day_arrival_does_not_cancel_previous_day(self):
  self.scan('10:00:00');reconcile(self.at('21:00:00'))
  self.scan('10:00:00','2026-11-23');self.assertEqual(reconcile(self.at('10:00:00','2026-11-23')),(0,0))
  self.assertEqual(PersonnelRecord.objects.get(source=SOURCE).status,'active')
 def test_suspension_and_friday_and_future_start(self):
  self.scan('10:00:00')
  suspension=AttendanceSuspension.objects.create(user=self.user,start_date=date(2026,11,22))
  self.assertEqual(reconcile(self.at('21:00:00')),(0,0));suspension.delete()
  self.policy.checkout_effective_date=date(2026,11,23);self.policy.save()
  self.assertEqual(reconcile(self.at('21:00:00')),(0,0))
  self.scan('10:00:00','2026-11-27')
  self.assertEqual(reconcile(self.at('21:00:00','2026-11-27')),(0,0))
 def test_sent_fine_sms_not_resent_and_withdrawal_still_sent(self):
  self.scan('10:00:00');reconcile(self.at('21:00:00'))
  SMSOutbox.objects.update(status='sent',attempts=1)
  self.scan('22:00:00');reconcile(self.at('22:00:00'));reconcile(self.at('22:01:00'))
  self.assertEqual(SMSOutbox.objects.filter(status='sent').count(),1)
  self.assertEqual(SMSOutbox.objects.filter(status='pending',broadcast__audience__purpose='missing_checkout_withdrawn').count(),1)
 def test_policy_api_exemptions_and_invalid_deadline(self):
  from rest_framework.test import APIClient
  admin=get_user_model().objects.create_superuser(username='checkout-admin',password='x')
  client=APIClient();client.force_authenticate(admin)
  url='/api/admin/attendance/policy/'
  r=client.put(url,{'checkout_deadline':'17:59'},format='json');self.assertEqual(r.status_code,400)
  r=client.put(url,{'checkout_enabled':False,'checkout_deadline':'22:00','checkout_penalty_tomans':123456,'checkout_effective_date':'2026-11-23'},format='json')
  self.assertEqual(r.status_code,200,r.data);self.assertEqual(r.data['checkout_penalty_tomans'],123456)
  exemption='/api/admin/attendance/policy/exemptions/?kind=checkout'
  self.assertEqual(client.put(exemption,{'user_id':self.user.pk},format='json').status_code,200)
  self.assertEqual(client.get(exemption).data[0]['id'],self.user.pk)
  self.assertFalse(self.policy.tardiness_exempt_users.exists());self.assertFalse(self.policy.absence_exempt_users.exists())
  client.force_authenticate(self.user);self.assertEqual(client.get(exemption).status_code,403)
 def test_intake_valid_exit_immediately_withdraws_and_duplicate_does_not_resend(self):
  from unittest.mock import patch
  from django.test import override_settings
  from rest_framework.test import APIClient
  from .models import ClockIdentity
  self.scan('10:00:00');reconcile(self.at('21:00:00'))
  ClockIdentity.objects.create(source='zamanpardaz',serial_number='clock',enrollid=1,user=self.user)
  client=APIClient();client.credentials(HTTP_AUTHORIZATION='Bearer checkout-test-token')
  payload={'source':'zamanpardaz','records':[{'external_id':'late-exit','serial_number':'clock','enrollid':1,'time':self.at('21:30:00').isoformat(),'mode':8,'inout':0,'event':0}]}
  with override_settings(ATTENDANCE_IMPORT_TOKEN='checkout-test-token'),patch('django.utils.timezone.now',return_value=self.at('21:30:00')):
   r=client.post('/api/integrations/attendance/',payload,format='json');self.assertEqual(r.status_code,200,r.data)
   r=client.post('/api/integrations/attendance/',payload,format='json');self.assertEqual(r.data['duplicates'],1)
  self.assertEqual(PersonnelRecord.objects.get(source=SOURCE).status,'rejected')
  self.assertEqual(SMSOutbox.objects.filter(broadcast__audience__purpose='missing_checkout_withdrawn').count(),1)
 def test_delayed_leave_approval_replays_original_exit_and_withdraws_once(self):
  from unittest.mock import patch
  from .leave_requests import apply_approval_effects
  from .attendance_report import daily_row
  self.scan('10:00:00');exit_scan=self.scan('16:00:00')
  leave=PersonnelRecord.objects.create(user=self.user,kind='leave',status='pending',title='Leave',occurred_at=self.at('16:00:00'),ended_at=self.at('18:00:00'),minutes=120)
  now=self.at('10:00:00','2026-11-23')
  self.assertEqual(reconcile(now),(1,0))
  before=list(ClockEvent.objects.values('pk','attendance_at','time','received_at'))
  leave.status='approved';leave.save()
  with patch('django.utils.timezone.now',return_value=now):
   apply_approval_effects(leave);apply_approval_effects(leave)
  fine=PersonnelRecord.objects.get(source=SOURCE);self.assertEqual(fine.status,'rejected')
  scans=list(ClockEvent.objects.order_by('attendance_at'))
  row=daily_row([(e,e.attendance_at.astimezone(TZ)) for e in scans],self.user,self.policy)
  self.assertEqual(row['exit'],exit_scan.attendance_at.astimezone(TZ).isoformat())
  self.assertEqual(row['minutes'],360)
  self.assertEqual(before,list(ClockEvent.objects.values('pk','attendance_at','time','received_at')))
  self.assertEqual(SMSOutbox.objects.filter(broadcast__audience__purpose='missing_checkout_withdrawn').count(),1)
 def test_late_approval_does_not_authorize_scan_before_leave_or_issue_fines(self):
  from unittest.mock import patch
  from .leave_requests import apply_approval_effects
  from .attendance_report import daily_row
  self.scan('10:00:00');self.scan('15:59:59')
  leave=PersonnelRecord.objects.create(user=self.user,kind='leave',status='approved',title='Leave',occurred_at=self.at('16:00:00'),ended_at=self.at('18:00:00'),minutes=120)
  PersonnelRecord.objects.filter(pk=leave.pk).update(created_at=self.at('16:00:00'))
  with patch('django.utils.timezone.now',return_value=self.at('22:00:00')):apply_approval_effects(leave)
  self.assertFalse(PersonnelRecord.objects.filter(source=SOURCE).exists())
  row=daily_row([(e,e.attendance_at.astimezone(TZ)) for e in ClockEvent.objects.order_by('attendance_at')],self.user,self.policy)
  self.assertIsNone(row['exit'])
  self.assertEqual(row['events'][-1]['kind'],'exit_not_allowed')
