import uuid
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.core.cache import cache
from rest_framework.test import APIClient
from .models import Script,ScriptResource,ScriptAssignment,ScriptResourceProgress,QuizAttempt
from .quiz_flow import reset_training

class QuizCheckpointTests(TestCase):
 def setUp(self):
  cache.clear();self.addCleanup(cache.clear)
  self.user=get_user_model().objects.create_user(username='+989120001234')
  self.script=Script.objects.create(title='Checkpoints')
  self.assignment=ScriptAssignment.objects.create(script=self.script,user=self.user,acknowledged_at=timezone.now())
  self.intro=self.row('Introduction','text',0,'completed')
  self.passed=self.row('Passed assessment','test',1,'completed',score=100)
  self.collection=self.row('Session 1','collection',2,'completed')
  self.child=self.row('Session 1 video','text',0,'completed',parent=self.collection.resource)
  self.failed=self.row('Session 1 assessment','test',3,'available')
  self.future=self.row('Future assessment','test',4,'locked')
 def row(self,title,kind,ordering,state,score=None,parent=None):
  r=ScriptResource.objects.create(script=self.script,title=title,kind=kind,ordering=ordering,parent=parent,text_content='Read',quiz=[{'question':'Q','options':['No','Yes'],'answer_index':1}] if kind=='test' else [],quiz_time_limit_seconds=60 if kind=='test' else 0)
  return ScriptResourceProgress.objects.create(assignment=self.assignment,resource=r,state=state,quiz_score=score,engaged_seconds=40,page_seconds=50,position_seconds=25,completed_at=timezone.now() if state=='completed' else None)
 def test_last_pass_preserves_prefix_and_reopens_collection_and_first_child(self):
  before=ScriptResourceProgress.objects.filter(pk__in=[self.intro.pk,self.passed.pk]).values().order_by('pk');before=list(before)
  result=reset_training(self.assignment,self.failed.resource)
  self.assertEqual(result['checkpoint_resource_id'],str(self.passed.resource_id))
  self.assertEqual(list(ScriptResourceProgress.objects.filter(pk__in=[self.intro.pk,self.passed.pk]).values().order_by('pk')),before)
  self.collection.refresh_from_db();self.child.refresh_from_db();self.failed.refresh_from_db();self.future.refresh_from_db()
  self.assertEqual(self.collection.state,'available');self.assertEqual(self.child.state,'available');self.assertEqual(self.child.engaged_seconds,0)
  self.assertEqual(self.failed.state,'locked');self.assertEqual(self.future.state,'locked')
 def test_first_assessment_failure_restarts_beginning(self):
  result=reset_training(self.assignment,self.passed.resource)
  self.intro.refresh_from_db();self.passed.refresh_from_db()
  self.assertIsNone(result['checkpoint_resource_id']);self.assertEqual(self.intro.state,'available');self.assertEqual(self.intro.engaged_seconds,0);self.assertEqual(self.passed.state,'locked')
 def test_pass_after_failed_assessment_cannot_be_checkpoint(self):
  self.future.state='completed';self.future.quiz_score=100;self.future.save()
  result=reset_training(self.assignment,self.failed.resource)
  self.assertEqual(result['checkpoint_resource_id'],str(self.passed.resource_id))
  self.future.refresh_from_db();self.assertEqual(self.future.state,'locked')
 def test_api_failure_retains_success_and_attempt_history(self):
  c=APIClient();c.force_authenticate(self.user)
  url=f'/api/scripts/{self.assignment.pk}/resources/{self.failed.resource_id}/activity/'
  start=c.post(url,{'action':'quiz_start','attempt_id':str(uuid.uuid4())},format='json');self.assertEqual(start.status_code,200,start.data)
  response=c.post(url,{'action':'quiz_submit','attempt_id':start.data['attempt']['id'],'answers':[0]},format='json');self.assertEqual(response.status_code,200,response.data)
  self.assertTrue(response.data['restart_required']);self.passed.refresh_from_db();self.assertEqual(self.passed.state,'completed');self.assertEqual(self.passed.quiz_score,100)
  self.assertEqual(QuizAttempt.objects.filter(assignment=self.assignment,finished_at__isnull=False,passed=False).count(),1)
  self.assertEqual(self.assignment.activity_events.get(action='script_restarted').metadata['checkpoint_resource_id'],str(self.passed.resource_id))
 def test_adjacent_assessments_allow_immediate_new_attempt_after_failure(self):
  self.collection.resource.delete()
  c=APIClient();c.force_authenticate(self.user)
  url=f'/api/scripts/{self.assignment.pk}/resources/{self.failed.resource_id}/activity/'
  r=c.post(url,{'action':'quiz_start','attempt_id':str(uuid.uuid4())},format='json');self.assertEqual(r.status_code,200,r.data)
  self.assertEqual(c.post(url,{'action':'quiz_submit','attempt_id':r.data['attempt']['id'],'answers':[0]},format='json').status_code,200)
  self.failed.refresh_from_db();self.assertEqual(self.failed.state,'available')
  retry=c.post(url,{'action':'quiz_start','attempt_id':str(uuid.uuid4())},format='json');self.assertEqual(retry.status_code,200,retry.data)
  self.assertNotEqual(retry.data['attempt']['id'],r.data['attempt']['id'])
 def test_latest_of_multiple_passed_assessments_is_used(self):
  self.failed.state='completed';self.failed.quiz_score=100;self.failed.save()
  result=reset_training(self.assignment,self.future.resource)
  self.assertEqual(result['checkpoint_resource_id'],str(self.failed.resource_id))
  self.failed.refresh_from_db();self.collection.refresh_from_db();self.assertEqual(self.failed.state,'completed');self.assertEqual(self.collection.state,'completed')
