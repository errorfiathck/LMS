from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Script,ScriptResource,ScriptAssignment,ScriptResourceProgress,QuizAttempt,ProfileChangeRequest,Notification,ScriptPenalty
from .personnel_models import AdminAccess,Team,TeamMembership,PersonnelBroadcast,SMSOutbox
import uuid

class OverviewTests(TestCase):
 def setUp(self):
  U=get_user_model();self.admin=U.objects.create_superuser(username='overview-admin',password=None);self.member=U.objects.create_user(username='+989121234567',first_name='مریم',last_name='احمدی');self.client=APIClient();self.client.force_authenticate(self.admin)
  self.script=Script.objects.create(title='فروش حرفه‌ای');self.stage=ScriptResource.objects.create(script=self.script,title='مرحله اول',kind='text');self.a=ScriptAssignment.objects.create(script=self.script,user=self.member);self.p=ScriptResourceProgress.objects.create(assignment=self.a,resource=self.stage,state='available')
 def details(self,key,**params):return self.client.get('/api/admin/dashboard/details/',{'section':key,**params})
 def test_drilldown_identifiers_follow_access(self):
  row=self.details('assignments').data['results'][0]
  self.assertEqual(row['user_id'],self.member.pk)
  self.assertEqual(row['script_id'],str(self.script.pk))
  self.assertEqual(self.details('scripts').data['results'][0]['script_id'],str(self.script.pk))
  delegated=get_user_model().objects.create_user(username='overview-read-only',is_staff=True)
  AdminAccess.objects.create(user=delegated,grants={'reports':'read'})
  self.client.force_authenticate(delegated)
  row=self.details('assignments').data['results'][0]
  self.assertNotIn('user_id',row)
  self.assertEqual(row['phone'],'')
  self.assertEqual(self.client.get('/api/admin/users/'+str(self.member.pk)+'/profile/').status_code,403)

 def test_assigned_people_and_counts_match_required_progress(self):
  optional=ScriptResource.objects.create(script=self.script,title='اختیاری',kind='text',required=False)
  self.p.state='completed';self.p.engaged_seconds=120;self.p.save()
  ScriptResourceProgress.objects.create(assignment=self.a,resource=optional,state='locked')
  response=self.client.get('/api/admin/dashboard/');self.assertEqual(response.status_code,200);self.assertEqual(response.data['completed'],1);self.assertEqual(response.data['incomplete'],0);self.assertEqual(response.data['verified_seconds'],120)
  team=Team.objects.get_or_create(name='فروش')[0];TeamMembership.objects.create(user=self.member,team=team,started_at=timezone.now())
  second=Script.objects.create(title='وبینار');ScriptAssignment.objects.create(script=second,user=self.member)
  r=self.details('users');self.assertEqual(r.data['count'],1);row=r.data['results'][0];self.assertEqual(row['person'],'مریم احمدی');self.assertEqual(row['phone'],self.member.username);self.assertEqual(row['subtitle'],'فروش');self.assertIn('وبینار',str(row['fields']));self.assertIn(self.script.title,' '.join(str(f['value']) for f in row['fields']))
 def test_all_people_are_paginated_and_searchable(self):
  U=get_user_model()
  for i in range(23):ScriptAssignment.objects.create(script=self.script,user=U.objects.create_user(username=f'overview-{i}',first_name=f'فرد {i}'))
  a=self.details('users').data;b=self.details('users',page=2).data
  self.assertEqual(a['count'],24);self.assertEqual(len(a['results']),20);self.assertEqual(len(b['results']),4);self.assertFalse({r['id'] for r in a['results']}&{r['id'] for r in b['results']})
  self.assertEqual(self.details('users',search='احمدی').data['count'],1)
 def test_permission_scoped_cards_and_no_phone_leak(self):
  reader=get_user_model().objects.create_user(username='reader',is_staff=True);AdminAccess.objects.create(user=reader,grants={'reports':'read'})
  self.client.force_authenticate(reader);r=self.client.get('/api/admin/dashboard/');keys={s['key'] for s in r.data['sections']};self.assertNotIn('profile_requests',keys);self.assertNotIn('sms_attention',keys)
  self.assertEqual(self.details('profile_requests').status_code,403);self.assertEqual(self.details('sms_attention').status_code,403)
  r=self.details('users');self.assertEqual(r.status_code,200);self.assertNotIn(self.member.username,str(r.data));self.assertEqual(self.details('users',search=self.member.username).data['count'],0)
  self.member.first_name=self.member.last_name='';self.member.save();self.assertNotIn(self.member.username,str(self.details('users').data))
 def test_non_report_admin_and_staff_cannot_read(self):
  self.client.force_authenticate(self.member);self.assertEqual(self.details('users').status_code,403)
  u=get_user_model().objects.create_user(username='accounts-only',is_staff=True);AdminAccess.objects.create(user=u,grants={'accounts':'write'});self.client.force_authenticate(u);self.assertEqual(self.details('users').status_code,403)
 def test_pending_requests_and_delivery_attention_are_read_only(self):
  ProfileChangeRequest.objects.create(user=self.member,changes={'first_name':'جدید'},reason='تصحیح نام')
  b=PersonnelBroadcast.objects.create(title='اعلان',body='پیام',audience={},request_key=uuid.uuid4())
  SMSOutbox.objects.create(broadcast=b,user=self.member,phone=self.member.username,status='uncertain')
  before=(Notification.objects.count(),SMSOutbox.objects.count(),ScriptPenalty.objects.count())
  self.assertEqual(self.details('profile_requests').data['count'],1);self.assertEqual(self.details('sms_attention').data['results'][0]['fields'][-1]['value'],'uncertain')
  self.assertEqual(before,(Notification.objects.count(),SMSOutbox.objects.count(),ScriptPenalty.objects.count()))
 def test_exam_reads_do_not_finalize_or_expose_answers(self):
  q=ScriptResource.objects.create(script=self.script,title='آزمون',kind='test');now=timezone.now();a=QuizAttempt.objects.create(assignment=self.a,resource=q,started_at=now-timedelta(minutes=5),expires_at=now-timedelta(minutes=1),questions=[{'answer_index':1}],answers=[1])
  r=self.details('active_exams');self.assertEqual(r.data['count'],1);self.assertNotIn('answer_index',str(r.data));a.refresh_from_db();self.assertIsNone(a.finished_at);self.assertFalse(ScriptPenalty.objects.exists())
  a.finished_at=now;a.reason='absence';a.score=100;a.passed=True;a.save();r=self.details('absences');self.assertEqual(r.data['count'],1);self.assertIn('قبول',str(r.data));self.assertEqual(self.details('active_exams').data['count'],0)
 def test_invalid_queries_and_empty_results(self):
  self.assertEqual(self.details('bad').status_code,400);self.assertEqual(self.details('users',page='no').status_code,400);self.assertEqual(self.details('users',page=0).status_code,400)
  r=self.details('users',search='بدون نتیجه');self.assertEqual(r.data['count'],0);self.assertEqual(r.data['results'],[]);self.assertEqual(r['Cache-Control'],'private, no-store')
 def test_empty_script_is_not_misreported_as_complete(self):
  self.stage.delete();r=self.client.get('/api/admin/dashboard/');self.assertEqual(r.data['completed'],0);self.assertEqual(self.details('unstarted').data['count'],1)
