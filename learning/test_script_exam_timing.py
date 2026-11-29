from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Script,ScriptResource,ScriptAssignment,ScriptResourceProgress,QuizAttempt
from .script_policy import exam_seconds
import uuid

class ScriptExamTimingTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear();self.addCleanup(cache.clear)
        self.admin=get_user_model().objects.create_superuser(username='timing-admin',password=None)
        self.user=get_user_model().objects.create_user(username='timing-user')
        self.script=Script.objects.create(title='Timing')
        self.exam=ScriptResource.objects.create(script=self.script,title='Exam',kind='test',quiz_time_limit_seconds=1800,quiz=[{'question':'Q','options':['A','B'],'answer_index':0}])
        self.a=ScriptAssignment.objects.create(script=self.script,user=self.user,acknowledged_at=timezone.now())
        self.p=ScriptResourceProgress.objects.create(assignment=self.a,resource=self.exam,state='available',engaged_seconds=32)
        self.c=APIClient();self.c.force_authenticate(self.admin)
        self.url=f'/api/admin/scripts/{self.script.pk}/'
    def change(self,**policy):
        response=self.c.patch(self.url,{'learning_policy':policy},format='json')
        self.assertEqual(response.status_code,200,response.data)
        self.script.refresh_from_db();self.a.refresh_from_db();self.exam.refresh_from_db()
    def test_increase_decrease_fixed_and_individual_precedence(self):
        self.change(exam_time_percent=20);self.assertEqual(exam_seconds(self.a,self.exam),2160)
        self.change(exam_time_percent=-20);self.assertEqual(exam_seconds(self.a,self.exam),1440)
        self.change(exam_fixed_minutes=15);self.assertEqual(exam_seconds(self.a,self.exam),900)
        self.change(exam_minutes={str(self.exam.pk):45});self.assertEqual(exam_seconds(self.a,self.exam),2700)
        self.a.learning_overrides={'extra_time_percent':20};self.a.save()
        self.assertEqual(exam_seconds(self.a,self.exam),3240)
        self.a.learning_overrides={'extra_time_percent':20,'exam_minutes':{str(self.exam.pk):10}};self.a.save()
        self.assertEqual(exam_seconds(self.a,self.exam),600)
        self.p.refresh_from_db();self.assertEqual(self.p.engaged_seconds,32)
        self.assertEqual(self.a.outcome,'active')
    def test_active_attempt_deadline_immutable_and_future_attempt_uses_policy(self):
        self.change(exam_time_percent=-20)
        self.c.force_authenticate(self.user)
        response=self.c.post(f'/api/scripts/{self.a.pk}/resources/{self.exam.pk}/activity/',{'action':'quiz_start','attempt_id':str(uuid.uuid4())},format='json')
        self.assertEqual(response.status_code,200,response.data)
        attempt=QuizAttempt.objects.get();deadline=attempt.expires_at
        self.assertEqual((deadline-attempt.started_at).total_seconds(),1440)
        self.c.force_authenticate(self.admin);self.change(exam_fixed_minutes=60)
        attempt.refresh_from_db();self.assertEqual(attempt.expires_at,deadline)
        self.assertEqual(exam_seconds(self.a,self.exam),3600)
    def test_invalid_and_cross_script_values_rejected(self):
        other=ScriptResource.objects.create(script=Script.objects.create(title='Other'),title='Other',kind='test')
        for policy in [{'exam_time_percent':-91},{'exam_time_percent':301},{'exam_fixed_minutes':0},{'exam_fixed_minutes':721},{'exam_minutes':{'invalid':10}},{'exam_minutes':{str(other.pk):10}}]:
            response=self.c.patch(self.url,{'learning_policy':policy},format='json')
            self.assertEqual(response.status_code,400,policy)
        self.script.refresh_from_db();self.assertEqual(self.script.learning_policy,{})
    def test_floor_and_restore_default(self):
        self.exam.quiz_time_limit_seconds=60;self.exam.save()
        self.change(exam_time_percent=-90);self.assertEqual(exam_seconds(self.a,self.exam),60)
        self.change(exam_time_percent=0,exam_fixed_minutes=None,exam_minutes={})
        self.assertEqual(exam_seconds(self.a,self.exam),60)
    def test_cloned_script_remaps_exam_duration(self):
        self.change(exam_minutes={str(self.exam.pk):45})
        response=self.c.post(f'/api/admin/scripts/{self.script.pk}/clone/',{},format='json')
        self.assertEqual(response.status_code,201,response.data)
        copy=Script.objects.get(pk=response.data['id']);exam=copy.resources.get(kind='test')
        self.assertEqual(copy.learning_policy['exam_minutes'],{str(exam.pk):45})
        self.assertEqual(exam_seconds(None,exam),2700)
