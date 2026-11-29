from datetime import timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.core.management import call_command, CommandError
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from learning.models import OTPChallenge, Script, ScriptAssignment, ScriptResource, ScriptResourceProgress, ScriptActivityEvent, AuditLog, DirectMessage

@override_settings(OTP_MODE='development', OTP_RESEND_SECONDS=60)
class OTPLoginTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user=get_user_model().objects.create_superuser(username='+989334754367',password=None,first_name='Artin',last_name='Zakeri')
        self.client=APIClient(enforce_csrf_checks=True)
        self.client.get('/api/auth/csrf/')
    def post(self,url,data,client=None):
        client=client or self.client
        return client.post(url,data,format='json',HTTP_X_CSRFTOKEN=client.cookies['csrftoken'].value)
    def request(self,phone='09334754367'):
        return self.post('/api/auth/otp/request/',{'phone_number':phone})
    def verify(self,challenge,code='7',client=None):
        return self.post('/api/auth/otp/verify/',{'challenge_id':str(challenge),'code':code},client)
    def test_any_numeric_code_authenticates_only_existing_account_and_is_one_use(self):
        response=self.request()
        self.assertEqual(response.status_code,202)
        self.assertEqual(response.data['mode'],'development')
        challenge=response.data['challenge_id']
        self.assertEqual(self.verify(challenge).status_code,200)
        self.assertEqual(self.client.get('/api/auth/me/').data['full_name'],'Artin Zakeri')
        self.assertEqual(self.client.get('/api/admin/dashboard/').status_code,200)
        self.assertEqual(self.verify(challenge).status_code,400)
        self.assertEqual(AuditLog.objects.get(action='otp_login').metadata,{'mode':'development'})
    def test_phone_and_code_are_strictly_numeric_and_persian_digits_work(self):
        for value in ('+989334754367','0933abc4367','0933 4754367','0933.4754367','', '000'):
            with self.subTest(value=value): self.assertEqual(self.request(value).status_code,400)
        response=self.request('۰۹۳۳۴۷۵۴۳۶۷');self.assertEqual(response.status_code,202)
        for code in ('abc','1e3','1.0','-1',' 1',''):
            self.assertEqual(self.verify(response.data['challenge_id'],code).status_code,400)
        self.assertEqual(self.verify(response.data['challenge_id'],'۱۲۳').status_code,200)
    def test_another_browser_cannot_redeem_challenge(self):
        response=self.request()
        other=APIClient(enforce_csrf_checks=True);other.get('/api/auth/csrf/')
        self.assertEqual(self.verify(response.data['challenge_id'],'123',other).status_code,400)
        self.assertEqual(self.verify(response.data['challenge_id']).status_code,200)
    def test_expiration_and_deactivated_accounts(self):
        challenge=self.request().data['challenge_id']
        OTPChallenge.objects.filter(pk=challenge).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertTrue(self.verify(challenge).data['restart_required'])
        OTPChallenge.objects.all().delete()
        challenge=self.request().data['challenge_id']
        self.user.is_active=False;self.user.save()
        self.assertEqual(self.verify(challenge).status_code,400)
    def test_unknown_phone_does_not_create_an_account(self):
        challenge=self.request('09121112233').data['challenge_id']
        self.assertEqual(self.verify(challenge).status_code,400)
        self.assertEqual(get_user_model().objects.count(),1)
    def test_resend_cooldown_and_reissue_invalidation(self):
        first=self.request().data['challenge_id']
        self.assertEqual(self.request().status_code,429)
        OTPChallenge.objects.filter(pk=first).update(created_at=timezone.now()-timedelta(seconds=61))
        second=self.request().data['challenge_id']
        self.assertNotEqual(first,second)
        self.assertEqual(self.verify(first).status_code,400)
        self.assertEqual(self.verify(second).status_code,200)
    def test_csrf_required_on_both_otp_endpoints(self):
        self.assertEqual(self.client.post('/api/auth/otp/request/',{'phone_number':'09334754367'},format='json').status_code,403)
        challenge=self.request().data['challenge_id']
        self.assertEqual(self.client.post('/api/auth/otp/verify/',{'challenge_id':challenge,'code':'1'},format='json').status_code,403)
    @override_settings(OTP_MODE='sms')
    def test_real_sms_mode_hashes_codes_and_accepts_only_the_correct_code(self):
        with patch('learning.otp.import_string') as provider:
            response=self.request()
            code=provider.return_value.call_args.args[1]
        challenge=OTPChallenge.objects.get(pk=response.data['challenge_id'])
        self.assertNotIn(code,str(response.data));self.assertNotEqual(code,challenge.code_hash)
        self.assertTrue(check_password(code,challenge.code_hash))
        self.assertEqual(self.verify(challenge.pk,'7').status_code,400)
        self.assertEqual(self.verify(challenge.pk,code).status_code,200)
    @override_settings(OTP_MODE='sms',OTP_SMS_SENDER='learning.otp.unconfigured_sms_sender')
    def test_missing_sms_provider_fails_closed(self):
        response=self.request()
        self.assertEqual(response.status_code,503)
        self.assertIsNotNone(OTPChallenge.objects.get().consumed_at)
        self.assertEqual(response.data['retry_after'],60)
        self.assertEqual(self.request().status_code,429)
        self.assertEqual(self.client.get('/api/auth/me/').status_code,403)
    @override_settings(OTP_MODE='sms')
    def test_attempt_limit_blocks_even_the_correct_code(self):
        with patch('learning.otp.import_string') as provider:
            challenge=self.request().data['challenge_id'];code=provider.return_value.call_args.args[1]
        for i in range(5): self.assertEqual(self.verify(challenge,'7').status_code,400)
        self.assertEqual(self.verify(challenge,code).status_code,400)
    def test_mode_change_invalidates_development_challenge(self):
        challenge=self.request().data['challenge_id']
        with override_settings(OTP_MODE='sms'): self.assertEqual(self.verify(challenge).status_code,400)
    def test_django_admin_uses_the_otp_login_page(self):
        response=self.client.get('/django-admin/login/')
        self.assertEqual(response.status_code,302)
        self.assertEqual(response['Location'],'/')
    def test_request_endpoint_is_ip_throttled(self):
        for i in range(10):
            response=self.request('0912'+str(i).zfill(7))
            self.assertEqual(response.status_code,202)
        self.assertEqual(self.request('09123334444').status_code,429)
    def test_unset_password_is_rejected(self):
        response=self.post('/api/auth/login/',{'username':self.user.username,'password':'anything'})
        self.assertEqual(response.status_code,400)
        self.assertEqual(self.client.get('/api/auth/me/').status_code,403)

    def test_own_password_setup_and_change_for_admin_and_staff(self):
        learner=get_user_model().objects.create(username='+989121234567',password='')
        setup='Valid-First-Password-2026!'
        replacement='Different-Private-Password-2026!'
        for user in (self.user,learner):
            with self.subTest(staff=user.is_staff):
                self.client.force_login(user)
                endpoint='/api/profile/password/'
                self.assertFalse(self.client.get(endpoint).data['has_password'])
                self.assertEqual(self.client.post(endpoint,{'new_password':setup},format='json').status_code,403)
                self.assertEqual(self.post(endpoint,{'new_password':'short'}).status_code,400)
                self.assertEqual(self.post(endpoint,{'new_password':setup}).status_code,200)
                self.assertEqual(self.client.get('/api/auth/me/').status_code,200)
                self.assertEqual(self.post(endpoint,{'new_password':replacement}).status_code,400)
                self.assertEqual(self.post(endpoint,{'current_password':setup,'new_password':replacement}).status_code,200)
                self.client.logout()
                self.client.get('/api/auth/csrf/')
                result=self.post('/api/auth/login/',{'username':user.username,'password':replacement})
                self.assertEqual(result.status_code,200)
                self.assertEqual(result.data['is_staff'],user.is_staff)
                self.client.logout()
                self.client.get('/api/auth/csrf/')

    @override_settings(OTP_MODE='sms')
    def test_recovery_is_separate_from_login_and_bound_to_browser(self):
        root='/api/auth/password/recovery/'
        old_password='Original-Personal-Password-123'
        new_password='Replacement-Personal-Password-456'
        self.user.set_password(old_password)
        self.user.save(update_fields=['password'])
        existing=APIClient();existing.force_login(self.user)
        with patch('learning.otp.import_string') as provider:
            start=self.post(root+'request/',{'phone_number':'09334754367'})
            code=provider.return_value.call_args.args[1]
        self.assertEqual(start.status_code,202)
        challenge=start.data['challenge_id']
        reset={'challenge_id':challenge,'new_password':new_password}
        self.assertEqual(self.post(root+'reset/',reset).status_code,400)
        self.assertEqual(self.verify(challenge,code).status_code,400)
        self.assertEqual(self.post(root+'verify/',{'challenge_id':challenge,'code':'1'}).status_code,400)
        self.assertEqual(self.post(root+'verify/',{'challenge_id':challenge,'code':code}).status_code,200)
        self.assertEqual(self.client.get('/api/auth/me/').status_code,403)
        other=APIClient(enforce_csrf_checks=True);other.get('/api/auth/csrf/')
        self.assertEqual(self.post(root+'reset/',reset,other).status_code,400)
        self.assertEqual(self.post(root+'reset/',{**reset,'new_password':'short'}).status_code,400)
        self.assertEqual(self.post(root+'reset/',reset).status_code,204)
        self.assertEqual(self.post(root+'reset/',reset).status_code,400)
        self.assertEqual(existing.get('/api/auth/me/').status_code,403)
        self.assertEqual(self.post('/api/auth/login/',{'username':self.user.username,'password':old_password}).status_code,400)
        self.assertEqual(self.post('/api/auth/login/',{'username':self.user.username,'password':new_password}).status_code,200)

    def test_recovery_requires_real_sms_mode(self):
        result=self.post('/api/auth/password/recovery/request/',{'phone_number':'09334754367'})
        self.assertEqual(result.status_code,503)
        self.assertFalse(OTPChallenge.objects.exists())

    @override_settings(OTP_MODE='sms')
    def test_provider_credit_failure_is_actionable_audited_and_cannot_authenticate(self):
        from learning.ippanel import SMSDeliveryError
        failure=SMSDeliveryError('insufficient_credit',402,'400-1')
        with patch('learning.otp.import_string') as adapter:
            adapter.return_value.side_effect=failure
            response=self.request()
        self.assertEqual(response.status_code,503)
        self.assertIn('اعتبار سرویس پیامک کافی نیست',response.data['detail'])
        self.assertTrue(response.data['restart_required'])
        self.assertEqual(response.data['retry_after'],60)
        event=AuditLog.objects.get(action='otp_sms_failed')
        self.assertEqual(event.metadata['reason'],'insufficient_credit')
        self.assertEqual(event.metadata['http_status'],402)
        self.assertEqual(event.metadata['provider_code'],'400-1')
        self.assertNotIn('code_hash',str(event.metadata))
        challenge=OTPChallenge.objects.get()
        self.assertIsNotNone(challenge.consumed_at)
        self.assertEqual(self.verify(challenge.pk,'123456').status_code,400)
        self.assertEqual(self.request().status_code,429)
        self.assertEqual(self.client.get('/api/auth/me/').status_code,403)

class ResetUserDataTests(TransactionTestCase):
    def test_reset_requires_flag_and_removes_all_user_evidence_and_messages(self):
        with TemporaryDirectory() as directory, override_settings(BASE_DIR=Path(directory),VIDEO_ROOT=Path(directory)/'media'):
            old=get_user_model().objects.create_superuser(username='old-admin',password='Old-pass-123456')
            staff=get_user_model().objects.create_user(username='old-staff')
            script=Script.objects.create(title='Retained training content')
            resource=ScriptResource.objects.create(script=script,title='Read',kind='text')
            assignment=ScriptAssignment.objects.create(script=script,user=staff,assigned_by=old)
            ScriptResourceProgress.objects.create(assignment=assignment,resource=resource)
            ScriptActivityEvent.objects.create(assignment=assignment,resource=resource,action='open')
            AuditLog.objects.create(actor=None,action='old_profile',object_type='auth.User',object_id=str(old.pk),metadata={'private':'old user'})
            from learning.models import MemberBulkAction
            MemberBulkAction.objects.create(actor=old,kind='sms',payload={'private':'old user'},recipients=[staff.pk])
            root=Path(directory)/'media';root.mkdir();(root/'message.wav').write_bytes(b'private')
            DirectMessage.objects.create(user=staff,sent_by=old,audio_storage_key='message.wav')
            (Path(directory)/'.local-credentials.txt').write_text('obsolete credentials')
            self.client.force_login(old)
            kwargs={'phone':'09334754367','first_name':'Artin','last_name':'Zakeri','stdout':StringIO()}
            with self.assertRaises(CommandError): call_command('reset_user_data',**kwargs)
            self.assertEqual(get_user_model().objects.count(),2)
            call_command('reset_user_data',confirm_delete=True,**kwargs)
            self.assertEqual(get_user_model().objects.count(),1)
            self.assertFalse(MemberBulkAction.objects.exists())
            user=get_user_model().objects.get()
            self.assertEqual(user.username,'+989334754367');self.assertEqual(user.get_full_name(),'Artin Zakeri')
            self.assertTrue(user.is_superuser and user.is_staff and user.is_active);self.assertFalse(user.has_usable_password())
            for model in (ScriptAssignment,ScriptResourceProgress,ScriptActivityEvent,AuditLog,DirectMessage,OTPChallenge,Session): self.assertEqual(model.objects.count(),0)
            self.assertTrue(Script.objects.filter(pk=script.pk).exists())
            self.assertFalse((root/'message.wav').exists());self.assertFalse((Path(directory)/'.local-credentials.txt').exists())
