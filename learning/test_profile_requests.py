import tempfile
from pathlib import Path
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase,override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from .models import UserProfile,ProfileChangeRequest,ProfilePhoneChallenge,OTPChallenge,AuditLog,Notification
from .personnel_models import AdminAccess
from .profile_data import lock_admin_fields
from .test_personal_profiles import PNG

class ProfileRequestTests(TestCase):
    def setUp(self):
        cache.clear();self.addCleanup(cache.clear)
        directory=tempfile.TemporaryDirectory();self.addCleanup(directory.cleanup);self.root=Path(directory.name)
        config=override_settings(VIDEO_ROOT=self.root,OTP_MODE='development');config.enable();self.addCleanup(config.disable)
        U=get_user_model();self.admin=U.objects.create_superuser(username='+989120006001',password=None);self.staff=U.objects.create_user(username='+989120006002',first_name='Registered',last_name='Member');self.other=U.objects.create_user(username='+989120006003');self.manager=U.objects.create_user(username='+989120006004',is_staff=True);self.reader=U.objects.create_user(username='+989120006005',is_staff=True)
        AdminAccess.objects.create(user=self.manager,grants={'accounts':'write'});AdminAccess.objects.create(user=self.reader,grants={'accounts':'read'})
        self.profile=UserProfile.objects.create(user=self.staff,father_name='Admin father');lock_admin_fields(self.profile,['first_name','last_name','father_name'])
        self.client=APIClient();self.client.force_authenticate(self.staff)
    def create(self,changes=None,**extra):
        return self.client.post('/api/profile/change-requests/',{'changes':changes or {'first_name':'Requested'},**extra},format='json')
    def review(self,item,decision='approve',actor=None):
        self.client.force_authenticate(actor or self.admin)
        return self.client.post(f'/api/admin/profile-change-requests/{item}/review/',{'decision':decision,'note':'Reviewed'},format='json')
    def test_admin_fields_are_locked_and_unentered_details_remain_editable(self):
        response=self.client.patch('/api/profile/',{'first_name':'Bypass'},format='json');self.assertEqual(response.status_code,403)
        response=self.client.patch('/api/profile/',{'father_name':'Bypass'},format='json');self.assertEqual(response.status_code,403)
        response=self.client.patch('/api/profile/',{'education':'Degree','first_name':'Registered','locked_fields':[]},format='json');self.assertEqual(response.status_code,200,response.data)
        self.assertIn('first_name',response.data['locked_fields']);self.assertEqual(response.data['education'],'Degree')
        self.staff.refresh_from_db();self.assertEqual(self.staff.first_name,'Registered')
    def test_account_creation_date_and_admin_creation_provenance(self):
        self.client.force_authenticate(self.admin)
        response=self.client.post('/api/admin/users/',{'phone_number':'09120006666','first_name':'Admin name','father_name':'Admin father'},format='json');self.assertEqual(response.status_code,201,response.data)
        user=get_user_model().objects.get(pk=response.data['id']);profile=UserProfile.objects.get(user=user);self.assertEqual(profile.account_created_at,user.date_joined)
        self.assertTrue({'first_name','father_name','phone_number'}<=set(profile.locked_fields));self.assertNotIn('education',profile.locked_fields)
        self.client.force_authenticate(user)
        before=profile.account_created_at
        response=self.client.patch('/api/profile/',{'account_created_at':'2000-01-01T00:00:00Z'},format='json');self.assertEqual(response.status_code,200)
        profile.refresh_from_db();self.assertEqual(profile.account_created_at,before)
    def test_admin_updates_lock_new_fields_without_locking_empty_unentered_fields(self):
        self.client.force_authenticate(self.admin)
        response=self.client.patch(f'/api/admin/users/{self.staff.pk}/personal-profile/',{'education':'Admin degree','address':''},format='json');self.assertEqual(response.status_code,200,response.data)
        self.profile.refresh_from_db();self.assertIn('education',self.profile.locked_fields);self.assertNotIn('address',self.profile.locked_fields)
        self.client.patch(f'/api/admin/users/{self.staff.pk}/',{'first_name':'Admin changed'},format='json');self.client.force_authenticate(self.staff)
        self.assertEqual(self.client.patch('/api/profile/',{'first_name':'Bypass'},format='json').status_code,403)
    def test_request_appears_as_pending_notification_and_applies_only_after_approval(self):
        r=self.create();self.assertEqual(r.status_code,201,r.data);item=r.data['id'];self.staff.refresh_from_db();self.assertEqual(self.staff.first_name,'Registered')
        self.client.force_authenticate(self.manager);listing=self.client.get('/api/admin/profile-change-requests/');self.assertEqual(listing.status_code,200);self.assertEqual(listing.data['pending_count'],1);self.assertTrue(listing.data['results'][0]['can_review'])
        result=self.review(item,actor=self.manager);self.assertEqual(result.status_code,200,result.data);self.staff.refresh_from_db();self.assertEqual(self.staff.first_name,'Requested')
        self.assertEqual(self.review(item,actor=self.manager).status_code,200)
        self.assertEqual(AuditLog.objects.filter(action='profile_change_approved',object_id=item).count(),1);self.assertEqual(Notification.objects.filter(user=self.staff,kind='profile_change').count(),1)
        self.client.force_authenticate(self.staff);self.assertEqual(self.client.patch('/api/profile/',{'first_name':'Another direct change'},format='json').status_code,403)
    def test_rejection_cancel_and_duplicate_requests_preserve_information(self):
        r=self.create();item=r.data['id'];self.assertEqual(self.create({'last_name':'Other'}).status_code,409)
        self.assertEqual(self.review(item,'reject').status_code,200);self.staff.refresh_from_db();self.assertEqual(self.staff.first_name,'Registered')
        self.assertEqual(self.review(item,'approve').status_code,409)
        self.client.force_authenticate(self.staff);item=self.create({'last_name':'Requested last'}).data['id']
        self.assertEqual(self.client.post(f'/api/profile/change-requests/{item}/cancel/',{},format='json').status_code,200)
        self.assertEqual(self.review(item).status_code,409)
    def test_permissions_ownership_and_role_escalation_are_enforced(self):
        self.assertEqual(self.create({'is_superuser':True}).status_code,400)
        item=self.create().data['id']
        self.assertEqual(self.client.get('/api/admin/profile-change-requests/').status_code,403)
        self.assertEqual(self.review(item,actor=self.reader).status_code,403)
        self.client.force_authenticate(self.other);self.assertEqual(self.client.get('/api/profile/change-requests/').data['count'],0)
        self.assertEqual(self.client.post(f'/api/profile/change-requests/{item}/cancel/',{},format='json').status_code,404)
        self.assertEqual(self.review(item,actor=self.staff).status_code,403)
    def test_approval_does_not_overwrite_newer_admin_information(self):
        item=self.create().data['id'];self.client.force_authenticate(self.admin)
        self.client.patch(f'/api/admin/users/{self.staff.pk}/',{'first_name':'Newer admin value'},format='json')
        result=self.review(item);self.assertEqual(result.status_code,409,result.data);self.staff.refresh_from_db();self.assertEqual(self.staff.first_name,'Newer admin value');self.assertEqual(ProfileChangeRequest.objects.get(pk=item).status,'pending')
    def test_request_identity_document_is_private_and_applied_on_approval(self):
        r=self.client.post('/api/profile/change-requests/',{'changes':'{}','identity_document':SimpleUploadedFile('request.png',PNG,content_type='image/png')},format='multipart');self.assertEqual(r.status_code,201,r.data)
        item=ProfileChangeRequest.objects.get(pk=r.data['id']);self.assertNotIn(item.document_key,str(r.data));self.profile.refresh_from_db();self.assertFalse(self.profile.identity_key)
        image=self.client.get(r.data['document_url']);self.assertEqual(image.status_code,200);image.close()
        self.client.force_authenticate(self.other);self.assertEqual(self.client.get(r.data['document_url']).status_code,403)
        result=self.review(item.pk);self.assertEqual(result.status_code,200,result.data);self.profile.refresh_from_db();self.assertEqual(self.profile.identity_key,item.document_key);self.assertIn('identity_document',self.profile.locked_fields)
    def test_phone_requires_verified_proof_and_admin_approval(self):
        self.assertEqual(self.create({'phone_number':'09120007777'}).status_code,400)
        challenge=self.client.post('/api/profile/phone/request/',{'phone_number':'09120007777'},format='json');self.assertEqual(challenge.status_code,202,challenge.data)
        verified=self.client.post('/api/profile/phone/verify/',{'challenge_id':challenge.data['challenge_id'],'code':'123456'},format='json');self.assertEqual(verified.status_code,200,verified.data);self.assertTrue(verified.data['requires_approval'])
        self.staff.refresh_from_db();self.assertEqual(self.staff.username,'+989120006002')
        r=self.create({'phone_number':'09120007777'},phone_verification_id=verified.data['verification_id']);self.assertEqual(r.status_code,201,r.data)
        self.assertEqual(self.review(r.data['id']).status_code,200);self.staff.refresh_from_db();self.assertEqual(self.staff.username,'+989120007777')
    def test_pending_identity_rollback_leaves_no_private_file(self):
        from unittest.mock import patch
        with patch('learning.profile_requests.AuditLog.objects.create',side_effect=RuntimeError('Audit failure')):
            with self.assertRaises(RuntimeError):self.client.post('/api/profile/change-requests/',{'changes':'{}','identity_document':SimpleUploadedFile('request.png',PNG,content_type='image/png')},format='multipart')
        self.assertFalse(ProfileChangeRequest.objects.exists());self.assertFalse(list(self.root.rglob('*.png')))
    def test_self_approval_and_changes_to_other_admins_are_prohibited(self):
        self.client.force_authenticate(self.manager)
        item=self.create({'first_name':'Manager new name'}).data['id']
        self.assertEqual(self.review(item,actor=self.manager).status_code,403)
        self.assertEqual(self.review(item,actor=self.reader).status_code,403)
        self.assertEqual(self.review(item,actor=self.admin).status_code,200)
    def test_phone_proof_cannot_be_reused_after_cancelled_request(self):
        challenge=self.client.post('/api/profile/phone/request/',{'phone_number':'09120007777'},format='json').data['challenge_id']
        verified=self.client.post('/api/profile/phone/verify/',{'challenge_id':challenge,'code':'123456'},format='json').data
        item=self.create({'phone_number':'09120007777'},phone_verification_id=verified['verification_id']).data['id']
        self.client.post(f'/api/profile/change-requests/{item}/cancel/',{},format='json')
        self.assertEqual(self.create({'phone_number':'09120007777'},phone_verification_id=verified['verification_id']).status_code,400)
    def test_single_children_count_can_be_updated(self):
        from .profile_data import apply_fields,protected_changes
        self.profile.marital_status='single';self.profile.children_count=None;self.profile.locked_fields=['children_count'];self.profile.save()
        self.assertEqual(protected_changes(self.staff,self.profile,{'children_count':2}),[])
        apply_fields(self.staff,self.profile,{'children_count':2})
        self.profile.refresh_from_db();self.assertEqual(self.profile.children_count,2)
        apply_fields(self.staff,self.profile,{'marital_status':'single'})
        self.profile.refresh_from_db();self.assertEqual(self.profile.children_count,2)

    def test_marital_dependencies_are_displayed_and_conflicts_do_not_overwrite(self):
        self.profile.marital_status='married';self.profile.children_count=2;self.profile.save()
        item=self.create({'marital_status':'single'});self.assertEqual(item.status_code,201,item.data);self.assertNotIn('children_count',item.data['changes'])
        self.profile.children_count=3;self.profile.save()
        self.assertEqual(self.review(item.data['id']).status_code,409)
    def test_legacy_admin_values_are_backfilled_but_staff_entered_values_remain_editable(self):
        from django.apps import apps
        from django.db import connection
        from importlib import import_module
        self.profile.locked_fields=[];self.profile.education='Staff degree';self.profile.address='Admin address';self.profile.save()
        AuditLog.objects.create(actor=self.admin,action='phone_account_created',object_type='auth.User',object_id=str(self.staff.pk),metadata={})
        AuditLog.objects.create(actor=self.staff,action='personal_profile_updated',object_type='auth.User',object_id=str(self.staff.pk),metadata={'fields':['education']})
        from types import SimpleNamespace
        import_module('learning.migrations.0035_backfill_profile_provenance').seed(apps,SimpleNamespace(connection=connection))
        self.profile.refresh_from_db();self.assertIn('first_name',self.profile.locked_fields);self.assertIn('address',self.profile.locked_fields);self.assertNotIn('education',self.profile.locked_fields);self.assertEqual(self.profile.account_created_at,self.staff.date_joined)
    def test_django_admin_writes_also_protect_fields_and_creation_timestamp(self):
        from django.contrib import admin
        from django.test import RequestFactory
        from types import SimpleNamespace
        self.profile.locked_fields=[];self.profile.save()
        request=RequestFactory().post('/django-admin/auth/user/');request.user=self.admin
        model_admin=admin.site._registry[get_user_model()]
        self.staff.first_name='Infrastructure admin value'
        model_admin.save_model(request,self.staff,SimpleNamespace(changed_data=['first_name']),True)
        self.profile.refresh_from_db();self.assertIn('first_name',self.profile.locked_fields);self.assertIn('date_joined',model_admin.get_readonly_fields(request,self.staff))
        self.assertEqual(self.client.patch('/api/profile/',{'first_name':'Bypass'},format='json').status_code,403)
    def test_review_history_prevents_deleting_the_reviewer(self):
        item=self.create().data['id'];self.assertEqual(self.review(item,actor=self.manager).status_code,200)
        self.client.force_authenticate(self.admin)
        r=self.client.delete(f'/api/admin/users/{self.manager.pk}/');self.assertEqual(r.status_code,409,r.data)
        self.assertTrue(get_user_model().objects.filter(pk=self.manager.pk).exists())
        self.assertFalse(AuditLog.objects.filter(action='account_deleted',object_id=str(self.manager.pk)).exists())
