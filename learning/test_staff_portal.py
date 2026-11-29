from .test_access_utils import grant_legacy_admin
import uuid
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient
from .models import Script,ScriptResource,ScriptAssignment,ScriptResourceProgress,ScriptActivityEvent,ScriptPenalty

class StaffPortalTests(TestCase):
    def setUp(self):
        U=get_user_model();self.user=U.objects.create_user(username='portal-user');self.other=U.objects.create_user(username='portal-other');self.admin=U.objects.create_user(username='portal-admin',is_staff=True)
        grant_legacy_admin(self.admin)
        self.script=Script.objects.create(title='Roadmap')
        self.quiz=ScriptResource.objects.create(script=self.script,title='Assessment',kind='test',estimated_seconds=300,quiz=[{'question':'Choose','options':['Wrong','Right'],'answer_index':1}])
        self.assignment=ScriptAssignment.objects.create(script=self.script,user=self.user)
        self.progress=ScriptResourceProgress.objects.create(assignment=self.assignment,resource=self.quiz,state='available')
        self.client=APIClient();self.client.force_authenticate(self.user)
    def submit(self,answer=0,key=None):
        self.client.post(f'/api/scripts/{self.assignment.pk}/acknowledge/',{},format='json')
        key=key or str(uuid.uuid4())
        self.client.post(f'/api/scripts/{self.assignment.pk}/resources/{self.quiz.pk}/activity/',{'action':'quiz_start','attempt_id':key},format='json')
        return self.client.post(f'/api/scripts/{self.assignment.pk}/resources/{self.quiz.pk}/activity/',{'action':'quiz_submit','answers':[answer],'attempt_id':key},format='json')
    def test_readiness_is_persisted_idempotently_and_user_scoped(self):
        url=f'/api/scripts/{self.assignment.pk}/acknowledge/'
        self.assertIsNone(self.client.get('/api/scripts/').data[0]['acknowledged_at'])
        first=self.client.post(url,{},format='json');self.assertEqual(first.status_code,200)
        second=self.client.post(url,{},format='json');self.assertEqual(first.data,second.data)
        self.assertEqual(ScriptActivityEvent.objects.filter(action='path_acknowledged').count(),1)
        self.assertEqual(self.client.get('/api/scripts/').data[0]['acknowledged_at'],first.data['acknowledged_at'])
        self.client.force_authenticate(self.other);self.assertEqual(self.client.post(url,{},format='json').status_code,404)
    def test_second_failure_restarts_assignment_preserves_penalty_and_records_profile(self):
        first=self.submit();self.assertIsNone(first.data['penalty']);self.assertFalse(first.data['script_ended'])
        key=str(uuid.uuid4());second=self.submit(key=key)
        self.assertEqual(second.data['penalty']['amount_tomans'],500000)
        self.assertFalse(second.data['script_ended']);self.assertEqual(second.data['outcome'],'active')
        replay=self.submit(key=key);self.assertEqual(replay.status_code,200);self.assertEqual(replay.data['failed_attempts'],2)
        self.assertEqual(len(self.assignment.quiz_attempts.all()),2)
        self.assertEqual(ScriptPenalty.objects.count(),1)
        self.assertEqual(ScriptActivityEvent.objects.filter(action='penalty_applied').count(),1)
        self.progress.refresh_from_db();self.assignment.refresh_from_db()
        self.assertEqual(self.progress.failed_attempts,2);self.assertEqual(self.progress.state,'available')
        self.assertIsNone(self.assignment.ended_at);self.assertEqual(self.assignment.outcome,'active')
        self.assertEqual(len(self.assignment.result_snapshot['attempts']),2)
        self.client.force_authenticate(self.admin)
        profile=self.client.get(f'/api/admin/users/{self.user.pk}/profile/').data
        self.assertEqual(profile['summary']['penalty_tomans'],500000)
        self.assertEqual(profile['summary']['failed'],0)
        result=profile['scripts'][0]
        self.assertEqual(result['outcome'],'active');self.assertEqual(result['resources'][0]['quiz_answers'],[]);self.assertEqual(len(profile['quiz_attempts']),2)
        self.assertEqual([a['score'] for a in result['result_snapshot']['attempts']],[0,0])
    def test_replayed_submission_does_not_count_as_another_failure(self):
        key=str(uuid.uuid4());self.submit(key=key);replay=self.submit(key=key)
        self.assertEqual(replay.data['failed_attempts'],1);self.assertFalse(ScriptPenalty.objects.exists())
        self.assertFalse(self.submit(1,key=key).data['passed'])
        self.progress.refresh_from_db();self.assertEqual(self.progress.failed_attempts,1)
    def test_correct_assessment_and_invalid_answers_do_not_create_penalty(self):
        bad=self.client.post(f'/api/scripts/{self.assignment.pk}/resources/{self.quiz.pk}/activity/',{'action':'quiz_submit','answers':[None]},format='json')
        self.assertEqual(bad.status_code,409)
        self.assertTrue(self.submit(1).data['passed']);self.assertFalse(ScriptPenalty.objects.exists())
        self.progress.refresh_from_db();self.assertEqual(self.progress.failed_attempts,0)
    def test_readiness_requires_csrf_and_hidden_paths_cannot_be_acknowledged(self):
        client=APIClient(enforce_csrf_checks=True);client.force_login(self.user)
        url=f'/api/scripts/{self.assignment.pk}/acknowledge/'
        self.assertEqual(client.post(url,{},format='json').status_code,403)
        self.script.is_published=False;self.script.save()
        self.assertEqual(self.client.post(url,{},format='json').status_code,404)
    def test_unacknowledged_legacy_api_attempts_do_not_apply_unseen_penalty_policy(self):
        for _ in range(2):
            response=self.client.post(f'/api/scripts/{self.assignment.pk}/resources/{self.quiz.pk}/activity/',{'action':'quiz_submit','answers':[0]},format='json')
            self.assertEqual(response.status_code,409)
        self.assertFalse(ScriptPenalty.objects.exists())
        self.progress.refresh_from_db();self.assertEqual(self.progress.failed_attempts,0)
        self.assignment.refresh_from_db();self.assertEqual(self.assignment.outcome,'active')
