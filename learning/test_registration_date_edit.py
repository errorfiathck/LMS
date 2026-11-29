from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .personnel_models import AdminAccess
from .models import AuditLog
from .iranian_dates import jalali_string
class RegistrationDateEditTests(TestCase):
 def test_permissions_validation_audit_and_stale_write(self):
  U=get_user_model();admin=U.objects.create_user(username='editor',is_staff=True);member=U.objects.create_user(username='member');policy=AdminAccess.objects.create(user=admin,grants={'accounts':'read'});c=APIClient();c.force_authenticate(admin);url=f'/api/admin/users/{member.pk}/registration-date/'
  data=c.get(url).data;self.assertFalse(data['can_edit']);payload={'date_jalali':'۱۴۰۳/۰۱/۰۱','expected_timestamp':data['timestamp']}
  self.assertEqual(c.patch(url,payload,format='json').status_code,403)
  policy.grants={'accounts':'write'};policy.save();r=c.patch(url,payload,format='json');self.assertEqual(r.status_code,200,r.data);member.refresh_from_db();self.assertEqual(jalali_string(member.date_joined),'1403/01/01');self.assertEqual(AuditLog.objects.filter(action='registration_date_updated').count(),1)
  self.assertEqual(c.patch(url,payload,format='json').status_code,409)
  payload['expected_timestamp']=r.data['timestamp'];payload['date_jalali']='1402/12/30';self.assertEqual(c.patch(url,payload,format='json').status_code,400)
  payload['date_jalali']='1500/01/01';self.assertEqual(c.patch(url,payload,format='json').status_code,400)
  c.force_authenticate(member);self.assertEqual(c.get(url).status_code,403)
