from datetime import timedelta
from django.test import TestCase
from django.utils import timezone
from . import test_dashboard as base
from .models import UserProfile,Notification,ScriptPenalty,ScriptAssignment
from .personnel_models import Team,TeamMembership,SMSOutbox

class PersonnelFilterTests(TestCase):
 setUp=base.OverviewTests.setUp
 def list(self,**params):return self.client.get('/api/admin/users/',params)
 def complete(self):
  from .profile_data import FIELDS
  p,_=UserProfile.objects.get_or_create(user=self.member)
  for key in FIELDS:setattr(p,key,0 if key=='children_count' else 'single' if key=='marital_status' else 'filled')
  p.identity_key='synthetic.png';p.save();return p
 def test_completion_uses_policy_not_cached_completion_timestamp(self):
  p=self.complete();p.completed_at=None;p.save()
  self.assertEqual(self.list(profile_status='complete').data['count'],1)
  p.father_name='';p.completed_at=timezone.now();p.save();self.assertEqual(self.list(profile_status='complete').data['count'],0)
  self.assertEqual(self.list(profile_status='incomplete').data['count'],2)
 def test_married_zero_children_counts_as_complete_but_missing_does_not(self):
  p=self.complete();p.marital_status='married';p.save();self.assertEqual(self.list(profile_status='complete').data['count'],1)
  p.children_count=None;p.save();self.assertEqual(self.list(profile_status='complete').data['count'],0)
 def test_overdue_requires_incomplete_profile_and_real_expired_deadline(self):
  p=self.complete();p.completion_due_at=timezone.now()-timedelta(hours=1);p.save();self.assertEqual(self.list(profile_status='overdue').data['count'],0)
  p.identity_key='';p.save();self.assertEqual(self.list(profile_status='overdue').data['count'],1)
  p.completion_due_at=timezone.now()+timedelta(hours=1);p.save();self.assertEqual(self.list(profile_status='overdue').data['count'],0)
 def test_script_filter_deduplicates_and_combines_with_team_and_search(self):
  from .models import Script
  ScriptAssignment.objects.create(user=self.member,script=Script.objects.create(title='Another'))
  t=Team.objects.get_or_create(name='فروش')[0];TeamMembership.objects.create(user=self.member,team=t,started_at=timezone.now())
  r=self.list(script_status='assigned',team=t.pk,search='مریم');self.assertEqual(r.data['count'],1)
  self.assertEqual(self.list(script_status='unassigned').data['count'],1)
  self.assertEqual(self.list(script_status='unassigned',team=t.pk).data['count'],0)
 def test_login_status_and_active_filter_combine(self):
  self.member.last_login=timezone.now();self.member.is_active=False;self.member.save()
  self.assertEqual(self.list(login_status='logged_in',active='0').data['count'],1)
  self.assertEqual(self.list(login_status='never',active='1').data['count'],1)
 def test_filters_never_create_profiles_deadlines_fines_or_sms(self):
  before=(UserProfile.objects.count(),Notification.objects.count(),ScriptPenalty.objects.count(),SMSOutbox.objects.count())
  for status in ['complete','incomplete','overdue']:self.assertEqual(self.list(profile_status=status).status_code,200)
  self.assertEqual(before,(UserProfile.objects.count(),Notification.objects.count(),ScriptPenalty.objects.count(),SMSOutbox.objects.count()))
 def test_invalid_filters_are_rejected_and_member_cannot_access(self):
  for key in ['profile_status','script_status','login_status']:self.assertEqual(self.list(**{key:'bad'}).status_code,400)
  self.client.force_authenticate(self.member);self.assertEqual(self.list(profile_status='incomplete').status_code,403)
 def test_script_category_label_is_updated(self):
  groups={s['group'] for s in self.client.get('/api/admin/dashboard/').data['sections']};self.assertIn('اسکریپت',groups);self.assertNotIn('آموزش',groups)
