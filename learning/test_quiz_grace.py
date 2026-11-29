import io
from datetime import timedelta
from unittest.mock import patch
from django.test import TestCase
from django.core.management import call_command
from django.utils import timezone
from . import test_quiz_termination as base
from .models import QuizAttempt,ScriptPenalty,ScriptActivityEvent
from .quiz_flow import grade

class QuizGraceTests(TestCase):
 setUp=base.TimedQuizFlowTests.setUp
 action=base.TimedQuizFlowTests.action
 start=base.TimedQuizFlowTests.start
 def prepare(self,answers=[1]):
  self.quiz.quiz_time_limit_seconds=900;self.quiz.save();key=self.start();self.action('answer',attempt_id=key,answers=answers);return key
 def at(self,when,action,**data):
  with patch('learning.quiz_flow.timezone.now',return_value=when):return self.action(action,**data)
 def test_return_at_exact_five_minutes_resumes_without_penalty(self):
  key=self.prepare();t=timezone.now();self.at(t,'quiz_away',attempt_id=key)
  r=self.at(t+timedelta(seconds=300),'quiz_presence',attempt_id=key)
  self.assertIsNone(r.data['attempt']['finished_at']);self.assertIsNone(r.data['attempt']['away_since']);self.assertEqual(r.data['attempt']['answers'],[1]);self.assertFalse(ScriptPenalty.objects.exists())
 def test_repeated_hidden_events_do_not_extend_grace(self):
  key=self.prepare();t=timezone.now();self.at(t,'quiz_away',attempt_id=key);self.at(t+timedelta(seconds=240),'close',attempt_id=key)
  r=self.at(t+timedelta(seconds=301),'quiz_presence',attempt_id=key)
  self.assertEqual(r.data['attempt']['reason'],'absence');self.assertTrue(r.data['passed']);self.assertEqual(r.data['score'],100);self.assertEqual(r.data['attempt']['penalty_tomans'],0)
  self.next.refresh_from_db();self.assertEqual(self.next.state,'available')
 def test_worker_finalizes_absent_user_and_persists_result_for_user_admin(self):
  self.script.is_published=True;self.script.save();key=self.prepare([0]);t=timezone.now();self.at(t,'quiz_away',attempt_id=key)
  self.assertEqual(ScriptActivityEvent.objects.get(action='quiz_away').metadata['grace_seconds'],300)
  with patch('learning.quiz_flow.timezone.now',return_value=t+timedelta(seconds=300)):call_command('expire_quiz_attempts',stdout=io.StringIO())
  self.assertIsNone(QuizAttempt.objects.get(pk=key).finished_at)
  with patch('learning.quiz_flow.timezone.now',return_value=t+timedelta(seconds=301)):call_command('expire_quiz_attempts',stdout=io.StringIO())
  a=QuizAttempt.objects.get(pk=key);self.assertEqual(a.reason,'absence');self.assertFalse(a.passed);self.assertIsNone(a.penalty_id)
  self.assertEqual(ScriptActivityEvent.objects.get(action='quiz_absence').metadata['grace_seconds'],300)
  from .models import Notification
  self.assertFalse(Notification.objects.filter(user=self.user,kind='fine_recorded').exists())
  result=self.client.get('/api/scripts/').data[0]['latest_quiz_result'];self.assertEqual(result['reason'],'absence');self.assertEqual(result['score'],0)
  self.client.force_authenticate(self.admin);r=self.client.get(f'/api/admin/users/{self.user.pk}/profile/');self.assertEqual(r.data['quiz_attempts'][0]['reason'],'absence');self.assertEqual(r.data['quiz_attempts'][0]['penalty_tomans'],0)
 def test_repeat_failure_and_absence_charge_only_once(self):
  self.progress.failed_attempts=1;self.progress.save();key=self.prepare([0]);t=timezone.now();self.at(t,'quiz_away',attempt_id=key)
  for _ in range(3):self.at(t+timedelta(seconds=301),'quiz_submit',attempt_id=key,answers=[1])
  self.assertEqual(ScriptPenalty.objects.count(),0);a=QuizAttempt.objects.get(pk=key);self.assertEqual(a.answers,[0]);self.assertEqual(a.failure_number,2)
 def test_crash_without_leave_event_has_conservative_heartbeat_grace(self):
  key=self.prepare();a=QuizAttempt.objects.get(pk=key)
  r=self.at(a.last_seen_at+timedelta(seconds=310),'quiz_presence',attempt_id=key);self.assertIsNone(r.data['attempt']['finished_at'])
  a.refresh_from_db();r=self.at(a.last_seen_at+timedelta(seconds=316),'quiz_status',attempt_id=key);self.assertEqual(r.data['attempt']['reason'],'absence')
 def test_exam_deadline_before_absence_deadline_does_not_charge_absence(self):
  key=self.prepare();a=QuizAttempt.objects.get(pk=key);t=a.expires_at-timedelta(seconds=20);QuizAttempt.objects.filter(pk=key).update(last_seen_at=t);self.at(t,'quiz_away',attempt_id=key)
  r=self.at(a.expires_at+timedelta(seconds=1),'quiz_status',attempt_id=key);self.assertEqual(r.data['attempt']['reason'],'timeout');self.assertTrue(r.data['passed']);self.assertFalse(ScriptPenalty.objects.exists())
 def test_hidden_poll_does_not_reset_absence(self):
  key=self.prepare();t=timezone.now();self.at(t,'quiz_away',attempt_id=key)
  r=self.at(t+timedelta(seconds=240),'quiz_status',attempt_id=key,visible=False);self.assertIsNotNone(r.data['attempt']['away_since'])
  r=self.at(t+timedelta(seconds=301),'quiz_status',attempt_id=key,visible=False);self.assertEqual(r.data['attempt']['reason'],'absence')
 def test_configured_threshold_and_late_answer_integrity(self):
  questions=[{'question':'Q','options':['A','B'],'answer_index':1,'pass_percent':80} for _ in range(4)]
  self.assertFalse(grade(questions,[1,1,1,None])['passed']);self.quiz.quiz=questions;self.quiz.save();key=self.prepare([1,1,1,None]);t=timezone.now();self.at(t,'quiz_away',attempt_id=key)
  r=self.at(t+timedelta(seconds=301),'quiz_submit',attempt_id=key,answers=[1,1,1,1]);self.assertFalse(r.data['passed']);self.assertEqual(r.data['score'],75)
 def test_active_attempt_routes_returning_user_back_to_exam(self):
  self.script.is_published=True;self.script.save();key=self.prepare();r=self.client.get('/api/scripts/').data[0];self.assertEqual(r['active_quiz_resource_id'],str(self.quiz.pk))

 def test_older_answer_request_cannot_overwrite_close_snapshot(self):
  key=self.prepare();self.action('quiz_away',attempt_id=key,answers=[1],answer_revision=3)
  self.action('answer',attempt_id=key,answers=[0],answer_revision=2)
  self.assertEqual(QuizAttempt.objects.get(pk=key).answers,[1])
 def test_visible_presence_prevents_false_disconnect_and_away_does_not_extend_exam(self):
  key=self.prepare();a=QuizAttempt.objects.get(pk=key);deadline=a.expires_at
  for seconds in [40,80,120]:
   r=self.at(a.started_at+timedelta(seconds=seconds),'quiz_presence',attempt_id=key);self.assertIsNone(r.data['attempt']['finished_at'])
  self.assertEqual(QuizAttempt.objects.get(pk=key).expires_at,deadline)

 def test_repeated_absence_is_fined_even_when_passing(self):
  key=self.prepare([0]);t=timezone.now();self.at(t,'quiz_away',attempt_id=key)
  self.at(t+timedelta(seconds=301),'quiz_status',attempt_id=key)
  self.assertFalse(ScriptPenalty.objects.exists())
  self.progress.refresh_from_db();self.progress.state='available';self.progress.save()
  key=self.prepare([1]);t=timezone.now();self.at(t,'quiz_away',attempt_id=key)
  for _ in range(3):r=self.at(t+timedelta(seconds=301),'quiz_status',attempt_id=key)
  self.assertTrue(r.data['passed']);self.assertEqual(r.data['attempt']['penalty_tomans'],500000)
  self.assertEqual(ScriptPenalty.objects.count(),1)
  self.next.refresh_from_db();self.assertEqual(self.next.state,'available')
