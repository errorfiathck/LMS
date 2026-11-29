from datetime import timedelta
from io import StringIO
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from django.core.management import call_command
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory
from .models import Script,ScriptResource,ScriptAssignment,ScriptResourceProgress,QuizAttempt,TrainingTimeInterval,AuditLog
from .training_time import build_time_report,totals
from .management.commands.reconcile_training_times import repair

class TimeReconciliationTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_user(username='reconcile-time')
        self.script=Script.objects.create(title='Time')
        self.a=ScriptAssignment.objects.create(script=self.script,user=self.user)
        self.audio=ScriptResource.objects.create(script=self.script,title='Audio',kind='audio')
        self.exam=ScriptResource.objects.create(script=self.script,title='Exam',kind='test')
        self.p=ScriptResourceProgress.objects.create(assignment=self.a,resource=self.audio,state='completed',engaged_seconds=90,page_seconds=30)
        self.q=ScriptResourceProgress.objects.create(assignment=self.a,resource=self.exam,state='completed',quiz_score=85,quiz_answers=[1],engaged_seconds=0,page_seconds=0)
        self.now=timezone.now()
        self.attempt=QuizAttempt.objects.create(assignment=self.a,resource=self.exam,started_at=self.now-timedelta(seconds=60),last_seen_at=self.now,expires_at=self.now+timedelta(minutes=10),finished_at=self.now,score=85,passed=True,answers=[1])
    def test_dry_run_apply_idempotence_and_scores_preserved(self):
        self.assertEqual(repair(self.a.pk,self.script.pk),(2,False))
        self.p.refresh_from_db();self.assertEqual(self.p.page_seconds,30)
        self.assertEqual(repair(self.a.pk,self.script.pk,True),(2,False))
        self.p.refresh_from_db();self.q.refresh_from_db();self.attempt.refresh_from_db()
        self.assertEqual(self.p.page_seconds,90)
        self.assertEqual((self.q.engaged_seconds,self.q.page_seconds),(60,60))
        self.assertEqual((self.q.quiz_score,self.q.quiz_answers,self.q.state),(85,[1],'completed'))
        self.assertEqual((self.attempt.score,self.attempt.answers,self.attempt.passed),(85,[1],True))
        self.assertEqual(repair(self.a.pk,self.script.pk,True),(0,False))
        self.assertEqual(AuditLog.objects.filter(action='training_times_reconciled').count(),1)
    def test_active_exam_not_reconstructed_into_saved_progress(self):
        self.attempt.finished_at=None;self.attempt.save()
        repair(self.a.pk,self.script.pk,True)
        self.q.refresh_from_db();self.assertEqual(self.q.engaged_seconds,0)
    def test_background_playback_counts_as_page_presence_without_rest(self):
        TrainingTimeInterval.objects.create(assignment=self.a,resource=self.audio,start=self.now-timedelta(seconds=20),end=self.now,state='background_audio',visible=False,work_seconds=20)
        with patch('learning.training_time.timezone.now',return_value=self.now):
            report=build_time_report(Request(APIRequestFactory().get('/')),self.a).data
            live=totals(self.a,self.now)
        self.assertEqual(report['summary']['interaction_seconds'],80)
        self.assertEqual(report['summary']['page_seconds'],80)
        self.assertEqual(report['summary']['break_seconds'],0)
        self.assertGreaterEqual(live['page_seconds'],live['interaction_seconds'])
        self.assertGreaterEqual(live['total_page_seconds'],live['total_interaction_seconds'])
