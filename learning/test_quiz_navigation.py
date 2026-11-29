import uuid
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Script,ScriptResource,ScriptAssignment,ScriptResourceProgress,QuizAttempt

class QuizNavigationTests(TestCase):
 def test_unanswered_navigation_answer_revision_and_clearing_persist(self):
  from django.core.cache import cache
  cache.clear();self.addCleanup(cache.clear)
  user=get_user_model().objects.create_user(username='navigation-test')
  script=Script.objects.create(title='Quiz')
  quiz=ScriptResource.objects.create(script=script,title='Test',kind='test',quiz=[{'question':'Q','options':['A','B'],'answer_index':0} for _ in range(3)])
  assignment=ScriptAssignment.objects.create(script=script,user=user,acknowledged_at=timezone.now())
  ScriptResourceProgress.objects.create(assignment=assignment,resource=quiz,state='available')
  client=APIClient();client.force_authenticate(user);url=f'/api/scripts/{assignment.pk}/resources/{quiz.pk}/activity/';key=str(uuid.uuid4())
  self.assertEqual(client.post(url,{'action':'quiz_start','attempt_id':key},format='json').status_code,200)
  for revision,answers,index in [(1,[None,None,None],1),(2,[None,0,None],1),(3,[None,0,None],0),(4,[None,None,None],1)]:
   response=client.post(url,{'action':'quiz_position','attempt_id':key,'answer_revision':revision,'answers':answers,'question_index':index},format='json')
   self.assertEqual(response.status_code,200,response.data)
  attempt=QuizAttempt.objects.get(pk=key);self.assertEqual(attempt.answers,[None,None,None]);self.assertEqual(attempt.question_index,1)
  response=client.post(url,{'action':'quiz_submit','attempt_id':key,'answer_revision':5,'answers':[0,None,1]},format='json')
  self.assertEqual(response.status_code,200,response.data)
  self.assertAlmostEqual(response.data['attempt']['score'],22.22,places=2)
  self.assertEqual(response.data['attempt']['unanswered'],1)
