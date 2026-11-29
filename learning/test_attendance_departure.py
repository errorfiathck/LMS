from datetime import datetime,timedelta,date
from django.test import TestCase
from django.contrib.auth import get_user_model
from .attendance_report import daily_row
from .attendance_penalties import TZ,day_events,issue_return_fines
from .models import ClockEvent,AttendancePolicy
from .personnel_models import PersonnelRecord

class DepartureTests(TestCase):
 def setUp(self):
  self.user=get_user_model().objects.create_user(username='departure-test')
  self.policy=AttendancePolicy()
  self.day=date(2026,11,22)
 def at(self,value):return datetime.fromisoformat(str(self.day)+'T'+value).replace(tzinfo=TZ)
 def scans(self,*values):
  return [(ClockEvent(pk=i+1,serial_number='departure'),self.at(v)) for i,v in enumerate(values)]
 def leave(self,start,end,status='approved',archived=False):
  return PersonnelRecord.objects.create(user=self.user,kind='leave',title='Departure leave',status=status,occurred_at=self.at(start),ended_at=self.at(end),minutes=120,archived_at=self.at('09:00:00') if archived else None)
 def test_no_leave_and_exact_closing_boundary(self):
  row=daily_row(self.scans('10:00:00','16:00:00','17:59:59','18:00:00'),self.user,self.policy)
  self.assertEqual([e['kind'] for e in row['events']],['entry','exit_not_allowed','exit_not_allowed','exit'])
  self.assertEqual(row['minutes'],480);self.assertEqual(row['exit'],self.at('18:00:00').isoformat())
  row=daily_row(self.scans('10:00:00','16:00:00'),self.user,self.policy)
  self.assertEqual(row['status'],'open');self.assertIsNone(row['exit']);self.assertEqual(row['minutes'],0)
 def test_leave_start_exact_second_and_exclusive_end(self):
  self.leave('16:00:00','18:00:00')
  row=daily_row(self.scans('10:00:00','15:59:59','16:00:00'),self.user,self.policy)
  self.assertEqual([e['kind'] for e in row['events']],['entry','exit_not_allowed','exit'])
  self.assertEqual(row['minutes'],360);self.assertEqual(row['status'],'closed')
  PersonnelRecord.objects.all().delete();self.leave('15:00:00','16:00:00')
  row=daily_row(self.scans('10:00:00','16:00:00'),self.user,self.policy)
  self.assertEqual(row['events'][-1]['kind'],'exit_not_allowed')
 def test_pending_rejected_archived_other_user_and_unmapped_do_not_authorize_exit(self):
  for status in ['pending','rejected']:
   self.leave('16:00:00','18:00:00',status)
  self.leave('16:00:00','18:00:00',archived=True)
  other=get_user_model().objects.create_user(username='other-departure')
  PersonnelRecord.objects.create(user=other,kind='leave',title='Other',status='approved',occurred_at=self.at('16:00:00'),ended_at=self.at('18:00:00'))
  for user in [self.user,None]:
   row=daily_row(self.scans('10:00:00','16:00:00'),user,self.policy)
   self.assertEqual(row['events'][-1]['kind'],'exit_not_allowed')
 def test_ten_minute_minimum_reentry_and_previous_history_preserved(self):
  self.leave('16:00:00','18:00:00')
  row=daily_row(self.scans('15:55:00','16:00:00','16:05:00','16:05:01'),self.user,self.policy)
  self.assertEqual([e['kind'] for e in row['events']],['entry','too_early','exit','entry'])
  self.day=date(2026,11,21)
  row=daily_row(self.scans('10:00:00','16:00:00'),self.user,self.policy)
  self.assertEqual(row['events'][-1]['kind'],'exit')
 def test_early_return_credit_and_late_return_fine_still_work(self):
  leave=self.leave('14:00:00','16:00:00')
  def save(value):
   stamp=self.at(value)
   return ClockEvent.objects.create(user=self.user,source='zamanpardaz',serial_number='departure',external_id=value,enrollid=1,time=stamp,attendance_at=stamp,mode=8,inout=0,event=0)
  for value in ['10:00:00','13:59:59','14:00:00','15:30:00']:save(value)
  from .leave_requests import used_leave_minutes
  self.assertEqual(used_leave_minutes([leave]),90)
  ClockEvent.objects.filter(external_id='15:30:00').delete();returned=save('16:01:00')
  events=list(day_events(self.day))
  self.assertEqual(issue_return_fines(self.day,self.user,events,{returned.pk},self.policy,apply=False),(1,0))
