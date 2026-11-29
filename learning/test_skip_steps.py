from django.test import TestCase
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Script,ScriptResource,ScriptAssignment,ScriptResourceProgress,QuizAttempt

class SkipStepTests(TestCase):
 def setUp(self):
  cache.clear();self.addCleanup(cache.clear)
  self.user=get_user_model().objects.create_user(username='+989120009911')
  self.script=Script.objects.create(title='Skip',is_published=True)
  self.assignment=ScriptAssignment.objects.create(user=self.user,script=self.script,acknowledged_at=timezone.now())
  self.client=APIClient();self.client.force_authenticate(self.user)
  self.first=self.row('text',0,'available');self.test=self.row('test',1,'locked');self.last=self.row('text',2,'locked')
 def row(self,kind,ordering,state,parent=None):
  resource=ScriptResource.objects.create(script=self.script,title=kind,kind=kind,ordering=ordering,parent=parent,estimated_seconds=999,text_content='Lesson',quiz=[{'question':'Q','options':['A','B'],'answer_index':0}] if kind=='test' else [],quiz_time_limit_seconds=60 if kind=='test' else 0)
  return ScriptResourceProgress.objects.create(assignment=self.assignment,resource=resource,state=state)
 def post(self,row,**data):
  return self.client.post(f'/api/scripts/{self.assignment.pk}/resources/{row.resource_id}/activity/',data,format='json')
 def test_confirmed_skip_unlocks_assessment_without_fabricating_watch_time(self):
  r=self.post(self.first,action='skip',confirmed=True);self.assertEqual(r.status_code,200,r.data)
  self.first.refresh_from_db();self.test.refresh_from_db();self.last.refresh_from_db()
  self.assertEqual(self.first.state,'completed');self.assertEqual(self.first.engaged_seconds,0);self.assertEqual(self.test.state,'available');self.assertEqual(self.last.state,'locked')
  self.assertEqual(self.assignment.activity_events.filter(action='skip').count(),1)
  self.assertEqual(self.post(self.first,action='skip',confirmed=True).status_code,200)
  self.assertEqual(self.assignment.activity_events.filter(action='skip').count(),1)
  self.assertEqual(self.post(self.first,action='open').status_code,200)
 def test_confirmation_lock_and_assessment_guards(self):
  for data in ({'action':'skip'},{'action':'skip','confirmed':'true'}):self.assertEqual(self.post(self.first,**data).status_code,400)
  self.assertEqual(self.post(self.last,action='skip',confirmed=True).status_code,403)
  self.assertEqual(self.post(self.test,action='skip',confirmed=True).status_code,400)
 def test_collection_skip_completes_children_and_unlocks_next(self):
  self.first.resource.kind='collection';self.first.resource.save()
  a=self.row('video',0,'available',self.first.resource);b=self.row('text',1,'locked',self.first.resource)
  r=self.post(self.first,action='skip',confirmed=True);self.assertEqual(r.status_code,200,r.data)
  for row in (a,b,self.first):row.refresh_from_db();self.assertEqual(row.state,'completed');self.assertEqual(row.engaged_seconds,0)
  self.test.refresh_from_db();self.assertEqual(self.test.state,'available')
 def test_child_skip_advances_only_remaining_child(self):
  self.first.resource.kind='collection';self.first.resource.save()
  a=self.row('text',0,'available',self.first.resource);b=self.row('text',1,'locked',self.first.resource)
  self.assertEqual(self.post(a,action='skip',confirmed=True).status_code,200)
  b.refresh_from_db();self.test.refresh_from_db();self.assertEqual(b.state,'available');self.assertEqual(self.test.state,'locked')
 def test_other_user_cannot_skip(self):
  self.client.force_authenticate(get_user_model().objects.create_user(username='other'))
  self.assertEqual(self.post(self.first,action='skip',confirmed=True).status_code,404)
 def test_active_assessment_prevents_skipping_and_review(self):
  self.post(self.first,action='skip',confirmed=True)
  import uuid
  r=self.post(self.test,action='quiz_start',attempt_id=str(uuid.uuid4()));self.assertEqual(r.status_code,200,r.data)
  self.assertEqual(self.post(self.first,action='skip',confirmed=True).status_code,409)
 def test_collection_cannot_skip_assessment(self):
  self.first.resource.kind='collection';self.first.resource.save()
  self.row('test',0,'available',self.first.resource)
  self.assertEqual(self.post(self.first,action='skip',confirmed=True).status_code,400)
