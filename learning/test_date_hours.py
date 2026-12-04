from datetime import date,time,datetime
from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .models import AttendancePolicy
from .attendance_schedule import hours
from .attendance_penalties import delay_seconds,TZ
class DateHoursTests(TestCase):
 def test_save_override_reset_permissions_and_boundaries(self):
  user=get_user_model().objects.create_user(username='worker')
  admin=get_user_model().objects.create_superuser(username='admin',password='x')
  policy=AttendancePolicy.objects.create(departure_times={str(user.pk):'16:00'})
  c=APIClient();url='/api/admin/attendance/date-hours/'
  c.force_authenticate(user);self.assertEqual(c.get(url).status_code,403)
  c.force_authenticate(admin)
  payload={'day':'2026-12-03','start':'11:00','end':'17:00','note':'special'}
  self.assertEqual(c.post(url,payload,format='json').status_code,200)
  self.assertEqual(hours(policy,date(2026,12,3),user),(time(11),time(17)))
  self.assertEqual(hours(policy,date(2026,12,4),user),(policy.start_time,time(16)))
  self.assertEqual(delay_seconds(datetime(2026,12,3,11,tzinfo=TZ),policy),0)
  self.assertEqual(delay_seconds(datetime(2026,12,3,11,1,tzinfo=TZ),policy),60)
  self.assertEqual(c.post(url,{**payload,'end':'10:00'},format='json').status_code,400)
  self.assertEqual(c.post(url,{**payload,'start':None,'end':None},format='json').status_code,200)
  self.assertEqual(hours(policy,date(2026,12,3),user),(policy.start_time,time(16)))
