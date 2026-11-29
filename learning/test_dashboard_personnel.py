from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from . import test_dashboard as base
from .personnel_models import Team,TeamMembership,PersonnelRecord,AdminAccess

class OverviewPersonnelTests(TestCase):
 setUp=base.OverviewTests.setUp
 details=base.OverviewTests.details
 def members(self,team,**params):return self.client.get('/api/admin/dashboard/teams/',{'team':team,**params})
 def test_tree_includes_empty_inactive_and_excludes_deleted(self):
  empty=Team.objects.create(name='تیم آزمایشی خالی');inactive=Team.objects.create(name='تیم غیرفعال',active=False);deleted=Team.objects.create(name='حذف شده',deleted_at=timezone.now())
  r=self.details('teams');self.assertEqual(r.status_code,200);ids={x['id'] for x in r.data['results']};self.assertIn(str(empty.pk),ids);self.assertIn(str(inactive.pk),ids);self.assertNotIn(str(deleted.pk),ids)
  self.assertEqual(self.members(empty.pk).data['results'],[]);self.assertEqual(self.members(deleted.pk).status_code,404)
 def test_current_membership_and_unassigned_match(self):
  old=Team.objects.create(name='قدیمی');new=Team.objects.create(name='جدید');now=timezone.now()
  TeamMembership.objects.create(user=self.member,team=old,started_at=now-timedelta(days=5),ended_at=now)
  TeamMembership.objects.create(user=self.member,team=new,started_at=now)
  self.assertEqual(self.members(new.pk,search='مریم احمدی').data['count'],1);self.assertEqual(self.members(new.pk,search='مریم 1').data['count'],0);self.assertEqual(self.details('staff',search='مریم احمدی').data['count'],1);self.assertEqual(self.members(old.pk).data['count'],0);self.assertEqual(self.members(new.pk).data['count'],1)
  self.assertNotIn(str(self.member.pk),{r['id'] for r in self.members('unassigned').data['results']})
  self.assertEqual(self.details('teams').data['unassigned_count'],1)
 def test_members_are_paginated_and_searchable_in_own_team(self):
  team=Team.objects.create(name='تیم بزرگ');U=get_user_model()
  for i in range(23):TeamMembership.objects.create(user=U.objects.create_user(username=f'tree-{i}',first_name=f'کارمند {i}'),team=team,started_at=timezone.now())
  one=self.members(team.pk).data;two=self.members(team.pk,page=2).data
  self.assertEqual(one['count'],23);self.assertEqual(len(one['results']),20);self.assertEqual(len(two['results']),3);self.assertFalse({r['id'] for r in one['results']}&{r['id'] for r in two['results']})
  self.assertEqual(self.members(team.pk,search='tree-22').data['count'],1);self.assertEqual(self.members('unassigned',search='tree-22').data['count'],0)
 def test_personnel_scope_cards_and_member_fields_are_filtered(self):
  u=get_user_model().objects.create_user(username='limited-personnel',is_staff=True);AdminAccess.objects.create(user=u,grants={'reports':'read','accounts':'read'})
  PersonnelRecord.objects.create(user=self.member,kind='salary',title='Private salary',occurred_at=timezone.now(),amount=500000)
  self.client.force_authenticate(u);keys={x['key'] for x in self.client.get('/api/admin/dashboard/').data['sections']};self.assertIn('teams',keys);self.assertNotIn('payroll_records',keys)
  self.assertEqual(self.details('payroll_records').status_code,403)
  fields=self.members('unassigned').data['results'];self.assertNotIn('حقوق و پرداخت',str(fields));self.assertNotIn('Private salary',str(fields));self.assertNotIn('500000',str(fields))
 def test_report_only_cannot_access_tree_or_personnel_records(self):
  u=get_user_model().objects.create_user(username='reports-alone',is_staff=True);AdminAccess.objects.create(user=u,grants={'reports':'read'});self.client.force_authenticate(u)
  self.assertEqual(self.members('unassigned').status_code,403)
  for key in ['teams','staff','personnel_files','payroll_records','attendance_records','asset_records','sales_records']:self.assertEqual(self.details(key).status_code,403)
 def test_record_counts_exclude_archive_and_reconcile_with_details(self):
  now=timezone.now();PersonnelRecord.objects.create(user=self.member,kind='salary',title='حقوق',occurred_at=now,amount=500000)
  PersonnelRecord.objects.create(user=self.member,kind='salary',title='بایگانی',occurred_at=now,amount=1000,archived_at=now)
  summary=self.client.get('/api/admin/dashboard/').data;self.assertEqual(next(s['value'] for s in summary['sections'] if s['key']=='payroll_records'),1)
  r=self.details('payroll_records');self.assertEqual(r.data['count'],1);self.assertEqual(r.data['results'][0]['title'],'حقوق')
  rows=self.members('unassigned').data['results'];fields=next(r['fields'] for r in rows if r['id']==str(self.member.pk));self.assertEqual(next(f['value'] for f in fields if f['label']=='حقوق و پرداخت‌ها'),1)
 def test_staff_without_assignments_and_inactive_accounts_remain_visible(self):
  self.member.is_active=False;self.member.save();self.assertEqual(self.details('staff').data['count'],1);r=self.details('staff',active='');self.assertEqual(r.data['count'],2);self.assertIn('پایان همکاری',str(r.data));self.assertEqual(self.members('unassigned',active='').data['count'],2);self.assertEqual(self.members('unassigned',active='0').data['count'],1)
 def test_invalid_pages_and_team_are_safe(self):
  self.assertEqual(self.members('bad').status_code,404);self.assertEqual(self.members('unassigned',page='bad').status_code,400);self.assertEqual(self.members('unassigned',page=0).status_code,400)
  self.assertEqual(self.members('unassigned')['Cache-Control'],'private, no-store')
