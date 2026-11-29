"""Timed quiz policy replaces the former two-failures terminal assignment policy."""
import io
import uuid
from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Script,ScriptResource,ScriptAssignment,ScriptResourceProgress,ScriptActivityEvent,ScriptPenalty,QuizAttempt
from .personnel_models import PersonnelRecord
from .quiz_flow import grade

class TimedQuizFlowTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear();self.addCleanup(cache.clear)
        users=get_user_model();self.user=users.objects.create_user(username='timed-user');self.other=users.objects.create_user(username='timed-other');self.admin=users.objects.create_superuser(username='timed-admin',password=None)
        self.script=Script.objects.create(title='Timed course')
        self.first=ScriptResource.objects.create(script=self.script,title='Training',kind='text',text_content='Read',estimated_seconds=0)
        self.quiz=ScriptResource.objects.create(script=self.script,title='Quiz',kind='test',ordering=1,quiz_time_limit_seconds=60,quiz=[{'question':'Choose','options':['Wrong','Right'],'answer_index':1}])
        self.later=ScriptResource.objects.create(script=self.script,title='Next stage',kind='text',text_content='Next',ordering=2,estimated_seconds=0)
        self.assignment=ScriptAssignment.objects.create(script=self.script,user=self.user,acknowledged_at=timezone.now())
        self.pfirst=ScriptResourceProgress.objects.create(assignment=self.assignment,resource=self.first,state='completed',engaged_seconds=100)
        self.progress=ScriptResourceProgress.objects.create(assignment=self.assignment,resource=self.quiz,state='available')
        self.next=ScriptResourceProgress.objects.create(assignment=self.assignment,resource=self.later,state='locked')
        self.client=APIClient();self.client.force_authenticate(self.user)
        self.url=f'/api/scripts/{self.assignment.pk}/resources/{self.quiz.pk}/activity/'
    def action(self,action,**data):return self.client.post(self.url,{'action':action,**data},format='json')
    def start(self,key=None):
        response=self.action('quiz_start',attempt_id=key or str(uuid.uuid4()));self.assertEqual(response.status_code,200,response.data);return response.data['attempt']['id']
    def submit(self,answer=0,key=None):return self.action('quiz_submit',attempt_id=key or self.start(),answers=[answer])
    def redo(self):
        url=f'/api/scripts/{self.assignment.pk}/resources/{self.first.pk}/activity/'
        response=self.client.post(url,{'action':'complete'},format='json');self.assertEqual(response.status_code,200,response.data)
    def test_rules_gate_and_explicit_start_with_persistent_deadline(self):
        response=self.action('quiz_status');self.assertIsNone(response.data['attempt']);self.assertFalse(QuizAttempt.objects.exists())
        self.assertEqual(self.action('quiz_submit',answers=[1]).status_code,409)
        self.assignment.acknowledged_at=None;self.assignment.save()
        self.assertEqual(self.action('quiz_start',attempt_id=str(uuid.uuid4())).status_code,400)
        self.assignment.acknowledged_at=timezone.now();self.assignment.save()
        key=self.start();a=QuizAttempt.objects.get(pk=key)
        self.assertEqual((a.expires_at-a.started_at).total_seconds(),60)
        replay=self.action('quiz_start',attempt_id=key);self.assertEqual(replay.data['attempt']['expires_at'],a.expires_at)
        self.assertEqual(QuizAttempt.objects.count(),1)
        status=self.action('quiz_status');self.assertEqual(status.data['attempt']['id'],key)
        self.assertNotIn('questions',status.data['attempt']);self.assertEqual(status.data['pass_percent'],75)
    def test_failure_restarts_training_and_relocks_all_later_stages(self):
        response=self.submit();self.assertFalse(response.data['passed']);self.assertTrue(response.data['restart_required']);self.assertFalse(response.data['script_ended'])
        self.pfirst.refresh_from_db();self.progress.refresh_from_db();self.assignment.refresh_from_db()
        self.assertEqual(self.pfirst.state,'available');self.assertEqual(self.pfirst.engaged_seconds,0);self.assertEqual(self.progress.state,'locked');self.assertEqual(self.progress.failed_attempts,1)
        self.assertEqual(self.assignment.outcome,'active');self.assertIsNone(self.assignment.ended_at)
        self.assertEqual(self.action('quiz_start',attempt_id=str(uuid.uuid4())).status_code,403)
        self.assertEqual(QuizAttempt.objects.get().resource_snapshot[0]['engaged_seconds'],100)
        self.redo();self.assertTrue(self.submit(1).data['passed'])
    def test_every_failure_from_second_gets_distinct_penalty_and_profile_history(self):
        self.submit()
        self.assertEqual(ScriptPenalty.objects.count(),0)
        for failure in (2,3,4):
            self.redo();reply=self.submit();self.assertEqual(reply.data['attempt']['failure_number'],failure);self.assertEqual(reply.data['attempt']['penalty_tomans'],500000)
        self.assertEqual(ScriptPenalty.objects.count(),3);self.assertEqual(PersonnelRecord.objects.filter(source='learning_penalty').count(),3)
        self.client.force_authenticate(self.admin);profile=self.client.get(f'/api/admin/users/{self.user.pk}/profile/').data
        self.assertEqual(len(profile['quiz_attempts']),4);self.assertEqual(profile['summary']['penalty_tomans'],1500000)
        self.assertEqual(len(profile['scripts'][0]['result_snapshot']['attempts']),4)
    def test_closed_attempt_replay_does_not_charge_twice_or_overwrite_answers(self):
        self.submit();self.redo();key=self.start();self.submit(key=key)
        events=ScriptActivityEvent.objects.count()
        for _ in range(3):
            result=self.submit(answer=1,key=key);self.assertFalse(result.data['passed']);self.assertEqual(result.data['attempt']['answers'],[0])
        self.assertEqual(ScriptPenalty.objects.count(),1);self.assertEqual(ScriptActivityEvent.objects.count(),events)

    def test_failures_and_penalties_are_counted_separately_for_each_exam(self):
        self.later.kind = 'test'
        self.later.quiz = self.quiz.quiz
        self.later.save(update_fields=['kind', 'quiz'])
        self.assertEqual(self.submit().data['attempt']['penalty_tomans'], 0)
        self.redo()
        self.assertEqual(self.submit().data['attempt']['penalty_tomans'], 500000)
        self.redo()
        self.assertTrue(self.submit(1).data['passed'])
        self.url = f'/api/scripts/{self.assignment.pk}/resources/{self.later.pk}/activity/'
        for failure, penalty in [(1, 0), (2, 500000), (3, 500000)]:
            response = self.submit()
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data['attempt']['failure_number'], failure)
            self.assertEqual(response.data['attempt']['penalty_tomans'], penalty)
        self.assertEqual(ScriptPenalty.objects.filter(resource=self.quiz).count(), 1)
        self.assertEqual(ScriptPenalty.objects.filter(resource=self.later).count(), 2)
    def test_passing_unlocks_next_or_completes_script_and_keeps_attempts(self):
        self.submit();self.redo();response=self.submit(1);self.assertTrue(response.data['passed']);self.assertFalse(response.data['script_ended']);self.next.refresh_from_db();self.assertEqual(self.next.state,'available')
        self.client.post(f'/api/scripts/{self.assignment.pk}/resources/{self.later.pk}/activity/',{'action':'complete'},format='json')
        self.assignment.refresh_from_db();self.assertEqual(self.assignment.outcome,'completed');self.assertEqual(len(self.assignment.result_snapshot['attempts']),2)
    def test_last_quiz_pass_finishes_script(self):
        self.next.delete();self.later.delete();response=self.submit(1);self.assertTrue(response.data['script_ended']);self.assertEqual(response.data['outcome'],'completed')
    def test_saved_answers_are_used_at_deadline_and_unanswered_do_not_count_wrong(self):
        self.quiz.quiz=[{'question':str(i),'options':['A','B'],'answer_index':1} for i in range(4)];self.quiz.save();key=self.start()
        self.assertEqual(self.action('answer',attempt_id=key,answers=[1,1,1,None]).status_code,200)
        a=QuizAttempt.objects.get(pk=key)
        with patch('learning.quiz_flow.timezone.now',return_value=a.expires_at+timedelta(seconds=1)):
            response=self.action('quiz_submit',attempt_id=key,answers=[0,0,0,0])
        self.assertEqual(response.data['score'],75);self.assertTrue(response.data['passed']);self.assertEqual(response.data['attempt']['reason'],'timeout');self.assertEqual(response.data['attempt']['answers'],[1,1,1,None])
    def test_timeout_worker_finishes_offline_attempt_once(self):
        key=self.start();QuizAttempt.objects.filter(pk=key).update(expires_at=timezone.now()-timedelta(seconds=1))
        call_command('expire_quiz_attempts',stdout=io.StringIO());call_command('expire_quiz_attempts',stdout=io.StringIO())
        a=QuizAttempt.objects.get(pk=key);self.assertEqual(a.reason,'timeout');self.assertEqual(a.failure_number,1);self.assertEqual(ScriptActivityEvent.objects.filter(action='quiz_timeout').count(),1)
    def test_expire_cannot_be_forged_before_deadline(self):
        key=self.start();self.assertEqual(self.action('quiz_expire',attempt_id=key).status_code,409);self.assertIsNone(QuizAttempt.objects.get(pk=key).finished_at)
    def test_legacy_leave_event_starts_grace_without_invalidating_saved_answers(self):
        key=self.start();self.action('answer',attempt_id=key,answers=[1]);response=self.action('quiz_cheat',attempt_id=key)
        self.assertIsNone(response.data['attempt']['finished_at']);self.assertIsNotNone(response.data['attempt']['away_since'])
        self.assertFalse(ScriptPenalty.objects.exists());self.assertFalse(ScriptActivityEvent.objects.filter(action='quiz_cheating').exists())
    def test_foreign_users_and_bad_answers_cannot_mutate_attempt(self):
        key=self.start()
        for answers in ([True],[],[2],['1']):self.assertEqual(self.action('answer',attempt_id=key,answers=answers).status_code,400)
        self.client.force_authenticate(self.other);self.assertEqual(self.action('quiz_cheat',attempt_id=key).status_code,404)
        self.assertIsNone(QuizAttempt.objects.get(pk=key).finished_at)
    def test_parallel_start_or_activity_cannot_bypass_active_test(self):
        key=self.start();self.assertEqual(self.action('quiz_start',attempt_id=str(uuid.uuid4())).status_code,409)
        response=self.client.post(f'/api/scripts/{self.assignment.pk}/resources/{self.first.pk}/activity/',{'action':'open'},format='json');self.assertEqual(response.status_code,409)
    def test_negative_marking_and_fixed_threshold(self):
        questions=[{'answer_index':1} for _ in range(4)]
        self.assertEqual(grade(questions,[1,1,1,None]),{'score':75.0,'passed':True,'correct':3,'wrong':0,'unanswered':1})
        self.assertEqual(grade(questions,[1,1,1,0])['score'],66.67)
        self.assertEqual(grade(questions,[0,0,0,0])['score'],0)
    def test_attempt_history_prevents_destructive_script_and_user_deletion(self):
        self.submit();self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.delete(f'/api/admin/scripts/{self.script.pk}/').status_code,409)
        self.assertEqual(self.client.delete(f'/api/admin/users/{self.user.pk}/').status_code,409)

    def test_configured_duration_is_saved_and_cloned_with_fixed_threshold(self):
        self.client.force_authenticate(self.admin)
        draft=Script.objects.create(title='Timed draft',is_published=False)
        response=self.client.post(f'/api/admin/scripts/{draft.pk}/resources/',{'title':'Configured','kind':'test','quiz_time_limit_seconds':90,'quiz':[{'question':'Q','options':['A','B'],'answer_index':0,'pass_percent':10}]},format='json')
        self.assertEqual(response.status_code,201,response.data)
        resource=ScriptResource.objects.get(pk=response.data['id']);self.assertEqual(resource.quiz_time_limit_seconds,90);self.assertEqual(resource.quiz[0]['pass_percent'],75)
        clone=self.client.post(f'/api/admin/scripts/{draft.pk}/clone/',{},format='json')
        self.assertEqual(clone.status_code,201);self.assertEqual(clone.data['resources'][0]['quiz_time_limit_seconds'],90)
        self.assertEqual(self.client.patch(f'/api/admin/script-resources/{resource.pk}/',{'quiz_time_limit_seconds':-1},format='json').status_code,400)
        # The editor converts minutes to seconds only when saving.
        for minutes in (20, 1.5, 180, 0):
            seconds=round(minutes*60)
            updated=self.client.patch(f'/api/admin/script-resources/{resource.pk}/',{'quiz_time_limit_seconds':seconds},format='json')
            self.assertEqual(updated.status_code,200,updated.data)
            resource.refresh_from_db();self.assertEqual(resource.quiz_time_limit_seconds,seconds)
        self.assertEqual(self.client.patch(f'/api/admin/script-resources/{resource.pk}/',{'quiz_time_limit_seconds':10801},format='json').status_code,400)

    def test_leaving_after_a_pass_does_not_reclassify_or_penalize_the_attempt(self):
        key=self.start();self.submit(1,key=key)
        response=self.action('quiz_cheat',attempt_id=key)
        self.assertTrue(response.data['passed']);self.assertEqual(response.data['attempt']['reason'],'submitted')
        self.assertFalse(ScriptPenalty.objects.exists());self.assertFalse(ScriptActivityEvent.objects.filter(action='quiz_cheating').exists())

    def test_leave_retains_latest_answers_and_can_resume(self):
        key=self.start();response=self.action('quiz_cheat',attempt_id=key,answers=[1])
        self.assertEqual(response.data['attempt']['answers'],[1]);self.assertIsNone(response.data['score'])
        self.assertIsNone(self.action('quiz_presence',attempt_id=key).data['attempt']['away_since'])

    def test_legacy_failed_paths_reopen_without_erasing_historical_snapshot_or_failures(self):
        import importlib
        from django.apps import apps
        self.assignment.outcome='failed';self.assignment.ended_at=timezone.now();self.assignment.result_snapshot={'old_history':'retained'};self.assignment.save()
        self.progress.failed_attempts=2;self.progress.state='failed';self.progress.quiz_score=44;self.progress.quiz_answers=[1];self.progress.save()
        importlib.import_module('learning.migrations.0029_quiz_policy_restart').apply_policy(apps,None)
        self.assignment.refresh_from_db();self.progress.refresh_from_db();self.pfirst.refresh_from_db()
        self.assertEqual(self.assignment.result_snapshot['old_history'],'retained');self.assertEqual(self.assignment.result_snapshot['legacy_restart_snapshot'][1]['quiz_score'],44);self.assertEqual(self.assignment.outcome,'active');self.assertEqual(self.progress.failed_attempts,2);self.assertEqual(self.pfirst.state,'available');self.assertEqual(self.progress.state,'locked')

    def test_background_worker_loop_finalizes_expired_attempts_and_refreshes_connections(self):
        key=self.start();QuizAttempt.objects.filter(pk=key).update(expires_at=timezone.now()-timedelta(seconds=1))
        with patch('learning.management.commands.expire_quiz_attempts.close_old_connections') as reconnect,patch('learning.management.commands.expire_quiz_attempts.time.sleep',side_effect=KeyboardInterrupt):
            call_command('expire_quiz_attempts',loop=True,interval=5,stdout=io.StringIO())
            reconnect.assert_called_once()
        self.assertEqual(QuizAttempt.objects.get(pk=key).reason,'timeout')

    def test_certificate_requires_deferred_exam_pass_after_path_completion(self):
        result = self.submit()
        key = result.data['attempt']['id']
        self.assertEqual(self.action('quiz_defer', attempt_id=key).status_code, 200)
        self.redo()
        response = self.client.post(f'/api/scripts/{self.assignment.pk}/resources/{self.later.pk}/activity/',
            {'action':'complete'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.outcome, 'completed')
        self.assertEqual(self.client.get('/api/scripts/').data[0]['certificate'],
            {'eligible':False,'outstanding_exam_ids':[str(self.quiz.pk)]})
        self.assertFalse(self.submit().data['passed'])
        self.assertFalse(self.client.get('/api/scripts/').data[0]['certificate']['eligible'])
        self.assertTrue(self.submit(1).data['passed'])
        self.assertEqual(self.client.get('/api/scripts/').data[0]['certificate'],
            {'eligible':True,'outstanding_exam_ids':[]})
        self.assertEqual(QuizAttempt.objects.filter(assignment=self.assignment, finished_at__isnull=False).count(), 3)

    def test_script_settings_apply_without_resetting_progress_or_old_fines(self):
        self.assertEqual(self.submit().data['attempt']['penalty_tomans'], 0)
        self.client.force_authenticate(self.admin)
        url = f'/api/admin/scripts/{self.script.pk}/'
        before = list(self.assignment.progress.order_by('pk').values())
        response = self.client.patch(url, {'learning_policy':{
            'allow_skip':False,'allow_defer':False,'failure_threshold':2,'failure_fine':250000,
        }}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(list(self.assignment.progress.order_by('pk').values()), before)
        self.assertEqual(self.client.patch(url, {'learning_policy':{'failure_threshold':0}}, format='json').status_code, 400)
        self.client.force_authenticate(self.user)
        lesson = f'/api/scripts/{self.assignment.pk}/resources/{self.first.pk}/activity/'
        self.assertEqual(self.client.post(lesson, {'action':'skip','confirmed':True}, format='json').status_code, 403)
        self.redo()
        failed = self.submit().data['attempt']
        self.assertEqual(failed['penalty_tomans'], 250000)
        self.assertEqual(self.action('quiz_defer',attempt_id=failed['id']).status_code,403)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.patch(url, {'learning_policy':{'failure_fine':0}}, format='json').status_code,200)
        self.client.force_authenticate(self.user)
        self.redo()
        self.assertEqual(self.submit().data['attempt']['penalty_tomans'],0)
        self.assertEqual(ScriptPenalty.objects.get().amount_tomans,250000)

    def test_learner_can_defer_live_exam_without_failure_or_fine(self):
        key = self.start()
        response = self.action('quiz_defer', attempt_id=key, answers=[1])
        self.assertEqual(response.status_code, 200, response.data)
        attempt = QuizAttempt.objects.get(pk=key)
        self.assertEqual((attempt.reason, attempt.score, attempt.answers), ('deferred', None, [1]))
        self.assertIsNotNone(attempt.finished_at)
        self.next.refresh_from_db()
        self.assertEqual(self.next.state, 'available')
        self.progress.refresh_from_db()
        self.assertEqual(self.progress.failed_attempts, 0)
        self.assertFalse(ScriptPenalty.objects.exists())
        self.assertEqual(self.action('quiz_defer', attempt_id=key).status_code, 200)
        self.assertEqual(ScriptActivityEvent.objects.filter(action='quiz_deferred').count(), 1)
        self.assertTrue(self.submit(1).data['passed'])

    def test_defer_before_start_respects_locks_and_script_settings(self):
        self.progress.state = 'locked'
        self.progress.save(update_fields=['state'])
        self.assertEqual(self.action('quiz_defer').status_code, 403)
        self.progress.state = 'available'
        self.progress.save(update_fields=['state'])
        self.script.learning_policy = {'allow_defer': False}
        self.script.save(update_fields=['learning_policy'])
        self.assertEqual(self.action('quiz_defer').status_code, 403)
        self.script.learning_policy = {'allow_defer': True}
        self.script.save(update_fields=['learning_policy'])
        self.assertEqual(self.action('quiz_defer').status_code, 200)
        self.assertFalse(QuizAttempt.objects.exists())
