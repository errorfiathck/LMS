from datetime import date,datetime
from unittest.mock import patch
from django.test import TestCase
from django.contrib.auth import get_user_model
from .models import AttendancePolicy,ClockEvent
from .personnel_models import PersonnelRecord,SMSOutbox
from .attendance_penalties import TZ,day_events,issue_fines
from .attendance_report import daily_row
from .leave_requests import apply_approval_effects
from .missing_checkout import reconcile

class EarlyLeaveTests(TestCase):
 def at(self,t):return datetime.fromisoformat('2026-11-23T'+t).replace(tzinfo=TZ)
 def setUp(self):
  self.user=get_user_model().objects.create_user(username='+989121234567')
  self.policy=AttendancePolicy.objects.create(checkout_effective_date=date(2026,11,23))
  for t in ['09:04:11','10:39:21']:
   ClockEvent.objects.create(user=self.user,source='zamanpardaz',serial_number='clock',external_id=t,enrollid=1,time=self.at(t),attendance_at=self.at(t),mode=8,inout=0,event=0)
  self.leave=PersonnelRecord.objects.create(user=self.user,kind='leave',status='pending',title='leave',occurred_at=self.at('10:50:00'),ended_at=self.at('11:56:00'),minutes=66)
  PersonnelRecord.objects.filter(pk=self.leave.pk).update(created_at=self.at('10:37:00'))
  self.leave.refresh_from_db()
 def events(self):return list(day_events(date(2026,11,23)))
 def row(self):return daily_row([(e,e.effective_at.astimezone(TZ)) for e in self.events()],self.user,self.policy)
 def test_delayed_approval_preserves_scan_and_fines_only_early_minutes_once(self):
  self.assertIsNone(self.row()['exit'])
  self.assertEqual(reconcile(self.at('21:00:00')),(1,0))
  self.leave.status='approved';self.leave.save()
  with patch('django.utils.timezone.now',return_value=self.at('22:00:00')):
   apply_approval_effects(self.leave);apply_approval_effects(self.leave)
  row=self.row();self.assertEqual(row['exit'],self.at('10:39:21').isoformat())
  fine=PersonnelRecord.objects.get(source='attendance_early_leave_departure')
  self.assertEqual((fine.minutes,fine.amount_minor,fine.reference),(10,4600000,'early_seconds:639'))
  self.assertEqual(PersonnelRecord.objects.get(source='attendance_missing_checkout').status,'rejected')
  self.assertEqual(SMSOutbox.objects.filter(broadcast__audience__fine_id=str(fine.pk)).count(),1)
 def test_exact_start_no_early_fine_and_not_submitted_never_authorizes(self):
  PersonnelRecord.objects.filter(pk=self.leave.pk).update(status='approved',occurred_at=self.at('10:39:21'))
  self.assertIsNotNone(self.row()['exit']);self.assertEqual(self.row()['events'][-1]['early_departure_seconds'],0)
  PersonnelRecord.objects.filter(pk=self.leave.pk).update(occurred_at=self.at('10:50:00'),created_at=self.at('10:40:00'))
  self.assertIsNone(self.row()['exit'])
 def test_exempt_no_fine_and_live_path_deduped(self):
  self.leave.status='approved';self.leave.save()
  self.policy.tardiness_exempt_users.add(self.user)
  with patch('django.utils.timezone.now',return_value=self.at('12:00:00')):apply_approval_effects(self.leave)
  self.assertFalse(PersonnelRecord.objects.filter(kind='penalty').exists())
  self.policy.tardiness_exempt_users.clear()
  for _ in range(2):issue_fines(date(2026,11,23),self.events())
  self.assertEqual(PersonnelRecord.objects.filter(source='attendance_early_leave_departure').count(),1)
 def test_cancelling_later_preserves_the_earlier_authorized_departure(self):
  from .leave_state import CANCELLED_APPROVED
  PersonnelRecord.objects.filter(pk=self.leave.pk).update(status='closed',reference=CANCELLED_APPROVED+self.at('10:45:00').isoformat()+'|cancel')
  self.assertEqual(self.row()['exit'],self.at('10:39:21').isoformat())
 def test_reentry_is_not_relabelled_as_exit(self):
  self.leave.status='approved';self.leave.save()
  ClockEvent.objects.create(user=self.user,source='zamanpardaz',serial_number='clock',external_id='return',enrollid=1,time=self.at('11:56:00'),attendance_at=self.at('11:56:00'),mode=8,inout=0,event=0)
  self.assertEqual([e['kind'] for e in self.row()['events']],['entry','exit','entry'])
