import base64
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from .models import UserProfile, PersonnelRecord, ProfilePhoneChallenge, OTPChallenge
from .profile_data import profile_status, process_due_profiles

PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')
class PersonalProfileTests(TestCase):
    def setUp(self):
        cache.clear();self.addCleanup(cache.clear)
        root=tempfile.TemporaryDirectory();self.addCleanup(root.cleanup);self.root=Path(root.name)
        config=override_settings(VIDEO_ROOT=self.root,OTP_MODE='development');config.enable();self.addCleanup(config.disable)
        U=get_user_model();self.user=U.objects.create_user(username='+989120001111',first_name='Sample',last_name='Member');self.admin=U.objects.create_superuser(username='+989120002222',password=None)
        self.client=APIClient();self.client.force_authenticate(self.user)
    def complete(self):
        return dict(father_name='پدر',birth_certificate_number='۰۰۱۲۳',national_id='۰۰۱۲۳۴۵۶۷۸',education='کارشناسی',address='تهران، نشانی نمونه',postal_code='۱۲۳۴۵۶۷۸۹۰',marital_status='married',children_count=0,bank_account='IR820540102680020817909002',identity_document=SimpleUploadedFile('document.png',PNG,content_type='image/png'))
    def test_admin_creation_is_optional_and_does_not_start_clock(self):
        self.client.force_authenticate(self.admin)
        r=self.client.post('/api/admin/users/',{'phone_number':'09120003333','role':'learner'},format='json')
        self.assertEqual(r.status_code,201,r.data);p=UserProfile.objects.get(user_id=r.data['id']);self.assertIsNone(p.completion_due_at)
    def test_admin_creation_accepts_complete_private_details(self):
        self.client.force_authenticate(self.admin)
        r=self.client.post('/api/admin/users/',{'phone_number':'09120003333',**self.complete()},format='multipart')
        self.assertEqual(r.status_code,201,r.data)
        p=UserProfile.objects.get(user_id=r.data['id']);self.assertEqual(p.national_id,'0012345678');self.assertTrue((self.root/p.identity_key).is_file());self.assertNotIn('national_id',r.data)
    def test_login_deadline_stable_and_admin_read_does_not_start_it(self):
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.get(f'/api/admin/users/{self.user.pk}/personal-profile/').status_code,200)
        self.assertIsNone(UserProfile.objects.get(user=self.user).completion_due_at)
        self.client.force_authenticate(self.user)
        first=self.client.get('/api/auth/me/').data['profile_completion'];second=self.client.get('/api/auth/me/').data['profile_completion']
        self.assertEqual(first['due_at'],second['due_at']);p=UserProfile.objects.get(user=self.user)
        self.assertEqual(p.completion_due_at-p.completion_started_at,timedelta(hours=24));self.assertEqual(first['penalty_tomans'],250000)
    def test_complete_profile_document_auth_and_zero_children(self):
        r=self.client.patch('/api/profile/',self.complete(),format='multipart');self.assertEqual(r.status_code,200,r.data)
        self.assertTrue(r.data['completion']['complete']);self.assertIsNone(r.data['completion']['due_at']);self.assertEqual(r.data['children_count'],0)
        image=self.client.get('/api/profile/identity-document/');self.assertEqual(image.status_code,200);self.assertEqual(b''.join(image.streaming_content),PNG);self.assertIn('no-store',image['Cache-Control']);image.close()
        self.client.force_authenticate(self.admin);document=self.client.get(f'/api/admin/users/{self.user.pk}/personal-profile/identity-document/');self.assertEqual(document.status_code,200);document.close()
        other=get_user_model().objects.create_user(username='+989120004444');self.client.force_authenticate(other)
        self.assertEqual(self.client.get(f'/api/admin/users/{self.user.pk}/personal-profile/identity-document/').status_code,403)
        self.assertEqual(self.client.get('/api/profile/identity-document/').status_code,404)
        self.client.force_authenticate(None);self.assertIn(self.client.get('/api/profile/').status_code,(401,403))
    def test_bad_image_and_invalid_identifiers_do_not_save(self):
        r=self.client.patch('/api/profile/',{'national_id':'123','identity_document':SimpleUploadedFile('fake.png',b'not an image',content_type='image/png')},format='multipart')
        self.assertEqual(r.status_code,400);self.assertFalse(list(self.root.rglob('*.png')))
    def test_deadline_penalty_exactly_once_and_late_completion_retains_history(self):
        profile_status(self.user);p=UserProfile.objects.get(user=self.user);p.completion_due_at=timezone.now()-timedelta(seconds=1);p.save()
        self.assertEqual(process_due_profiles(),1);self.assertEqual(process_due_profiles(),0)
        for _ in range(2):self.client.get('/api/auth/me/')
        r=self.client.patch('/api/profile/',self.complete(),format='multipart');self.assertEqual(r.status_code,200,r.data)
        self.assertTrue(r.data['completion']['complete']);penalties=PersonnelRecord.objects.filter(user=self.user,source='profile_completion');self.assertEqual(penalties.count(),1);self.assertEqual(penalties.get().amount,250000)
    def test_late_save_cannot_bypass_penalty_and_single_does_not_need_children(self):
        profile_status(self.user);UserProfile.objects.filter(user=self.user).update(completion_due_at=timezone.now()-timedelta(seconds=1))
        values=self.complete();values['marital_status']='single';del values['children_count']
        r=self.client.patch('/api/profile/',values,format='multipart');self.assertEqual(r.status_code,200,r.data);self.assertTrue(r.data['completion']['complete']);self.assertEqual(r.data['children_count'],0);self.assertEqual(PersonnelRecord.objects.filter(user=self.user).count(),1)
    def test_partial_edit_preserves_values_and_cannot_change_privileges_or_phone(self):
        self.client.patch('/api/profile/',{'father_name':'Original'},format='json')
        r=self.client.patch('/api/profile/',{'first_name':'Updated','is_staff':True,'completion_due_at':None},format='json');self.assertEqual(r.status_code,200)
        self.user.refresh_from_db();self.assertFalse(self.user.is_staff);self.assertEqual(UserProfile.objects.get(user=self.user).father_name,'Original')
        self.assertEqual(self.client.patch('/api/profile/',{'phone_number':'09120005555'},format='json').status_code,403)
    def test_inactive_accounts_not_penalized(self):
        profile_status(self.user);UserProfile.objects.filter(user=self.user).update(completion_due_at=timezone.now()-timedelta(days=1));self.user.is_active=False;self.user.save();self.assertEqual(process_due_profiles(),0)
    def test_phone_change_bound_to_session_and_invalidates_login_codes(self):
        self.client.force_authenticate(None);self.client.force_login(self.user)
        old=OTPChallenge.objects.create(user=self.user,phone_number=self.user.username,code_hash=make_password('123456'),session_hash='x',mode='development',expires_at=timezone.now()+timedelta(minutes=5))
        r=self.client.post('/api/profile/phone/request/',{'phone_number':'09120005555'},format='json');self.assertEqual(r.status_code,202,r.data)
        challenge=r.data['challenge_id'];other=APIClient();other.force_login(self.user)
        self.assertEqual(other.post('/api/profile/phone/verify/',{'challenge_id':challenge,'code':'123456'},format='json').status_code,400)
        r=self.client.post('/api/profile/phone/verify/',{'challenge_id':challenge,'code':'123456'},format='json');self.assertEqual(r.status_code,200,r.data);self.assertTrue(r.data['requires_approval']);self.user.refresh_from_db();self.assertEqual(self.user.username,'+989120001111')
        verification_id=r.data['verification_id']
        self.assertEqual(self.client.post('/api/profile/phone/verify/',{'challenge_id':challenge,'code':'123456'},format='json').status_code,400)
        proposed=self.client.post('/api/profile/change-requests/',{'changes':{'phone_number':'09120005555'},'phone_verification_id':verification_id},format='json');self.assertEqual(proposed.status_code,201,proposed.data)
        self.client.force_authenticate(self.admin)
        approved=self.client.post(f"/api/admin/profile-change-requests/{proposed.data['id']}/review/",{'decision':'approve'},format='json');self.assertEqual(approved.status_code,200,approved.data)
        self.user.refresh_from_db();self.assertEqual(self.user.username,'+989120005555');old.refresh_from_db();self.assertIsNotNone(old.consumed_at)
    @override_settings(OTP_MODE='sms',OTP_SMS_SENDER='learning.otp.unconfigured_sms_sender')
    def test_wrong_phone_codes_consume_attempts_and_delivery_failure_is_safe(self):
        self.client.force_authenticate(None);self.client.force_login(self.user)
        with patch('learning.profiles.import_string',return_value=lambda phone,code:None):r=self.client.post('/api/profile/phone/request/',{'phone_number':'09120005555'},format='json')
        self.assertEqual(r.status_code,202);p=ProfilePhoneChallenge.objects.get(pk=r.data['challenge_id']);p.code_hash=make_password('123456');p.save()
        r=self.client.post('/api/profile/phone/verify/',{'challenge_id':str(p.pk),'code':'000000'},format='json');self.assertEqual(r.status_code,400);p.refresh_from_db();self.assertEqual(p.attempts,1)
    def test_accounts_scope_is_required_for_private_data(self):
        manager=get_user_model().objects.create_user(username='+989120006666',is_staff=True)
        self.client.force_authenticate(manager);self.assertEqual(self.client.get(f'/api/admin/users/{self.user.pk}/personal-profile/').status_code,403)
    def test_replacing_document_deletes_old_file_after_commit(self):
        self.client.patch('/api/profile/',self.complete(),format='multipart');old=self.root/UserProfile.objects.get(user=self.user).identity_key
        with self.captureOnCommitCallbacks(execute=True):
            r=self.client.patch('/api/profile/',{'identity_document':SimpleUploadedFile('replacement.png',PNG,content_type='image/png')},format='multipart')
        self.assertEqual(r.status_code,200,r.data);self.assertFalse(old.exists());self.assertEqual(len(list(self.root.rglob('*.png'))),1)
    def test_new_document_cleaned_when_outer_transaction_fails(self):
        with patch('learning.profiles.refresh_completion',side_effect=RuntimeError('rollback')):
            with self.assertRaises(RuntimeError):self.client.patch('/api/profile/',self.complete(),format='multipart')
        self.assertFalse(list(self.root.rglob('*.png')));self.assertFalse(UserProfile.objects.filter(user=self.user).exists())
    def test_super_admin_profile_write_is_protected(self):
        from .personnel_models import AdminAccess
        manager=get_user_model().objects.create_user(username='+989120006666',is_staff=True);AdminAccess.objects.create(user=manager,grants={'accounts':'write'})
        self.client.force_authenticate(manager);r=self.client.patch(f'/api/admin/users/{self.admin.pk}/personal-profile/',{'father_name':'changed'},format='json');self.assertEqual(r.status_code,403)
    def test_read_only_accounts_admin_can_view_but_cannot_edit(self):
        from .personnel_models import AdminAccess
        manager=get_user_model().objects.create_user(username='+989120006666',is_staff=True);AdminAccess.objects.create(user=manager,grants={'accounts':'read'})
        self.client.force_authenticate(manager);self.assertEqual(self.client.get(f'/api/admin/users/{self.user.pk}/personal-profile/').status_code,200)
        self.assertEqual(self.client.patch(f'/api/admin/users/{self.user.pk}/personal-profile/',{'father_name':'changed'},format='json').status_code,403)
    def test_phone_mode_change_expiry_and_other_account_cannot_claim_challenge(self):
        self.client.force_authenticate(None);self.client.force_login(self.user)
        r=self.client.post('/api/profile/phone/request/',{'phone_number':'09120005555'},format='json');challenge=r.data['challenge_id'];p=ProfilePhoneChallenge.objects.get(pk=challenge)
        with override_settings(OTP_MODE='sms'):
            self.assertEqual(self.client.post('/api/profile/phone/verify/',{'challenge_id':challenge,'code':'123456'},format='json').status_code,400)
        other=get_user_model().objects.create_user(username='+989120007777');self.client.force_login(other)
        self.assertEqual(self.client.post('/api/profile/phone/verify/',{'challenge_id':challenge,'code':'123456'},format='json').status_code,400)
        self.client.force_login(self.user);p.expires_at=timezone.now()-timedelta(seconds=1);p.save()
        self.assertEqual(self.client.post('/api/profile/phone/verify/',{'challenge_id':challenge,'code':'123456'},format='json').status_code,400)
    def test_deleting_profile_removes_private_document_after_commit(self):
        self.client.patch('/api/profile/',self.complete(),format='multipart');p=UserProfile.objects.get(user=self.user);path=self.root/p.identity_key
        with self.captureOnCommitCallbacks(execute=True):p.delete()
        self.assertFalse(path.exists())
    def test_automation_worker_records_due_penalties_without_login(self):
        from django.core.management import call_command
        import io
        profile_status(self.user);UserProfile.objects.filter(user=self.user).update(completion_due_at=timezone.now()-timedelta(minutes=1))
        call_command('run_automation_rules',once=True,stdout=io.StringIO());self.assertEqual(PersonnelRecord.objects.filter(user=self.user,source='profile_completion').get().amount,250000)
    def test_manager_removes_profile_fine_without_reissuing_it_or_false_warning(self):
        profile_status(self.user);UserProfile.objects.filter(user=self.user).update(completion_due_at=timezone.now()-timedelta(minutes=1));process_due_profiles()
        row=PersonnelRecord.objects.get(user=self.user,source='profile_completion')
        self.client.force_authenticate(self.admin)
        endpoint=f'/api/admin/personnel/records/{row.pk}/'
        self.assertEqual(self.client.patch(endpoint,{'amount':'100000.50'},format='json').status_code,200)
        self.assertEqual(profile_status(self.user)['recorded_penalty_tomans'],100000.50)
        self.assertEqual(self.client.delete(endpoint).status_code,204)
        status=profile_status(self.user);self.assertTrue(status['penalty_removed']);self.assertEqual(status['recorded_penalty_tomans'],0)
        self.assertEqual(process_due_profiles(),0);self.assertEqual(PersonnelRecord.objects.filter(user=self.user,source='profile_completion').count(),1)
