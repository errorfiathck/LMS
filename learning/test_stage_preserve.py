import uuid
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Script,ScriptResource,ScriptAssignment,ScriptResourceProgress,DirectMessage,QuizAttempt
from .script_updates import pending,revision
class StagePreserveTests(TestCase):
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
  self.c.force_authenticate(self.admin);return self.c.patch(f'/api/admin/script-resources/{self.step.pk}/',data,format='json',secure=True)
 def activity(self,resource,**data):
  self.c.force_authenticate(self.user);return self.c.post(f'/api/scripts/{self.a.pk}/resources/{resource.pk}/activity/',{'content_revision':revision(resource),**data},format='json',secure=True)

 def test_preserve_progress_does_not_create_or_defer_review(self):
  now=timezone.now()
  self.step.kind='test'
  self.step.quiz=[{'question':'Old','options':['yes','no'],'answer_index':0,'pass_percent':75}]
  self.step.save()
  self.p.quiz_score=80
  self.p.save()
  attempt=QuizAttempt.objects.create(assignment=self.a,resource=self.later,started_at=now,expires_at=now)
  response=self.edit(quiz=[{'question':'New','options':['yes','no'],'answer_index':0,'pass_percent':95}],preserve_progress=True)
  self.assertEqual(response.status_code,200,response.data)
  self.a.refresh_from_db()
  self.p.refresh_from_db()
  self.frontier.refresh_from_db()
  self.assertEqual(pending(self.a),[])
  self.assertFalse(self.a.result_snapshot.get('deferred_reviews'))
  self.assertEqual((self.p.state,self.p.quiz_score),('completed',80))
  self.assertEqual((self.frontier.state,self.frontier.position_seconds),('in_progress',13))
  self.assertFalse(DirectMessage.objects.exists())
  attempt.delete()
  self.assertEqual(self.activity(self.later,action='open').status_code,200)
  from .quiz_flow import reset_training
  checkpoint=reset_training(self.a,self.later)
  self.assertEqual(checkpoint['checkpoint_resource_id'],str(self.step.pk))

 def test_preserve_progress_keeps_existing_review(self):
  self.assertEqual(self.edit(text_content='Requires review').status_code,200)
  self.assertEqual(self.edit(text_content='Clarification',preserve_progress=True).status_code,200)
  self.a.refresh_from_db()
  self.assertEqual(pending(self.a),[str(self.step.pk)])
  self.assertEqual(DirectMessage.objects.count(),1)
