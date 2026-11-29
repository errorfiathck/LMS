import csv,io
from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .models import ClockIdentity
class DeviceCodeFilterTests(TestCase):
 def setUp(self):
  U=get_user_model();self.admin=U.objects.create_superuser(username='admin',password='x');self.client=APIClient();self.client.force_login(self.admin)
  self.linked=U.objects.create_user(username='09330000001',first_name='Linked')
  self.missing=U.objects.create_user(username='09330000002',first_name='Missing')
  ClockIdentity.objects.create(user=self.linked,source='zamanpardaz',serial_number='one',enrollid=0)
  ClockIdentity.objects.create(user=self.linked,source='zamanpardaz',serial_number='two',enrollid=2)
 def get(self,extra=''):return self.client.get('/api/admin/users/?role=learner&device_code_status='+extra)
 def test_all_entered_missing_and_zero_code_without_duplicate_users(self):
  self.assertEqual(self.get().data['count'],2)
  result=self.get('entered');self.assertEqual(result.data['count'],1);self.assertEqual(result.data['results'][0]['id'],self.linked.pk)
  self.assertEqual(self.get('missing').data['results'][0]['id'],self.missing.pk)
 def test_combines_search_and_invalid_value(self):
  self.assertEqual(self.get('entered&search=Missing').data['count'],0)
  self.assertEqual(self.get('invalid').status_code,400)
 def test_both_exports_match_filter(self):
  for mode in ['csv','member_codes']:
   response=self.get('missing&export='+mode);self.assertEqual(response.status_code,200)
   rows=list(csv.reader(io.StringIO(response.content.decode('utf-8-sig'))));self.assertEqual(len(rows),2)
   self.assertIn('Missing',rows[1])
 def test_bulk_selection_accepts_and_respects_filter(self):
  from .member_bulk import selected,PreviewInput
  v={'kind':'sms','scope':'all','filters':{'role':'learner','device_code_status':'missing'},'request_key':'f584cd54-2ee1-4fef-94e6-eb0cfe04a804','body':'test'}
  serializer=PreviewInput(data=v);self.assertTrue(serializer.is_valid(),serializer.errors)
  self.assertEqual([u.pk for u in selected(self.admin,serializer.validated_data)],[self.missing.pk])
