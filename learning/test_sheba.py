from django.test import TestCase,SimpleTestCase
from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.test import APIClient
from .profile_data import ProfileFields
from .models import UserProfile,ProfileChangeRequest
from .sheba import normalize_sheba,valid_sheba

IBAN='IR820540102680020817909002' # public format example, not a personnel account

class ShebaValidationTests(SimpleTestCase):
    def test_normalizes_case_spacing_and_persian_arabic_digits(self):
        for value in [IBAN.lower(),'IR82 0540 1026 8002 0817 9090 02',IBAN[2:],IBAN.translate(str.maketrans('0123456789','۰۱۲۳۴۵۶۷۸۹')),IBAN.translate(str.maketrans('0123456789','٠١٢٣٤٥٦٧٨٩'))]:
            with self.subTest(value=value):
                s=ProfileFields(data={'bank_account':value});self.assertTrue(s.is_valid(),s.errors);self.assertEqual(s.validated_data['bank_account'],IBAN)
    def test_rejects_accounts_cards_wrong_country_length_or_checksum(self):
        for value in ['00123456789','6037991234567890','IR820540102680020817909003','DE820540102680020817909002',IBAN[:-1],IBAN+'0','IR'+('A'*24)]:
            with self.subTest(value=value):self.assertFalse(ProfileFields(data={'bank_account':value}).is_valid())
    def test_optional_blank_and_omitted(self):
        for value in [{},{'bank_account':''}]:self.assertTrue(ProfileFields(data=value).is_valid())
    def test_legacy_exception_only_exact_existing_value(self):
        s=ProfileFields(data={'bank_account':'001234'},context={'existing_bank_account':'001234'});self.assertTrue(s.is_valid(),s.errors)
        self.assertFalse(ProfileFields(data={'bank_account':'001235'},context={'existing_bank_account':'001234'}).is_valid())
        self.assertFalse(ProfileFields(data={'bank_account':'001234'}).is_valid())

class ShebaAPITests(TestCase):
    def setUp(self):
        cache.clear();self.addCleanup(cache.clear)
        U=get_user_model();self.admin=U.objects.create_superuser(username='+989120001001',password=None)
        self.user=U.objects.create_user(username='+989120001002',first_name='Test',last_name='Staff')
        self.profile=UserProfile.objects.create(user=self.user)
        self.client=APIClient();self.client.force_authenticate(self.user)
    def test_staff_invalid_rejected_valid_normalized_and_admin_lock_preserved(self):
        self.assertEqual(self.client.patch('/api/profile/',{'bank_account':'12345'},format='json').status_code,400)
        self.client.force_authenticate(self.admin)
        result=self.client.patch(f'/api/admin/users/{self.user.pk}/personal-profile/',{'bank_account':IBAN.lower()},format='json');self.assertEqual(result.status_code,200,result.data)
        self.profile.refresh_from_db();self.assertEqual(self.profile.bank_account,IBAN);self.assertIn('bank_account',self.profile.locked_fields)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.patch('/api/profile/',{'bank_account':''},format='json').status_code,403)
    def test_legacy_data_preserved_on_unrelated_edits(self):
        self.profile.bank_account='00123456789';self.profile.save()
        r=self.client.patch('/api/profile/',{'bank_account':'00123456789','education':'Updated'},format='json');self.assertEqual(r.status_code,200,r.data)
        self.profile.refresh_from_db();self.assertEqual(self.profile.bank_account,'00123456789');self.assertEqual(self.profile.education,'Updated')
    def test_correction_requests_and_approvals_validate_sheba(self):
        self.assertEqual(self.client.post('/api/profile/change-requests/',{'changes':{'bank_account':'12345'}},format='json').status_code,400)
        response=self.client.post('/api/profile/change-requests/',{'changes':{'bank_account':IBAN.lower()}},format='json');self.assertEqual(response.status_code,201,response.data)
        self.profile.refresh_from_db();self.assertEqual(self.profile.bank_account,'')
        self.client.force_authenticate(self.admin)
        r=self.client.post(f"/api/admin/profile-change-requests/{response.data['id']}/review/",{'decision':'approve'},format='json');self.assertEqual(r.status_code,200,r.data)
        self.profile.refresh_from_db();self.assertEqual(self.profile.bank_account,IBAN)
    def test_new_account_rejects_account_number_accepts_sheba_and_blank(self):
        self.client.force_authenticate(self.admin)
        data={'phone_number':'09120001003','role':'learner','bank_account':'12345'}
        self.assertEqual(self.client.post('/api/admin/users/',data,format='json').status_code,400)
        data['bank_account']=IBAN
        r=self.client.post('/api/admin/users/',data,format='json');self.assertEqual(r.status_code,201,r.data)
        self.assertEqual(UserProfile.objects.get(user_id=r.data['id']).bank_account,IBAN)
