from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .models import AuditLog
from .personnel_models import AdminAccess

class AdminPasswordTests(TestCase):
    def setUp(self):
        self.root=get_user_model().objects.create_superuser(username='root-password',password='old')
        self.target=get_user_model().objects.create_user(username='09121112233')
        self.client=APIClient();self.client.force_authenticate(self.root)
        self.url=f'/api/admin/users/{self.target.pk}/reset-password/'
    def test_set_change_validate_and_audit(self):
        for value in ['Unique-pass-942!Q','Second-pass-825!W']:
            response=self.client.post(self.url,{'new_password':value},format='json')
            self.assertEqual(response.status_code,204)
            self.target.refresh_from_db();self.assertTrue(self.target.check_password(value))
        event=AuditLog.objects.filter(action='password_changed').latest('created_at')
        self.assertEqual(event.actor,self.root)
        self.assertEqual(event.metadata,{'admin_reset':True})
        self.assertEqual(self.client.post(self.url,{'new_password':'123'},format='json').status_code,400)
        self.target.refresh_from_db();self.assertTrue(self.target.check_password('Second-pass-825!W'))
    def test_access_and_privileged_targets(self):
        manager=get_user_model().objects.create_user(username='limited',is_staff=True)
        AdminAccess.objects.create(user=manager,grants={'accounts':'read'})
        self.client.force_authenticate(manager)
        self.assertEqual(self.client.post(self.url,{'new_password':'Unique-pass-942!Q'}).status_code,403)
        AdminAccess.objects.filter(user=manager).update(grants={'accounts':'write'})
        self.assertEqual(self.client.post(self.url,{'new_password':'Unique-pass-942!Q'}).status_code,204)
        self.assertEqual(self.client.post(f'/api/admin/users/{self.root.pk}/reset-password/',{'new_password':'Unique-pass-942!Q'}).status_code,403)
        self.client.force_authenticate(self.target)
        self.assertEqual(self.client.post(self.url,{'new_password':'Unique-pass-942!Q'}).status_code,403)
