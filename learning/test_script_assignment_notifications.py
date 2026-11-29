from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .models import Script, ScriptResource, DirectMessage
from .personnel_models import AdminAccess, SMSOutbox
from .script_notifications import ASSIGNMENT_MESSAGE

class AssignmentNotificationTests(TestCase):
    def test_training_only_admin_can_load_and_assign_once(self):
        User=get_user_model()
        admin=User.objects.create_user(username='training-admin',is_staff=True)
        AdminAccess.objects.create(user=admin,grants={'training':'write'})
        user=User.objects.create_user(username='+989121234567')
        script=Script.objects.create(title='Test',is_published=True)
        ScriptResource.objects.create(script=script,title='Read',kind='text',text_content='Test')
        client=APIClient();client.force_authenticate(admin)
        self.assertEqual(client.get('/api/admin/script-recipients/').status_code,200)
        self.assertEqual(client.get(f'/api/admin/scripts/performance/?script_id={script.pk}').status_code,200)
        for _ in range(2):
            response=client.post(f'/api/admin/scripts/{script.pk}/assign/',{'user_ids':[user.pk]},format='json')
            self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(DirectMessage.objects.filter(user=user,body=ASSIGNMENT_MESSAGE).count(),1)
        self.assertEqual(SMSOutbox.objects.filter(user=user).count(),1)
        client.force_authenticate(user)
        self.assertEqual(client.get('/api/admin/script-recipients/').status_code,403)
