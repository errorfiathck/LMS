from .test_access_utils import grant_legacy_admin
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient
from .models import Script,ScriptResource,ScriptAssignment,ScriptResourceProgress
from .views import _script_rating

class PerformanceRegressionTests(TestCase):
    def setUp(self):
        self.admin=get_user_model().objects.create_user(username='rating-admin',is_staff=True)
        grant_legacy_admin(self.admin)
        self.user=get_user_model().objects.create_user(username='rating-learner')
        self.script=Script.objects.create(title='Accurate and efficient')
        self.quiz=ScriptResource.objects.create(script=self.script,title='Quiz',kind='test',estimated_seconds=300,quiz=[{'question':'Choose','options':['A','B'],'answer_index':1}])
        self.assignment=ScriptAssignment.objects.create(script=self.script,user=self.user)
        ScriptResourceProgress.objects.create(assignment=self.assignment,resource=self.quiz,state='available')
        self.client=APIClient();self.client.force_authenticate(self.user)
    def submit(self,answer):
        import uuid
        self.client.post(f'/api/scripts/{self.assignment.pk}/acknowledge/',{},format='json')
        key=str(uuid.uuid4());self.client.post(f'/api/scripts/{self.assignment.pk}/resources/{self.quiz.pk}/activity/',{'action':'quiz_start','attempt_id':key},format='json')
        return self.client.post(f'/api/scripts/{self.assignment.pk}/resources/{self.quiz.pk}/activity/',{'action':'quiz_submit','attempt_id':key,'answers':[answer]},format='json')
    def test_fast_perfect_quiz_returns_100_on_all_performance_surfaces_and_reload(self):
        result=self.submit(1);self.assertEqual(result.status_code,200)
        self.assertEqual(result.data['score'],100);self.assertEqual(result.data['performance']['score'],100)
        self.assertEqual(result.data['performance']['rating'],'excellent')
        self.assertEqual(self.client.get('/api/scripts/').data[0]['performance']['score'],100)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.get('/api/admin/script-performance/').data[0]['score'],100)
        profile=self.client.get(f'/api/admin/users/{self.user.pk}/profile/').data
        self.assertEqual(profile['summary']['score'],100);self.assertEqual(profile['scripts'][0]['score'],100)
        self.assertEqual(self.client.get('/api/admin/dashboard/').data['completed'],1)
    def test_optional_only_script_is_scored_and_wrong_answer_is_not_rewarded(self):
        self.quiz.required=False;self.quiz.save()
        self.assertEqual(self.submit(0).data['performance']['score'],0)
        self.assertEqual(self.submit(1).data['performance']['score'],100)
    def test_completed_study_stage_gets_full_credit_at_minimum_required_time(self):
        self.quiz.kind='text';self.quiz.estimated_seconds=100;self.quiz.save()
        progress=self.assignment.progress.get();progress.state='completed';progress.engaged_seconds=80;progress.save()
        self.assertEqual(_script_rating(self.assignment)['score'],100)
    def test_unstarted_assignments_do_not_dilute_completed_performance(self):
        self.submit(1)
        other=Script.objects.create(title='Not started yet')
        resource=ScriptResource.objects.create(script=other,title='Later',kind='text')
        assignment=ScriptAssignment.objects.create(script=other,user=self.user)
        ScriptResourceProgress.objects.create(assignment=assignment,resource=resource,state='available')
        self.client.force_authenticate(self.admin)
        profile=self.client.get(f'/api/admin/users/{self.user.pk}/profile/').data
        self.assertEqual(profile['summary']['score'],100)
        self.assertEqual(profile['summary']['assigned'],2)
