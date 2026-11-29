from django.test import TestCase
from django.contrib.auth import get_user_model
from .models import UserProfile
from .profile_data import status_payload

class SeniorReminderTests(TestCase):
 def test_only_senior_role_suppresses_reminder_without_faking_completion(self):
  for name,staff,senior in [('staff',False,False),('admin',True,False),('senior',True,True)]:
   user=get_user_model().objects.create_user(username=name,is_staff=staff,is_superuser=senior)
   profile=UserProfile.objects.create(user=user)
   payload=status_payload(user,profile)
   self.assertEqual(payload['show_reminder'],not senior)
   self.assertFalse(payload['complete'])
   self.assertTrue(payload['missing_fields'])
