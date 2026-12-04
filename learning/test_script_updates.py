import uuid
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Script,ScriptResource,ScriptAssignment,ScriptResourceProgress,DirectMessage,QuizAttempt
from .script_updates import pending,revision
class ScriptUpdateTests(TestCase):
 def setUp(self):
  U=get_user_model();self.admin=U.objects.create_superuser(username='editor',password='test');self.user=U.objects.create_user(username='member');self.c=APIClient();self.c.force_authenticate(self.admin)
  self.s=Script.objects.create(title='Training',is_published=True)
  self.step=ScriptResource.objects.create(script=self.s,title='First',kind='text',text_content='Old',ordering=0)
  self.later=ScriptResource.objects.create(script=self.s,title='Current',kind='text',text_content='Later',ordering=1)
  self.last=ScriptResource.objects.create(script=self.s,title='Future',kind='text',text_content='Future',ordering=2)
  self.a=ScriptAssignment.objects.create(script=self.s,user=self.user,acknowledged_at=timezone.now())
  self.p=ScriptResourceProgress.objects.create(assignment=self.a,resource=self.step,state='completed',page_seconds=45,completed_at=timezone.now())
  self.frontier=ScriptResourceProgress.objects.create(assignment=self.a,resource=self.later,state='in_progress',page_seconds=27,position_seconds=13)
  ScriptResourceProgress.objects.create(assignment=self.a,resource=self.last,state='locked')
 def edit(self,**data):
  self.c.force_authenticate(self.admin);return self.c.patch(f'/api/admin/script-resources/{self.step.pk}/',data,format='json')
 def activity(self,resource,**data):
  self.c.force_authenticate(self.user);return self.c.post(f'/api/scripts/{self.a.pk}/resources/{resource.pk}/activity/',{'content_revision':revision(resource),**data},format='json')
 def test_review_preserves_frontier_and_notifies_once(self):
  r=self.edit(text_content='Updated');self.assertEqual(r.status_code,200,r.data)
  self.a.refresh_from_db();self.assertEqual(pending(self.a),[str(self.step.pk)]);self.assertEqual(DirectMessage.objects.filter(user=self.user).count(),1)
  self.assertEqual(self.activity(self.later,action='open').status_code,409)
  self.assertEqual(self.activity(self.step,action='skip',confirmed=True).status_code,400)
  ScriptResourceProgress.objects.filter(pk=self.p.pk).update(page_seconds=999,engaged_seconds=999)
  r=self.activity(self.step,action='complete');self.assertEqual(r.status_code,200,r.data)
  self.a.refresh_from_db();self.assertEqual(pending(self.a),[]);self.frontier.refresh_from_db();self.assertEqual(self.frontier.state,'in_progress');self.assertEqual(self.frontier.page_seconds,27);self.assertEqual(self.frontier.position_seconds,13)
  self.assertEqual(self.a.progress.get(resource=self.last).state,'locked')
  self.assertEqual(self.edit(text_content='Updated').status_code,200);self.assertEqual(DirectMessage.objects.filter(user=self.user).count(),1)
 def test_stale_activity_cannot_complete_changed_content(self):
  self.edit(text_content='Updated');self.c.force_authenticate(self.user)
  r=self.c.post(f'/api/scripts/{self.a.pk}/resources/{self.step.pk}/activity/',{'action':'complete'},format='json');self.assertEqual(r.status_code,409)
 def test_completed_assignments_are_not_reopened(self):
  self.a.ended_at=timezone.now();self.a.outcome='completed';self.a.save();self.edit(text_content='Updated');self.p.refresh_from_db();self.assertEqual(self.p.state,'completed');self.assertFalse(DirectMessage.objects.exists())
 def test_changed_test_must_be_passed_and_failure_preserves_frontier(self):
  self.step.kind='test';self.step.quiz=[{'question':'Old','options':['yes','no'],'answer_index':0,'pass_percent':80}];self.step.save()
  r=self.edit(quiz=[{'question':'New','options':['yes','no'],'answer_index':0,'pass_percent':80}]);self.assertEqual(r.status_code,200,r.data)
  attempt=str(uuid.uuid4());r=self.activity(self.step,action='quiz_start',attempt_id=attempt);self.assertEqual(r.status_code,200,r.data)
  r=self.activity(self.step,action='quiz_submit',attempt_id=attempt,answers=[1]);self.assertEqual(r.status_code,200,r.data);self.frontier.refresh_from_db();self.assertEqual(self.frontier.state,'in_progress');self.assertEqual(self.frontier.page_seconds,27)
  attempt=str(uuid.uuid4());self.assertEqual(self.activity(self.step,action='quiz_start',attempt_id=attempt).status_code,200)
  self.assertEqual(self.activity(self.step,action='quiz_submit',attempt_id=attempt,answers=[0]).status_code,200)
  self.a.refresh_from_db();self.assertEqual(pending(self.a),[])
 def test_edit_active_test_preserves_original_questions_and_grading(self):
  self.step.kind='test'
  old=[{'question':'Original question','options':['Yes','No'],'answer_index':0,'pass_percent':75}]
  self.step.quiz=old
  self.step.save()
  self.p.state='available'
  self.p.save(update_fields=['state'])
  key=str(uuid.uuid4())
  self.assertEqual(self.activity(self.step,action='quiz_start',attempt_id=key).status_code,200)
  snapshot=QuizAttempt.objects.get(pk=key).questions
  self.assertEqual(snapshot[0]['question'],old[0]['question'])
  replacement=[{'question':'Revised question','options':['Yes','No'],'answer_index':1,'pass_percent':75}]
  self.assertEqual(self.edit(quiz=replacement).status_code,200)
  self.a.refresh_from_db()
  self.assertFalse(pending(self.a))
  self.c.force_authenticate(self.user)
  data=self.c.get('/api/scripts/').data[0]
  self.assertEqual(data['resources'][0]['quiz'][0]['question'],'Original question')
  self.assertNotIn('answer_index',data['resources'][0]['quiz'][0])
  url=f'/api/scripts/{self.a.pk}/resources/{self.step.pk}/activity/'
  result=self.c.post(url,{'action':'quiz_submit','attempt_id':key,'answers':[0],'content_revision':0},format='json')
  self.assertEqual(result.status_code,200,result.data)
  self.assertEqual(result.data['attempt']['score'],100)
  self.assertEqual(QuizAttempt.objects.get(pk=key).questions,snapshot)
  self.a.refresh_from_db()
  self.assertEqual(pending(self.a),[str(self.step.pk)])
  self.assertEqual(self.c.get('/api/scripts/').data[0]['resources'][0]['quiz'][0]['question'],'Revised question')

 def test_edit_other_stage_does_not_interrupt_active_exam(self):
  quiz=ScriptResource.objects.create(script=self.s,title='Active exam',kind='test',ordering=3,
   quiz=[{'question':'Question','options':['Yes','No'],'answer_index':0}])
  ScriptResourceProgress.objects.create(assignment=self.a,resource=quiz,state='available')
  key=str(uuid.uuid4())
  self.assertEqual(self.activity(quiz,action='quiz_start',attempt_id=key).status_code,200)
  self.assertEqual(self.edit(text_content='Revised lesson').status_code,200)
  self.a.refresh_from_db()
  self.assertFalse(pending(self.a))
  self.assertEqual(self.activity(quiz,action='quiz_submit',attempt_id=key,answers=[0]).status_code,200)
  self.a.refresh_from_db()
  self.assertEqual(pending(self.a),[str(self.step.pk)])

 def revise_test(self):
  self.step.kind='test'
  self.step.quiz=[{'question':'Old','options':['yes','no'],'answer_index':0,'pass_percent':80}]
  self.step.save()
  self.assertEqual(self.edit(quiz=[{**self.step.quiz[0],'question':'New'}]).status_code,200)
  return revision(self.step)

 def exempt(self,version):
  return self.c.post(f'/api/admin/script-assignments/{self.a.pk}/test-reviews/{self.step.pk}/exempt/',{'revision':version},format='json')

 def test_exemption_restores_only_selected_members_checkpoint(self):
  other=ScriptAssignment.objects.create(script=self.s,user=get_user_model().objects.create_user(username='other'))
  ScriptResourceProgress.objects.create(assignment=other,resource=self.step,state='completed')
  version=self.revise_test()
  report=self.c.get(f'/api/admin/scripts/performance/?script_id={self.s.pk}').data
  self.assertEqual(next(row for row in report if row['assignment_id']==str(self.a.pk))['pending_test_review']['revision'],version)
  self.assertEqual(self.exempt(version).status_code,204)
  self.assertEqual(self.exempt(version).status_code,204)
  self.a.refresh_from_db()
  other.refresh_from_db()
  self.frontier.refresh_from_db()
  self.p.refresh_from_db()
  self.assertEqual(pending(self.a),[])
  self.assertEqual(pending(other),[str(self.step.pk)])
  self.assertEqual((self.frontier.state,self.frontier.position_seconds,self.frontier.page_seconds),('in_progress',13,27))
  self.assertEqual(self.a.progress.get(resource=self.last).state,'locked')
  self.assertEqual(self.p.state,'completed')
  self.assertIsNone(self.p.quiz_score)
  self.assertFalse(self.a.quiz_attempts.exists())
  self.assertEqual(self.a.activity_events.filter(action='step_update_exempted').count(),1)
  self.assertEqual(self.activity(self.step,action='quiz_start',attempt_id=str(uuid.uuid4())).status_code,403)
  self.assertEqual(self.activity(self.later,action='open').status_code,200)
  self.assertEqual(self.edit(quiz=[{**self.step.quiz[0],'question':'Newer'}]).status_code,200)
  self.assertEqual(self.exempt(version).status_code,409)
  self.a.refresh_from_db()
  self.assertEqual(pending(self.a),[str(self.step.pk)])

 def test_exemption_requires_training_write_and_no_active_attempt(self):
  version=self.revise_test()
  from .personnel_models import AdminAccess
  reader=get_user_model().objects.create_user(username='reader',is_staff=True)
  AdminAccess.objects.create(user=reader,grants={'training':'read'})
  self.c.force_authenticate(reader)
  self.assertEqual(self.exempt(version).status_code,403)
  self.assertEqual(self.activity(self.step,action='quiz_start',attempt_id=str(uuid.uuid4())).status_code,200)
  self.c.force_authenticate(self.admin)
  self.assertEqual(self.exempt(version).status_code,409)
  self.a.refresh_from_db()
  self.assertEqual(pending(self.a),[str(self.step.pk)])

 def test_exemption_advances_when_revised_test_is_the_current_frontier(self):
  self.p.state='in_progress'
  self.p.save(update_fields=['state'])
  self.frontier.state='locked'
  self.frontier.save(update_fields=['state'])
  self.assertEqual(self.exempt(self.revise_test()).status_code,204)
  self.frontier.refresh_from_db()
  self.assertEqual(self.frontier.state,'available')
  self.assertEqual(self.a.progress.get(resource=self.last).state,'locked')

 def test_failed_revised_test_reopens_lessons_and_allows_skipping(self):
  from .models import ScriptActivityEvent
  from .script_updates import retry_stages
  earlier=ScriptResource.objects.create(script=self.s,title='Earlier passed exam',kind='test',ordering=0,
   quiz=[{'question':'Q','options':['yes','no'],'answer_index':0}])
  ScriptResourceProgress.objects.create(assignment=self.a,resource=earlier,state='completed',quiz_score=100)
  lesson=ScriptResource.objects.create(script=self.s,title='Review lesson',kind='text',ordering=1,text_content='Lesson')
  row=ScriptResourceProgress.objects.create(assignment=self.a,resource=lesson,state='completed',page_seconds=27)
  self.step.ordering=2
  self.step.save(update_fields=['ordering'])
  self.later.ordering=3
  self.later.save(update_fields=['ordering'])
  self.last.ordering=4
  self.last.save(update_fields=['ordering'])

  self.revise_test()
  attempt=str(uuid.uuid4())
  self.assertEqual(self.activity(self.step,action='quiz_start',attempt_id=attempt).status_code,200)
  self.assertEqual(self.activity(self.step,action='quiz_submit',attempt_id=attempt,answers=[1]).status_code,200)
  self.a.refresh_from_db()
  self.assertEqual(retry_stages(self.a,self.step),[str(lesson.pk),str(self.step.pk)])
  self.assertEqual(ScriptActivityEvent.objects.get(action='script_restarted').metadata['checkpoint_resource_id'],str(earlier.pk))
  row.refresh_from_db()
  self.assertEqual(row.state,'available')
  self.assertEqual(self.activity(self.step,action='quiz_start',attempt_id=str(uuid.uuid4())).status_code,403)
  payload=self.c.get('/api/scripts/').data[0]
  self.assertTrue(payload['review_retry'])
  self.assertEqual(next(r for r in payload['resources'] if r['id']==str(lesson.pk))['state'],'available')
  self.assertEqual(self.activity(lesson,action='skip',confirmed=True).status_code,200)
  self.assertEqual(self.activity(lesson,action='open').status_code,200)
  self.assertEqual(self.activity(self.later,action='open').status_code,409)
  attempt=str(uuid.uuid4())
  self.assertEqual(self.activity(self.step,action='quiz_start',attempt_id=attempt).status_code,200)
  self.assertEqual(self.activity(self.step,action='quiz_submit',attempt_id=attempt,answers=[0]).status_code,200)
  self.a.refresh_from_db()
  self.assertFalse(pending(self.a))
  self.assertEqual(retry_stages(self.a,self.step),[])
  self.frontier.refresh_from_db()
  self.assertEqual((self.frontier.state,self.frontier.position_seconds),('in_progress',13))
  self.assertEqual(QuizAttempt.objects.filter(assignment=self.a,finished_at__isnull=False).count(),2)

 def test_recovery_command_reopens_legacy_stalled_review_once(self):
  from django.core.management import call_command
  from .models import ScriptActivityEvent
  self.revise_test()
  lesson=ScriptResource.objects.create(script=self.s,title='Earlier lesson',kind='text',ordering=0)
  self.step.ordering=1
  self.step.save(update_fields=['ordering'])
  row=ScriptResourceProgress.objects.create(assignment=self.a,resource=lesson,state='completed')
  ScriptActivityEvent.objects.create(assignment=self.a,resource=self.step,action='script_restarted',metadata={'update_review':True})
  call_command('recover_quiz_review_retries')
  call_command('recover_quiz_review_retries')
  row.refresh_from_db()
  self.assertEqual(row.state,'available')
  self.assertEqual(self.a.activity_events.filter(action='script_retry_recovered').count(),1)
