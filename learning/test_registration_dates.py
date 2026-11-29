from datetime import timedelta
from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .iranian_dates import parse_jalali

class RegistrationDateTests(TestCase):
 def test_inclusive_tehran_boundaries_and_validation(self):
  User=get_user_model();admin=User.objects.create_superuser(username='admin',password='test');client=APIClient();client.force_authenticate(admin)
  start=parse_jalali('1403/01/01').replace(hour=0)
  for i,delta in enumerate([-1,0,86399,86400]):
   User.objects.create_user(username=f'member{i}',date_joined=start+timedelta(seconds=delta))
  response=client.get('/api/admin/users/',{'registered_from':'۱۴۰۳/۰۱/۰۱','registered_to':'1403/01/01'})
  self.assertEqual(response.status_code,200);self.assertEqual(response.data['count'],2)
  self.assertEqual(client.get('/api/admin/users/',{'registered_from':'1403/01/02','registered_to':'1403/01/01'}).status_code,400)
  self.assertEqual(client.get('/api/admin/users/',{'registered_from':'1402/12/30'}).status_code,400)
  self.assertEqual(client.get('/api/admin/users/',{'registered_from':'2026-01-01'}).status_code,400)
