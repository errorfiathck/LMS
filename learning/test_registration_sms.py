import io
from unittest.mock import patch
from types import SimpleNamespace
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.db import transaction
from django.test import TestCase
from rest_framework.test import APIClient
from .personnel_models import SMSOutbox, PersonnelBroadcast
from .registration_sms import queue_registration_sms, REGISTRATION_MESSAGE

class RegistrationSMSTests(TestCase):
    def setUp(self):
        cache.clear(); self.addCleanup(cache.clear)
        self.admin=get_user_model().objects.create_superuser(username='+989120009001',password=None)
        self.client=APIClient(); self.client.force_authenticate(self.admin)

    def create_account(self):
        return self.client.post('/api/admin/users/',{'phone_number':'09120009002','first_name':'نام','last_name':'آزمایشی','role':'learner','father_name':'پدر'},format='json')

    def test_registration_queues_exact_message_and_update_does_not_duplicate(self):
        with patch('learning.ippanel.send_personnel_message') as sender:
            response=self.create_account(); self.assertEqual(response.status_code,201,response.data)
            sender.assert_not_called()
        user=get_user_model().objects.get(pk=response.data['id'])
        row=SMSOutbox.objects.get(user=user)
        self.assertEqual(row.phone,'+989120009002'); self.assertEqual(row.status,'pending')
        self.assertEqual(row.broadcast.body,REGISTRATION_MESSAGE)
        self.assertTrue(REGISTRATION_MESSAGE.endswith('\nhttps://l.mrmahmudi.ir/'))
        queue_registration_sms(user,self.admin)
        result=self.client.patch(f'/api/admin/users/{user.pk}/',{'first_name':'اصلاح'},format='json')
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(SMSOutbox.objects.count(),1)
        with patch('learning.ippanel.send_personnel_message') as sender:
            call_command('process_personnel_sms',stdout=io.StringIO())
            call_command('process_personnel_sms',stdout=io.StringIO())
            sender.assert_called_once_with('+989120009002',REGISTRATION_MESSAGE)
        row.refresh_from_db();self.assertEqual(row.status,'sent');self.assertEqual(row.attempts,1)

    def test_duplicate_or_invalid_registration_does_not_queue(self):
        self.assertEqual(self.create_account().status_code,201)
        self.assertIn(self.create_account().status_code,(400,409))
        self.assertEqual(self.client.post('/api/admin/users/',{'phone_number':'invalid','role':'learner'},format='json').status_code,400)
        self.assertEqual(SMSOutbox.objects.count(),1)

    def test_failed_transaction_rolls_back_account_and_sms(self):
        with patch('learning.views.AuditLog.objects.create',side_effect=RuntimeError('rollback')):
            with self.assertRaises(RuntimeError):self.create_account()
        self.assertFalse(get_user_model().objects.filter(username='+989120009002').exists())
        self.assertEqual(SMSOutbox.objects.count(),0);self.assertEqual(PersonnelBroadcast.objects.count(),0)

    def test_django_admin_creation_queues_only_once(self):
        user=get_user_model()(username='+989120009003',first_name='New',last_name='Staff')
        model_admin=admin.site._registry[get_user_model()]
        model_admin.save_model(SimpleNamespace(user=self.admin),user,SimpleNamespace(changed_data=['username','first_name','last_name']),False)
        model_admin.save_model(SimpleNamespace(user=self.admin),user,SimpleNamespace(changed_data=['first_name']),True)
        self.assertEqual(SMSOutbox.objects.filter(user=user).count(),1)

    def test_provider_timeout_retained_without_duplicate_retry(self):
        self.create_account()
        with patch('learning.ippanel.send_personnel_message',side_effect=TimeoutError) as sender:
            call_command('process_personnel_sms',stdout=io.StringIO())
            call_command('process_personnel_sms',stdout=io.StringIO())
            sender.assert_called_once()
        row=SMSOutbox.objects.get();self.assertEqual(row.status,'uncertain');self.assertEqual(row.attempts,1)

    def test_changed_recipient_cancelled_and_existing_accounts_not_backfilled(self):
        self.assertEqual(SMSOutbox.objects.count(),0)
        self.create_account();row=SMSOutbox.objects.get()
        get_user_model().objects.filter(pk=row.user_id).update(username='+989120009004')
        with patch('learning.ippanel.send_personnel_message') as sender:
            call_command('process_personnel_sms',stdout=io.StringIO());sender.assert_not_called()
        row.refresh_from_db();self.assertEqual(row.status,'cancelled')

    def test_administrator_accounts_do_not_receive_staff_onboarding_sms(self):
        response=self.client.post('/api/admin/users/',{'phone_number':'09120009005','first_name':'Admin','last_name':'Account','role':'admin'},format='json')
        self.assertEqual(response.status_code,201,response.data)
        self.assertFalse(SMSOutbox.objects.exists())
