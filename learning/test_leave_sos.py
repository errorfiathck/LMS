from datetime import datetime
from unittest.mock import patch
from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .models import AttendancePolicy
from .personnel_models import PersonnelRecord
from .leave_requests import SOS_NOTE,AUTO_NOTE,sos_balance
from .attendance_penalties import TZ
class SOSTests(TestCase):
 def test_capacity_bypass_credit_limit_and_month_reset(self):
  user=get_user_model().objects.create_user(username='sos-user')
  policy=AttendancePolicy.objects.create(leave_auto_approve=True,leave_auto_daily_limit=1)
  other=get_user_model().objects.create_user(username='other')
  PersonnelRecord.objects.create(user=other,kind='leave',source='employee_leave',status='approved',reference=AUTO_NOTE,title='leave',occurred_at=datetime(2026,11,29,10,tzinfo=TZ),ended_at=datetime(2026,11,29,11,tzinfo=TZ),minutes=60)
  client=APIClient();client.force_authenticate(user)
  with patch('django.utils.timezone.now',return_value=datetime(2026,11,29,9,tzinfo=TZ)):
   payload={'day':'2026-11-29','start_time':'12:00','end_time':'13:00','sos':True}
   result=client.post('/api/leave/requests/',payload,format='json')
   self.assertEqual(result.status_code,201,result.data)
   row=PersonnelRecord.objects.get(pk=result.data['id']);self.assertEqual((row.status,row.reference),('approved',SOS_NOTE))
   payload.update(start_time='14:00',end_time='15:00')
   self.assertEqual(client.post('/api/leave/requests/',payload,format='json').status_code,400)
   self.assertEqual(sos_balance(user,datetime(2026,12,23).date(),policy)['remaining'],1)
   row.status='closed';row.save()
   self.assertEqual(sos_balance(user,datetime(2026,11,29).date(),policy)['remaining'],0)
 def test_active_script_sos_allowed_but_normal_and_banned_sos_blocked(self):
  from .models import Script,ScriptAssignment
  user=get_user_model().objects.create_user(username='active-sos')
  policy=AttendancePolicy.objects.create(active_script_hourly_leave=False)
  script=Script.objects.create(title='active')
  ScriptAssignment.objects.create(user=user,script=script)
  client=APIClient();client.force_authenticate(user)
  with patch('django.utils.timezone.now',return_value=datetime(2026,11,29,9,tzinfo=TZ)):
   panel=client.get('/api/leave/requests/').data
   self.assertFalse(panel['eligibility']['allowed']);self.assertTrue(panel['sos_eligibility']['allowed'])
   payload={'day':'2026-11-29','start_time':'10:00','end_time':'18:00'}
   self.assertEqual(client.post('/api/leave/requests/',payload,format='json').status_code,403)
   policy.leave_blocked_users.add(user)
   self.assertEqual(client.post('/api/leave/requests/',{**payload,'sos':True},format='json').status_code,403)
   policy.leave_blocked_users.clear()
   response=client.post('/api/leave/requests/',{**payload,'sos':True},format='json')
   self.assertEqual(response.status_code,201,response.data)
   self.assertEqual(response.data['status'],'approved')
