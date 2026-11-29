import io
from datetime import timedelta

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from unittest.mock import patch

from . import test_quiz_termination as base
from .models import QuizAttempt, ScriptPenalty


class QuizResumeTests(TestCase):
    setUp = base.TimedQuizFlowTests.setUp
    action = base.TimedQuizFlowTests.action
    start = base.TimedQuizFlowTests.start

    def prepare(self, duration=900):
        self.script.learning_policy = {'allow_exam_resume': True}
        self.script.save()
        self.quiz.quiz *= 3
        self.quiz.quiz_time_limit_seconds = duration
        self.quiz.save()
        return self.start()

    def at(self, when, action, **data):
        with patch('learning.quiz_flow.timezone.now', return_value=when):
            return self.action(action, **data).data

    def test_worker_pause_keeps_saved_answers_and_position_then_finishes_once(self):
        key = self.prepare()
        started = QuizAttempt.objects.get(pk=key).started_at
        away = started + timedelta(seconds=60)
        self.at(away, 'quiz_away', attempt_id=key, answers=[1, 1, None],
                answer_revision=4, question_index=2)
        returning = away + timedelta(hours=2)
        with patch('learning.quiz_flow.timezone.now', return_value=returning):
            call_command('expire_quiz_attempts', stdout=io.StringIO())
        paused = self.at(returning, 'quiz_status')['attempt']
        self.assertEqual(paused['resume_seconds'], 840)
        self.assertEqual(paused['question_index'], 2)
        self.assertEqual(paused['answers'], [1, 1, None])
        self.assertIsNone(paused['finished_at'])
        self.assertIsNone(paused['score'])
        self.assertEqual(self.at(returning, 'quiz_submit', attempt_id=key, answers=[1, 1, 1])['attempt'], paused)
        self.assertFalse(ScriptPenalty.objects.exists())
        self.progress.refresh_from_db()
        self.assertEqual(self.progress.failed_attempts, 0)
        resumed = self.at(returning, 'quiz_resume', attempt_id=key, visible=True)['attempt']
        self.assertEqual(resumed['id'], key)
        self.assertEqual(resumed['expires_at'], returning + timedelta(seconds=840))
        self.assertEqual(resumed['resume_version'], 1)
        self.assertEqual(self.at(returning, 'quiz_resume', attempt_id=key, visible=True)['attempt'], resumed)
        self.assertEqual(self.at(returning, 'quiz_away', attempt_id=key)['attempt'], resumed)
        result = self.at(returning + timedelta(seconds=10), 'quiz_submit', attempt_id=key,
                         resume_version=1, answer_revision=5, answers=[1, 1, 1])
        self.assertTrue(result['passed'])
        self.next.refresh_from_db()
        self.assertEqual(self.next.state, 'available')
        self.progress.refresh_from_db()
        # Only the bounded final sample before disconnection plus 10 confirmed seconds after resume.
        self.assertEqual(self.progress.engaged_seconds, 25)

    def test_disconnect_without_close_and_exact_grace(self):
        key = self.prepare()
        seen = QuizAttempt.objects.get(pk=key).last_seen_at
        self.at(seen, 'quiz_position', attempt_id=key, answers=[None] * 3,
                answer_revision=1, question_index=1)
        returning = seen + timedelta(seconds=316)
        paused = self.at(returning, 'quiz_status')['attempt']
        self.assertEqual(paused['resume_seconds'], 900)
        self.assertEqual(paused['question_index'], 1)
        self.assertIsNone(self.at(returning, 'quiz_resume', attempt_id=key, visible=False)['questions'])

    def test_actual_expiration_before_grace_still_grades(self):
        key = self.prepare(duration=60)
        expires = QuizAttempt.objects.get(pk=key).expires_at
        result = self.at(expires, 'quiz_status')
        self.assertEqual(result['attempt']['reason'], 'timeout')
        self.assertIsNone(result['attempt']['resume_seconds'])
