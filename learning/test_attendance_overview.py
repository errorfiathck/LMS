from datetime import datetime
from zoneinfo import ZoneInfo
from unittest.mock import patch
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.test import APIClient
from .models import ClockIdentity

class OverviewTests(TestCase):
 def setUp(self):
  cache.clear();self.addCleanup(cache.clear)
  self.admin=get_user_model().objects.create_superuser(username='overview-admin')
  self.employee=get_user_model().objects.create_user(username='overview-employee',date_joined=datetime(2026,1,1,tzinfo=ZoneInfo('Asia/Tehran')))
  ClockIdentity.objects.create(user=self.employee,source='test',serial_number='device',enrollid=7)
  self.client=APIClient();self.client.force_authenticate(self.admin)
 def test_before_shift_is_not_absent_and_after_shift_is(self):
  url='/api/admin/attendance/overview/?start=2026-11-30&end=2026-11-30'
  with patch('learning.attendance_overview.timezone.now',return_value=datetime(2026,11,30,8,tzinfo=ZoneInfo('Asia/Tehran'))):
   result=self.client.get(url);self.assertEqual(result.status_code,200,result.data)
   self.assertEqual(next(p for p in result.data['people'] if p['id']==self.employee.pk)['status'],'not_due')
   self.assertFalse(any(a['kind']=='absent' for a in result.data['alerts']))
  cache.clear()
  with patch('learning.attendance_overview.timezone.now',return_value=datetime(2026,11,30,15,tzinfo=ZoneInfo('Asia/Tehran'))):
   result=self.client.get(url);self.assertEqual(result.status_code,200,result.data)
   self.assertTrue(any(a['kind']=='absent' and a['user_id']==self.employee.pk for a in result.data['alerts']))
   self.assertTrue(all(a.get('explanation') for a in result.data['alerts']))
 def test_validation_and_permissions(self):
  self.assertEqual(self.client.get('/api/admin/attendance/overview/?start=2024-01-01&end=2026-11-30').status_code,400)
  self.client.force_authenticate(self.employee)
  self.assertEqual(self.client.get('/api/admin/attendance/overview/?start=2026-11-30&end=2026-11-30').status_code,403)
 def test_review_notes_require_write_and_are_scoped_to_issue(self):
  from .models import AuditLog
  url='/api/admin/attendance/overview/review/'
  data={'user_id':self.employee.pk,'day':'2026-11-30','kind':'absent','description':'بررسی وضعیت کارمند'}
  response=self.client.post(url,data,format='json');self.assertEqual(response.status_code,200,response.data)
  self.assertEqual(response.data['notes'][0]['description'],data['description'])
  self.assertTrue(AuditLog.objects.filter(action='attendance_issue_reviewed').exists())
  self.assertEqual(self.client.get(url,{**data,'kind':'late'}).data['notes'],[])
  self.assertEqual(self.client.post(url,{**data,'description':' '},format='json').status_code,400)
 def test_leave_range_totals_and_recent_unlinked_registration(self):
  from datetime import timedelta
  from .personnel_models import PersonnelRecord
  now=datetime(2026,11,30,17,tzinfo=ZoneInfo('Asia/Tehran'))
  newcomer=get_user_model().objects.create_user(username='overview-new',date_joined=now-timedelta(days=2))
  PersonnelRecord.objects.create(user=newcomer,kind='leave',status='approved',title='Short leave',occurred_at=now.replace(hour=10),ended_at=now.replace(hour=10)+timedelta(minutes=20),minutes=20)
  with patch('learning.attendance_overview.timezone.now',return_value=now):
   response=self.client.get('/api/admin/attendance/overview/',{'start':'2026-11-28','end':'2026-11-30'})
  self.assertEqual(response.status_code,200,response.data)
  person=next(p for p in response.data['people'] if p['id']==newcomer.pk)
  self.assertEqual(person['leave_taken_minutes'],20)
  self.assertEqual(len(person['status_days']),3)
  self.assertEqual(person['status_days'][-1]['day'],'2026-11-30')
  self.assertEqual(person['status_days'][-1]['leave'][0]['status'],'approved')
  recent=next(p for p in response.data['recent_registrations'] if p['id']==newcomer.pk)
  self.assertFalse(recent['device_linked'])
  self.assertEqual(recent['leave_taken_minutes'],20)
 def test_alerts_include_full_range_and_respect_team_and_search(self):
  from .personnel_models import Team,TeamMembership
  team=Team.objects.create(name='Overview filtered team')
  TeamMembership.objects.create(team=team,user=self.employee,started_at=datetime(2026,1,1,tzinfo=ZoneInfo('Asia/Tehran')))
  with patch('learning.attendance_overview.timezone.now',return_value=datetime(2026,12,2,17,tzinfo=ZoneInfo('Asia/Tehran'))):
   response=self.client.get('/api/admin/attendance/overview/',{'start':'2026-11-30','end':'2026-12-02','team':team.pk,'search':'overview-employee'})
   self.assertEqual(response.status_code,200,response.data)
   alerts=response.data['alerts']
   self.assertTrue(any(a['day']=='2026-11-30' for a in alerts))
   self.assertTrue(any(a['day']=='2026-12-02' for a in alerts))
   self.assertTrue(all(a['user_id']==self.employee.pk for a in alerts))
   empty=self.client.get('/api/admin/attendance/overview/',{'start':'2026-11-30','end':'2026-12-02','team':team.pk,'search':'no-such-person'})
   self.assertEqual(empty.data['alerts'],[])
