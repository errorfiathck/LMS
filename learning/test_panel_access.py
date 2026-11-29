from .test_access_utils import grant_legacy_admin
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient
from .models import Script, ScriptAssignment, ScriptResource, ScriptResourceProgress


class PanelAccessTests(TestCase):
    def setUp(self):
        cache.clear();self.addCleanup(cache.clear)
        users=get_user_model()
        self.admin=users.objects.create_user(username='panel-admin',is_staff=True)
        grant_legacy_admin(self.admin)
        self.employee=users.objects.create_user(username='panel-employee')
        self.own_script=Script.objects.create(title='Administrator personal learning')
        self.other_script=Script.objects.create(title='Employee private learning')
        for owner,script in ((self.admin,self.own_script),(self.employee,self.other_script)):
            resource=ScriptResource.objects.create(script=script,title='Private step',kind='text',text_content='Personal content')
            assignment=ScriptAssignment.objects.create(user=owner,script=script)
            ScriptResourceProgress.objects.create(assignment=assignment,resource=resource,state='available')
        self.client=APIClient()

    def test_admin_can_use_personal_staff_panel_and_retain_admin_access(self):
        self.client.force_authenticate(self.admin)
        scripts=self.client.get('/api/scripts/')
        self.assertEqual(scripts.status_code,200)
        self.assertEqual([item['id'] for item in scripts.data],[str(self.own_script.pk)])
        self.assertEqual(self.client.get('/api/admin/scripts/').status_code,200)
        self.admin.refresh_from_db();self.assertTrue(self.admin.is_staff)
        self.assertEqual(self.client.get('/api/auth/me/').data['username'],self.admin.username)

    def test_switching_views_does_not_let_admin_record_activity_as_another_user(self):
        self.client.force_authenticate(self.admin)
        assignment=ScriptAssignment.objects.get(user=self.employee)
        progress=assignment.progress.get()
        reply=self.client.post(f'/api/scripts/{assignment.pk}/resources/{progress.resource_id}/activity/',{'action':'open'},format='json')
        self.assertEqual(reply.status_code,404)
        progress.refresh_from_db();self.assertIsNone(progress.started_at)

    def test_employee_and_logged_out_session_cannot_gain_admin_access(self):
        self.client.force_authenticate(self.employee)
        self.assertEqual(self.client.get('/api/admin/scripts/?panel=admin').status_code,403)
        self.assertEqual([item['id'] for item in self.client.get('/api/scripts/').data],[str(self.other_script.pk)])
        self.client.force_authenticate(None)
        self.assertIn(self.client.get('/api/scripts/').status_code,(401,403))
        self.assertIn(self.client.get('/api/admin/scripts/').status_code,(401,403))
