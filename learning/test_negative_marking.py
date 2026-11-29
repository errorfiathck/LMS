import uuid
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Script,ScriptResource,ScriptAssignment,ScriptResourceProgress,QuizAttempt
from .quiz_flow import grade

class NegativeMarkingTests(TestCase):
 def setUp(self):
  cache.clear();self.addCleanup(cache.clear)
  User=get_user_model();self.admin=User.objects.create_superuser(username='mark-admin',password=None);self.user=User.objects.create_user(username='mark-user')
  self.script=Script.objects.create(title='Marking')
  self.questions=[{'question':'Q','options':['A','B'],'answer_index':0} for _ in range(4)]
  self.exam=ScriptResource.objects.create(script=self.script,title='Exam',kind='test',quiz=self.questions)
  self.a=ScriptAssignment.objects.create(script=self.script,user=self.user,acknowledged_at=timezone.now())
  ScriptResourceProgress.objects.create(assignment=self.a,resource=self.exam,state='available')
  self.c=APIClient();self.c.force_authenticate(self.user);self.url=f'/api/scripts/{self.a.pk}/resources/{self.exam.pk}/activity/'
 def test_scoring_default_disabled_custom_and_unanswered(self):
  self.assertEqual(grade(self.questions,[0,0,0,1])['score'],66.67)
  self.assertEqual(grade(self.questions,[0,0,0,1],{'negative_marking':False})['score'],75)
  self.assertEqual(grade(self.questions,[0,0,0,1],{'negative_errors':2,'negative_deduction':1})['score'],62.5)
  self.assertEqual(grade(self.questions,[0,0,0,None],{'negative_errors':1,'negative_deduction':10})['score'],75)
  self.assertEqual(grade(self.questions,[1]*4,{'negative_errors':1,'negative_deduction':100})['score'],0)
 def test_attempt_snapshots_rule_despite_later_script_and_user_changes(self):
  self.script.learning_policy={'negative_errors':2,'negative_deduction':1};self.script.save()
  self.a.learning_overrides={'policy':{'negative_marking':False}};self.a.save()
  key=str(uuid.uuid4());response=self.c.post(self.url,{'action':'quiz_start','attempt_id':key},format='json')
  self.assertEqual(response.status_code,200,response.data);self.assertFalse(response.data['marking']['negative_marking'])
  self.assertNotIn('_marking',response.data['questions'][0])
  self.script.learning_policy={'negative_marking':True,'negative_errors':1,'negative_deduction':3};self.script.save()
  self.a.learning_overrides={};self.a.save()
  response=self.c.post(self.url,{'action':'quiz_submit','attempt_id':key,'answer_revision':1,'answers':[0,0,0,1]},format='json')
  self.assertEqual(response.data['attempt']['score'],75)
  self.assertFalse(response.data['attempt']['marking']['negative_marking'])
  attempt=QuizAttempt.objects.get(pk=key);self.assertEqual(attempt.score,75)
 def test_script_and_individual_setting_validation(self):
  self.c.force_authenticate(self.admin)
  url=f'/api/admin/scripts/{self.script.pk}/'
  result=self.c.patch(url,{'learning_policy':{'negative_marking':False,'negative_errors':4,'negative_deduction':2}},format='json')
  self.assertEqual(result.status_code,200,result.data)
  personal=f'/api/admin/scripts/{self.script.pk}/members/{self.user.pk}/settings/'
  result=self.c.patch(personal,{'revision':0,'policy':{'negative_marking':True,'negative_errors':5,'negative_deduction':1}},format='json')
  self.assertEqual(result.status_code,200,result.data);self.assertEqual(result.data['effective']['negative_errors'],5)
  for values in [{'negative_errors':0},{'negative_errors':101},{'negative_deduction':0},{'negative_deduction':101}]:
   self.assertEqual(self.c.patch(url,{'learning_policy':values},format='json').status_code,400)
   self.assertEqual(self.c.patch(personal,{'revision':1,'policy':values},format='json').status_code,400)
