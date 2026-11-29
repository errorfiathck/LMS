from datetime import datetime,date
from django.test import TestCase
from django.contrib.auth import get_user_model
from .models import AttendancePolicy,ClockEvent
from .personnel_models import PersonnelRecord
from .attendance_penalties import TZ,day_events,issue_return_fines
from .attendance_report import daily_row
class LunchTests(TestCase):
 def at(self,t):return datetime.fromisoformat('2026-11-28T'+t).replace(tzinfo=TZ)
 def setUp(self):
  self.user=get_user_model().objects.create_user(username='lunch')
  self.policy=AttendancePolicy.objects.create()
 def scan(self,t):
  return ClockEvent.objects.create(user=self.user,source='zamanpardaz',serial_number='test',external_id=t,enrollid=1,time=self.at(t),attendance_at=self.at(t),mode=8,inout=0,event=0)
 def row(self):
  return daily_row([(e,e.effective_at.astimezone(TZ)) for e in day_events(date(2026,11,28))],self.user,self.policy)
 def test_lunch_exit_exact_boundaries_and_no_early_fine(self):
  self.scan('10:00:00');self.scan('14:00:00')
  self.assertEqual(self.row()['events'][-1]['kind'],'exit')
  self.assertEqual(self.row()['events'][-1]['early_departure_seconds'],0)
  ClockEvent.objects.filter(external_id='14:00:00').delete();self.scan('14:45:00')
  self.assertEqual(self.row()['events'][-1]['kind'],'exit')
  ClockEvent.objects.filter(external_id='14:45:00').delete();self.scan('14:45:01')
  self.assertEqual(self.row()['events'][-1]['kind'],'exit_not_allowed')
 def test_leave_return_at_lunch_end_and_one_minute_after(self):
  PersonnelRecord.objects.create(user=self.user,kind='leave',status='approved',title='leave',occurred_at=self.at('12:00:00'),ended_at=self.at('14:00:00'),minutes=120)
  self.scan('10:00:00');self.scan('12:00:00');self.scan('14:45:00')
  events=list(day_events(date(2026,11,28)))
  self.assertEqual(issue_return_fines(date(2026,11,28),self.user,events,{e.pk for e in events},self.policy,apply=True),(0,0))
  ClockEvent.objects.filter(external_id='14:45:00').delete();self.scan('14:46:00')
  events=list(day_events(date(2026,11,28)))
  self.assertEqual(issue_return_fines(date(2026,11,28),self.user,events,{e.pk for e in events},self.policy,apply=True),(1,1))
  self.assertEqual(PersonnelRecord.objects.get(source='attendance_leave_return').amount_minor,460000)
