from django.test import TestCase
from django.contrib.auth import get_user_model
from django.utils import timezone
from .models import AttendancePolicy
from .personnel_models import Team,TeamMembership,PersonnelRecord
from .leave_policy import Options,capacity,options
from .leave_requests import SOS_NOTE
from datetime import timedelta
class LeaveOptionsTests(TestCase):
 def test_validated_defaults_and_invalid_values(self):
  p=AttendancePolicy();self.assertEqual(options(p)['sos_first_fee_rials'],10000000)
  self.assertFalse(Options(data={'monthly_minutes':-1}).is_valid())
  self.assertFalse(Options(data={'team_limits':{'999999':3}}).is_valid())
 def test_team_limit_counts_manual_and_exempts_sos(self):
  t=Team.objects.get_or_create(name='فروش')[0];users=[get_user_model().objects.create_user(username=f'cap{i}') for i in range(5)]
  now=timezone.now()
  for u in users[:4]:TeamMembership.objects.create(user=u,team=t,started_at=now)
  p=AttendancePolicy(leave_options={'team_limits':{str(t.pk):3}})
  for u in users[:3]:PersonnelRecord.objects.create(user=u,kind='leave',title='manual',status='approved',occurred_at=now,ended_at=now+timedelta(hours=1))
  self.assertFalse(capacity(p,users[3].pk,now.date()))
  self.assertTrue(capacity(p,users[4].pk,now.date()))
  PersonnelRecord.objects.filter(user=users[0]).update(reference=SOS_NOTE)
  self.assertTrue(capacity(p,users[3].pk,now.date()))
 def test_sos_after_allowance_requires_consent_and_records_rials(self):
  from rest_framework.test import APIClient
  from unittest.mock import patch
  from datetime import datetime
  from .attendance_penalties import TZ
  user=get_user_model().objects.create_user(username='fee-user')
  AttendancePolicy.objects.create(leave_sos_monthly_limit=2,leave_options={'monthly_minutes':0})
  client=APIClient();client.force_authenticate(user)
  payload={'day':'2026-12-01','start_time':'12:00','end_time':'12:20','sos':True}
  with patch('django.utils.timezone.now',return_value=datetime(2026,12,1,9,tzinfo=TZ)):
   self.assertEqual(client.post('/api/leave/requests/',payload,format='json').status_code,400)
   self.assertFalse(PersonnelRecord.objects.filter(user=user).exists())
   payload['accept_sos_fee']=True
   response=client.post('/api/leave/requests/',payload,format='json')
   self.assertEqual(response.status_code,201,response.data)
   self.assertEqual(PersonnelRecord.objects.get(user=user,kind='penalty').amount_minor,100000000)
   payload.update(start_time='13:00',end_time='13:20',accept_sos_fee=False)
   self.assertEqual(client.post('/api/leave/requests/',payload,format='json').status_code,400)
   payload['accept_sos_fee']=True
   response=client.post('/api/leave/requests/',payload,format='json')
   self.assertEqual(response.status_code,201,response.data)
   self.assertEqual(PersonnelRecord.objects.filter(user=user,kind='penalty').count(),2)
