from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .models import AttendancePolicy,Script,ScriptAssignment
from .personnel_models import PersonnelRecord
import uuid
class AdminLeaveTests(TestCase):
 def test_retroactive_bypass_balance_idempotence_and_permissions(self):
  user=get_user_model().objects.create_user(username='worker');admin=get_user_model().objects.create_superuser(username='admin',password='x')
  policy=AttendancePolicy.objects.create(active_script_hourly_leave=False);policy.leave_blocked_users.add(user)
  ScriptAssignment.objects.create(user=user,script=Script.objects.create(title='active'))
  client=APIClient();url='/api/admin/attendance/leave/record/'
  payload={'user_id':user.pk,'day':'2026-11-25','start':'10:00','end':'18:00','request_id':str(uuid.uuid4())}
  client.force_authenticate(user);self.assertEqual(client.post(url,payload,format='json').status_code,403)
  client.force_authenticate(admin)
  response=client.post(url,payload,format='json');self.assertEqual(response.status_code,201,response.data)
  self.assertEqual(response.data['status'],'approved')
  self.assertEqual(client.post(url,payload,format='json').status_code,200)
  self.assertEqual(PersonnelRecord.objects.filter(source='admin_absence_leave').count(),1)
  payload.update(day='2026-11-26',request_id=str(uuid.uuid4()));self.assertEqual(client.post(url,payload,format='json').status_code,201)
  payload.update(day='2026-11-27',request_id=str(uuid.uuid4()));self.assertEqual(client.post(url,payload,format='json').status_code,400)
