from datetime import timedelta
from django.test import TestCase,override_settings
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient
from . import test_dashboard as base
from .models import AuditLog,ProfileChangeRequest,Notification,UserProfile
from .personnel_models import PersonnelRecord,AdminAccess

class AdminNotificationTests(TestCase):
 setUp=base.OverviewTests.setUp
 def inbox(self,**params):return self.client.get('/api/admin/notifications/',params)
 def leave(self,**extra):
  now=timezone.now();return PersonnelRecord.objects.create(user=self.member,kind='leave',title='مرخصی آزمایشی',occurred_at=now,ended_at=now+timedelta(hours=1),minutes=60,status='pending',**extra)
 def test_mixed_filters_attention_and_history(self):
  self.leave();ProfileChangeRequest.objects.create(user=self.member,changes={'first_name':'جدید'},reason='تصحیح')
  r=self.inbox();self.assertEqual(r.status_code,200);self.assertEqual(r.data['attention_count'],2);self.assertEqual({i['type'] for i in r.data['results']},{'leave','corrections'})
  self.assertEqual(self.inbox(type='leave').data['count'],1);self.assertEqual(self.inbox(type='corrections').data['count'],1)
  self.assertEqual(self.inbox(search='مریم احمدی').data['count'],2);self.assertEqual(self.inbox(search='ناموجود').data['count'],0)
 def test_read_only_does_not_modify_records_or_notifications(self):
  self.leave();before=(PersonnelRecord.objects.count(),Notification.objects.count(),AuditLog.objects.count(),UserProfile.objects.count())
  for state in ['attention','all','resolved']:self.assertEqual(self.inbox(status=state).status_code,200)
  self.assertEqual(before,(PersonnelRecord.objects.count(),Notification.objects.count(),AuditLog.objects.count(),UserProfile.objects.count()))
 def test_scopes_enforced_without_training_grant(self):
  self.leave();ProfileChangeRequest.objects.create(user=self.member,changes={'first_name':'secret'})
  u=get_user_model().objects.create_user(username='attendance-admin',is_staff=True);AdminAccess.objects.create(user=u,grants={'attendance':'read'});self.client.force_authenticate(u)
  r=self.inbox();self.assertEqual(r.status_code,200);self.assertNotIn('corrections',{t['key'] for t in r.data['types']});self.assertEqual(self.inbox(type='corrections').status_code,403);self.assertFalse(r.data['results'][0]['can_review'])
 def test_leave_review_is_final_audited_and_notifies_user_once(self):
  leave=self.leave();url=f'/api/admin/notifications/leaves/{leave.pk}/review/'
  self.assertEqual(self.client.post(url,{'decision':'approve'},format='json').status_code,200)
  self.assertEqual(self.client.post(url,{'decision':'reject'},format='json').status_code,409)
  leave.refresh_from_db();self.assertEqual(leave.status,'approved');self.assertEqual(Notification.objects.filter(user=self.member,kind='leave_reviewed').count(),1);self.assertEqual(self.inbox().data['attention_count'],0)
 def test_review_permissions_self_and_import_protection(self):
  leave=self.leave();self.client.force_authenticate(self.member);self.assertEqual(self.inbox().status_code,403)
  self.client.force_authenticate(self.admin);own=PersonnelRecord.objects.create(user=self.admin,kind='leave',title='own',occurred_at=timezone.now(),minutes=60,status='pending')
  self.assertEqual(self.client.post(f'/api/admin/notifications/leaves/{own.pk}/review/',{'decision':'approve'}).status_code,403)
  leave.source='import';leave.save();self.assertEqual(self.client.post(f'/api/admin/notifications/leaves/{leave.pk}/review/',{'decision':'approve'}).status_code,403)
 def test_pagination_is_stable_and_inputs_validated(self):
  for i in range(22):ProfileChangeRequest.objects.create(user=get_user_model().objects.create_user(username=f'notify-{i}'),changes={'first_name':str(i)})
  a=self.inbox();b=self.inbox(page=2);self.assertEqual(len(a.data['results']),20);self.assertEqual(len(b.data['results']),2);self.assertFalse({x['id'] for x in a.data['results']}&{x['id'] for x in b.data['results']})
  for params in [{'type':'bad'},{'status':'bad'},{'page':'bad'}]:self.assertEqual(self.inbox(**params).status_code,400)
 def test_audit_evidence_fixes_login_filter_and_display(self):
  self.member.last_login=None;self.member.save();AuditLog.objects.create(actor=self.member,action='otp_login',object_type='auth.User',object_id=str(self.member.pk))
  r=self.client.get('/api/admin/users/',{'login_status':'logged_in'});self.assertEqual(r.data['count'],1);self.assertIsNotNone(r.data['results'][0]['last_login'])
  self.assertEqual(self.client.get('/api/admin/users/',{'login_status':'never'}).data['count'],1)
 @override_settings(OTP_MODE='development')
 def test_real_otp_login_updates_login_filter(self):
  from django.core.cache import cache
  cache.clear();c=APIClient();r=c.post('/api/auth/otp/request/',{'phone_number':'09121234567'},format='json');self.assertEqual(r.status_code,202,r.data)
  r=c.post('/api/auth/otp/verify/',{'challenge_id':r.data['challenge_id'],'code':'123456'},format='json');self.assertEqual(r.status_code,200,r.data)
  self.member.refresh_from_db();self.assertIsNotNone(self.member.last_login)
  self.assertEqual(self.client.get('/api/admin/users/',{'login_status':'logged_in'}).data['count'],1)
