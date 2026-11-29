from datetime import datetime,timedelta,date
from unittest.mock import patch
from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .attendance_penalties import TZ,delay_seconds
from .attendance_report import daily_row
from .leave_requests import used_leave_minutes,allowance,SOURCE,serialize
from .models import AttendancePolicy,ClockEvent
from .personnel_models import PersonnelRecord,SMSOutbox,AdminAccess

class UnusedLeaveTests(TestCase):
 def setUp(self):
  self.user=get_user_model().objects.create_user(username='+989121234511')
  self.admin=get_user_model().objects.create_superuser(username='unused-admin',password='x')
  self.policy=AttendancePolicy.objects.create()
  self.now=self.at('19:00:00');self.clock=patch('django.utils.timezone.now',return_value=self.now);self.clock.start();self.addCleanup(self.clock.stop)
 def at(self,v):return datetime.fromisoformat('2026-11-22T'+v).replace(tzinfo=TZ)
 def leave(self,status='approved',start='14:00:00',end='16:00:00'):
  return PersonnelRecord.objects.create(user=self.user,kind='leave',source=SOURCE,status=status,title='Leave',minutes=120,occurred_at=self.at(start),ended_at=self.at(end))
 def scans(self,*times):
  result=[]
  for t in times:
   e=ClockEvent.objects.create(user=self.user,source='zamanpardaz',serial_number='unused',external_id=t,enrollid=1,time=self.at(t),attendance_at=self.at(t),mode=8,inout=0,event=0);result.append((e,self.at(t)))
  return result
 def test_full_unused_confirmed_presence_refunds_once_and_monthly_balance(self):
  row=self.leave();self.scans('10:00:00','18:00:00')
  self.assertEqual(used_leave_minutes([row]),0)
  for _ in range(2):
   balance=allowance(self.user,date(2026,11,22));self.assertEqual(balance['remaining_minutes'],1200);self.assertEqual(balance['credited_minutes'],120)
  row.refresh_from_db();self.assertEqual(row.minutes,120);self.assertEqual(row.status,'approved')
  self.assertEqual(serialize(row)['credited_minutes'],120)
 def test_no_punches_open_session_and_future_scans_do_not_prove_unused(self):
  row=self.leave();self.assertEqual(used_leave_minutes([row]),120)
  self.scans('10:00:00');self.assertEqual(used_leave_minutes([row]),120)
  with patch('django.utils.timezone.now',return_value=self.at('15:00:00')):
   self.scans('18:00:00');self.assertEqual(used_leave_minutes([row]),120)
 def test_partial_presence_and_early_return_not_double_credited(self):
  row=self.leave();self.scans('10:00:00','15:00:00','15:30:00','18:00:00')
  self.assertEqual(used_leave_minutes([row]),30)
 def cancel(self,row,user=None):
  client=APIClient();client.force_authenticate(user or self.admin)
  return client.put('/api/admin/attendance/leave/',{'id':str(row.pk),'status':'cancelled','note':'Unused leave'},format='json')
 def test_manual_cancellation_idempotent_restores_and_notifies(self):
  row=self.leave();self.assertEqual(allowance(self.user,date(2026,11,22))['remaining_minutes'],1080)
  self.assertEqual(self.cancel(row,self.user).status_code,403)
  r=self.cancel(row);self.assertEqual(r.status_code,200,r.data);self.assertEqual(r.data['status'],'cancelled')
  self.assertEqual(self.cancel(row).status_code,200)
  self.assertEqual(allowance(self.user,date(2026,11,22))['remaining_minutes'],1200)
  self.assertEqual(SMSOutbox.objects.filter(user=self.user,broadcast__audience__status='closed').count(),1)
  self.assertIn('لغو شد',SMSOutbox.objects.get(user=self.user,broadcast__audience__status='closed').broadcast.body)
  client=APIClient();client.force_authenticate(self.admin)
  self.assertEqual(client.get('/api/admin/attendance/leave/?status=cancelled').data['results'][0]['status'],'cancelled')
 def test_cancel_preserves_historical_authorized_exit_and_arrival_coverage(self):
  row=self.leave();scans=self.scans('10:00:00','14:00:00','16:00:00','18:00:00')
  self.assertEqual(self.cancel(row).status_code,200)
  report=daily_row(scans,self.user,self.policy)
  self.assertEqual([e['kind'] for e in report['events']],['entry','exit','entry','exit'])
  row2=self.leave(start='10:00:00',end='12:00:00')
  self.cancel(row2)
  self.assertEqual(delay_seconds(self.at('12:00:00'),self.policy,self.user.pk),0)
 def test_cancel_pending_never_authorizes_early_exit_and_readonly_cannot_cancel(self):
  row=self.leave('pending');self.cancel(row)
  report=daily_row(self.scans('10:00:00','14:00:00'),self.user,self.policy)
  self.assertEqual(report['events'][-1]['kind'],'exit_not_allowed')
  reader=get_user_model().objects.create_user(username='unused-reader',is_staff=True);AdminAccess.objects.create(user=reader,grants={'attendance':'read'})
  self.assertEqual(self.cancel(row,reader).status_code,403)
 def test_cancellation_time_is_not_extended_by_later_record_edits(self):
  row=self.leave()
  with patch('django.utils.timezone.now',return_value=self.at('13:00:00')):
   self.assertEqual(self.cancel(row).status_code,200)
  PersonnelRecord.objects.filter(pk=row.pk).update(updated_at=self.at('19:00:00'))
  report=daily_row(self.scans('10:00:00','14:00:00'),self.user,self.policy)
  self.assertEqual(report['events'][-1]['kind'],'exit_not_allowed')
