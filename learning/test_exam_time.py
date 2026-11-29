import uuid
from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient,APIRequestFactory
from rest_framework.request import Request
from .models import Script,ScriptResource,ScriptAssignment,ScriptResourceProgress,QuizAttempt,ScriptActivityEvent,TrainingTimeInterval
from .exam_time import exam_totals,assignment_times
from .training_time import build_time_report

class ExamTimeTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear();self.addCleanup(cache.clear)
        self.user=get_user_model().objects.create_user(username='exam-time-user')
        self.script=Script.objects.create(title='Time')
        self.exam=ScriptResource.objects.create(script=self.script,title='Exam',kind='test',quiz_time_limit_seconds=3600,quiz=[{'question':'Q','options':['A','B'],'answer_index':0}])
        self.a=ScriptAssignment.objects.create(script=self.script,user=self.user,acknowledged_at=timezone.now())
        self.p=ScriptResourceProgress.objects.create(assignment=self.a,resource=self.exam,state='available')
        self.c=APIClient();self.c.force_authenticate(self.user)
        self.url=f'/api/scripts/{self.a.pk}/resources/{self.exam.pk}/activity/'
        self.start=timezone.now().replace(hour=10,minute=0,second=0,microsecond=0)
        self.key=str(uuid.uuid4())
    def action(self,seconds,action,**values):
        with patch('learning.quiz_flow.timezone.now',return_value=self.start+timedelta(seconds=seconds)):
            response=self.c.post(self.url,{'action':action,'attempt_id':self.key,**values},format='json')
        self.assertEqual(response.status_code,200,response.data)
        return response
    def test_live_credit_bounded_idempotent_and_hidden_time_excluded(self):
        self.action(0,'quiz_start')
        self.action(10,'quiz_presence',visible=True)
        self.action(10,'quiz_presence',visible=True)
        self.p.refresh_from_db();self.assertEqual(self.p.engaged_seconds,10)
        self.action(20,'quiz_away')
        self.action(80,'quiz_presence',visible=True)
        self.action(90,'quiz_presence',visible=True)
        self.action(100,'quiz_submit',answers=[0])
        self.p.refresh_from_db();self.assertEqual(self.p.engaged_seconds,40)
        self.assertEqual(self.p.page_seconds,40)
        self.assertEqual(exam_totals(self.a)[self.exam.pk],40)
        self.assertEqual(assignment_times(self.a)['engaged_seconds'],40)
        self.action(100,'quiz_submit',answers=[0])
        self.p.refresh_from_db();self.assertEqual(self.p.engaged_seconds,40)
    def test_report_exams_replace_false_rest_and_match_details(self):
        self.action(0,'quiz_start');self.action(10,'quiz_presence',visible=True);self.action(20,'quiz_submit',answers=[0])
        TrainingTimeInterval.objects.create(assignment=self.a,resource=self.exam,start=self.start,end=self.start+timedelta(seconds=20),state='idle',visible=True,work_seconds=20)
        with patch('learning.training_time.timezone.now',return_value=self.start+timedelta(seconds=30)):
            response=build_time_report(Request(APIRequestFactory().get('/')),self.a)
        self.assertEqual(response.data['summary']['interaction_seconds'],20)
        self.assertEqual(response.data['summary']['page_seconds'],20)
        self.assertEqual(response.data['summary']['break_seconds'],0)
        self.assertEqual(response.data['results'][0]['state'],'exam')
        self.assertEqual(sum(d['interaction_seconds'] for d in response.data['days']),20)
    def test_lost_connection_does_not_credit_the_whole_absence(self):
        self.action(0,'quiz_start');self.action(10,'quiz_presence',visible=True)
        self.action(200,'quiz_presence',visible=True)
        self.p.refresh_from_db();self.assertEqual(self.p.engaged_seconds,25)
    def test_legacy_attempt_excludes_explicit_absence(self):
        attempt=QuizAttempt.objects.create(assignment=self.a,resource=self.exam,started_at=self.start,expires_at=self.start+timedelta(hours=1),last_seen_at=self.start+timedelta(seconds=100),finished_at=self.start+timedelta(seconds=100))
        for seconds,action in [(20,'quiz_away'),(80,'quiz_returned')]:
            event=ScriptActivityEvent.objects.create(assignment=self.a,resource=self.exam,action=action,metadata={'attempt_id':str(attempt.pk)})
            ScriptActivityEvent.objects.filter(pk=event.pk).update(created_at=self.start+timedelta(seconds=seconds))
        self.assertEqual(exam_totals(self.a)[self.exam.pk],40)
    def test_cross_midnight_report_and_end_minute(self):
        from .training_time import ReportInput
        from .iranian_dates import TEHRAN,jalali_string
        data=ReportInput(data={'start':'1405/09/01','end':'1405/09/02','from_time':'23:50','to_time':'00:10'})
        self.assertTrue(data.is_valid(),data.errors)
        self.assertEqual(data.validated_data['end_at'].second,59)
        left=self.start.astimezone(TEHRAN).replace(hour=23,minute=59,second=50)
        attempt=QuizAttempt.objects.create(assignment=self.a,resource=self.exam,started_at=left,expires_at=left+timedelta(hours=1),last_seen_at=left+timedelta(seconds=20),finished_at=left+timedelta(seconds=20))
        request=Request(APIRequestFactory().get('/',{'start':jalali_string(left),'end':jalali_string(left+timedelta(seconds=20))}))
        with patch('learning.training_time.timezone.now',return_value=left+timedelta(seconds=30)):
            result=build_time_report(request,self.a).data
        self.assertEqual(result['summary']['interaction_seconds'],20)
        self.assertEqual(sorted(day['interaction_seconds'] for day in result['days']),[10,10])

    def test_hidden_presence_poll_does_not_earn_interaction(self):
        self.action(0,'quiz_start')
        self.action(10,'quiz_presence',visible=True)
        self.action(20,'quiz_presence',visible=False)
        self.action(30,'quiz_presence',visible=False)
        self.p.refresh_from_db()
        self.assertEqual(self.p.engaged_seconds,10)
