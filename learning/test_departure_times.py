from datetime import datetime
from django.test import TestCase
from django.contrib.auth import get_user_model
from .models import AttendancePolicy,ClockEvent
from .attendance_report import daily_row,PolicySerializer
from .attendance_penalties import TZ

class DepartureTimeTests(TestCase):
 def test_personal_boundary_and_default(self):
  user=get_user_model().objects.create_user(username='departure')
  policy=AttendancePolicy(departure_times={str(user.pk):'17:00'})
  def row(t):
   stamps=[datetime(2026,11,25,10,tzinfo=TZ),datetime.fromisoformat('2026-11-25T'+t).replace(tzinfo=TZ)]
   events=[ClockEvent(pk=i+1,enrollid=1,serial_number='test',attendance_at=s) for i,s in enumerate(stamps)]
   return daily_row(list(zip(events,stamps)),user,policy)
  self.assertIsNone(row('16:59:59')['exit'])
  self.assertIsNotNone(row('17:00:00')['exit'])
  policy.departure_times={};self.assertIsNone(row('17:00:00')['exit'])
 def test_validation(self):
  user=get_user_model().objects.create_user(username='validation')
  form=PolicySerializer(AttendancePolicy(),data={'departure_times':{str(user.pk):'16:00'}},partial=True)
  self.assertTrue(form.is_valid(),form.errors)
  self.assertEqual(form.validated_data['departure_times'],{str(user.pk):'16:00'})
 def test_personal_endpoint_permissions_and_other_user_preserved(self):
  from rest_framework.test import APIClient
  from .personnel_models import AdminAccess
  user=get_user_model().objects.create_user(username='target')
  other=get_user_model().objects.create_user(username='other')
  admin=get_user_model().objects.create_superuser(username='manager',password='x')
  policy=AttendancePolicy.objects.create(departure_times={str(other.pk):'16:00'})
  client=APIClient();url=f'/api/admin/attendance/people/{user.pk}/settings/'
  client.force_authenticate(user);self.assertEqual(client.get(url).status_code,403)
  client.force_authenticate(admin)
  response=client.put(url,{'departure_time':'17:00','tardiness_exempt':False,'absence_exempt':True,'checkout_exempt':False},format='json')
  self.assertEqual(response.status_code,200,response.data)
  policy.refresh_from_db();self.assertEqual(policy.departure_times,{str(other.pk):'16:00',str(user.pk):'17:00'})
  self.assertTrue(policy.absence_exempt_users.filter(pk=user.pk).exists())
  reader=get_user_model().objects.create_user(username='reader',is_staff=True)
  AdminAccess.objects.create(user=reader,grants={'attendance':'read'})
  client.force_authenticate(reader);self.assertEqual(client.get(url).status_code,200)
  self.assertEqual(client.put(url,{},format='json').status_code,403)
