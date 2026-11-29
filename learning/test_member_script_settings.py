import uuid
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Script, ScriptResource, ScriptAssignment, ScriptResourceProgress, QuizAttempt, AuditLog
from .personnel_models import AdminAccess
from .script_policy import policy_for, exam_seconds

class MemberScriptSettingsTests(TestCase):
    def setUp(self):
        cache.clear(); self.addCleanup(cache.clear)
        User=get_user_model()
        self.admin=User.objects.create_superuser(username='override-admin',password=None)
        self.user=User.objects.create_user(username='override-user')
        self.other=User.objects.create_user(username='override-other')
        self.script=Script.objects.create(title='Personal rules',learning_policy={'allow_skip':False,'break_minutes':90})
        self.lesson=ScriptResource.objects.create(script=self.script,title='Lesson',kind='text',text_content='Read')
        self.exam=ScriptResource.objects.create(script=self.script,title='Exam',kind='test',ordering=1,quiz_time_limit_seconds=1800,quiz=[{'question':'Q','options':['A','B'],'answer_index':0}])
        self.assignment=ScriptAssignment.objects.create(script=self.script,user=self.user,acknowledged_at=timezone.now())
        self.other_assignment=ScriptAssignment.objects.create(script=self.script,user=self.other)
        self.progress=ScriptResourceProgress.objects.create(assignment=self.assignment,resource=self.lesson,state='available',engaged_seconds=125,page_seconds=200)
        self.quiz_progress=ScriptResourceProgress.objects.create(assignment=self.assignment,resource=self.exam,state='available')
        self.client=APIClient();self.client.force_authenticate(self.admin)
        self.url=f'/api/admin/scripts/{self.script.pk}/members/{self.user.pk}/settings/'
    def save(self,**kwargs):
        return self.client.patch(self.url,{'revision':0,**kwargs},format='json')
    def test_inheritance_override_and_restore_preserve_results(self):
        self.assertFalse(self.client.get(self.url).data['effective']['allow_skip'])
        response=self.save(policy={'allow_skip':True,'failure_fine':0,'break_minutes':40},extra_time_percent=20)
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data['exams'][0]['effective_seconds'],2160)
        self.assignment.refresh_from_db();self.other_assignment.refresh_from_db()
        self.assertTrue(policy_for(self.script,self.assignment)['allow_skip'])
        self.assertFalse(policy_for(self.script,self.other_assignment)['allow_skip'])
        self.assertEqual(exam_seconds(self.other_assignment,self.exam),1800)
        self.progress.refresh_from_db();self.assertEqual((self.progress.engaged_seconds,self.progress.page_seconds),(125,200))
        self.assertEqual(self.assignment.outcome,'active');self.assertFalse(QuizAttempt.objects.exists())
        self.assertTrue(AuditLog.objects.filter(action='member_script_settings_updated').exists())
        self.assertEqual(self.client.patch(self.url,{'revision':1},format='json').status_code,200)
        self.assignment.refresh_from_db();self.assertFalse(policy_for(self.script,self.assignment)['allow_skip'])
        self.assertEqual(exam_seconds(self.assignment,self.exam),1800)
    def test_specific_duration_wins_and_existing_attempt_keeps_deadline(self):
        response=self.save(extra_time_percent=20,exam_minutes={str(self.exam.pk):45})
        self.assertEqual(response.status_code,200,response.data)
        self.client.force_authenticate(self.user)
        url=f'/api/scripts/{self.assignment.pk}/resources/{self.exam.pk}/activity/'
        response=self.client.post(url,{'action':'quiz_start','attempt_id':str(uuid.uuid4())},format='json')
        self.assertEqual(response.status_code,200,response.data)
        attempt=QuizAttempt.objects.get();self.assertEqual((attempt.expires_at-attempt.started_at).total_seconds(),2700)
        deadline=attempt.expires_at
        self.client.force_authenticate(self.admin)
        response=self.client.patch(self.url,{'revision':1,'extra_time_percent':20},format='json')
        self.assertEqual(response.status_code,200,response.data);self.assertTrue(response.data['active_exam'])
        attempt.refresh_from_db();self.assertEqual(attempt.expires_at,deadline)
        self.assignment.refresh_from_db();self.assertEqual(exam_seconds(self.assignment,self.exam),2160)
    def test_validation_conflict_and_permissions(self):
        foreign=ScriptResource.objects.create(script=Script.objects.create(title='Other'),title='Foreign',kind='test')
        for body in [{'extra_time_percent':-1},{'extra_time_percent':301},{'exam_minutes':{str(self.exam.pk):0}},{'exam_minutes':{str(foreign.pk):10}},{'exam_minutes':{str(self.lesson.pk):10}},{'policy':{'include_new_stages':True}},{'policy':{'failure_threshold':0}},{'policy':{'unknown':True}},{'unknown':1}]:
            self.assertEqual(self.save(**body).status_code,400,body)
        self.assertEqual(self.save(revision=1).status_code,409)
        self.assignment.refresh_from_db();self.assertEqual(self.assignment.learning_overrides,{})
        self.client.force_authenticate(self.user);self.assertEqual(self.client.get(self.url).status_code,403)
        reader=get_user_model().objects.create_user(username='override-reader',is_staff=True)
        AdminAccess.objects.create(user=reader,grants={'training':'read'})
        self.client.force_authenticate(reader);response=self.client.get(self.url)
        self.assertEqual(response.status_code,200);self.assertFalse(response.data['can_edit'])
        self.assertEqual(self.save().status_code,403)
    def test_learner_payload_and_skip_use_personal_rule(self):
        self.assertEqual(self.save(policy={'allow_skip':True}).status_code,200)
        self.client.force_authenticate(self.user)
        response=self.client.get('/api/scripts/');self.assertEqual(response.status_code,200)
        self.assertTrue(response.data[0]['learning_policy']['allow_skip'])
        response=self.client.post(f'/api/scripts/{self.assignment.pk}/resources/{self.lesson.pk}/activity/',{'action':'skip','confirmed':True},format='json')
        self.assertEqual(response.status_code,200,response.data)
        self.client.force_authenticate(self.other)
        other_progress=ScriptResourceProgress.objects.create(assignment=self.other_assignment,resource=self.lesson,state='available')
        response=self.client.post(f'/api/scripts/{self.other_assignment.pk}/resources/{self.lesson.pk}/activity/',{'action':'skip','confirmed':True},format='json')
        self.assertEqual(response.status_code,403)

    def test_rest_adjustment_and_daily_reset_preserve_history(self):
        from datetime import datetime
        from unittest.mock import patch
        from .iranian_dates import TEHRAN
        from .models import TrainingTimeInterval
        from .training_time import totals
        now=datetime(2026,11,24,11,0,tzinfo=TEHRAN)
        TrainingTimeInterval.objects.create(assignment=self.assignment,resource=self.lesson,
            start=now-timedelta(minutes=30),end=now,state='paused',visible=True,work_seconds=1800)
        with patch('learning.member_script_settings.timezone.now',return_value=now):
            response=self.save(policy={'break_minutes':45},reset_break_usage=True)
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data['rest_today']['break_seconds'],0)
        self.assertEqual(response.data['rest_today']['remaining_seconds'],2700)
        self.assertEqual(response.data['rest_today']['recorded_break_seconds'],1800)
        self.assertEqual(TrainingTimeInterval.objects.count(),1)
        self.assignment.refresh_from_db()
        self.assertEqual(totals(self.assignment,now)['break_seconds'],0)
        self.assertEqual(totals(self.other_assignment,now)['break_allowance_seconds'],5400)
        TrainingTimeInterval.objects.create(assignment=self.assignment,resource=self.lesson,
            start=now,end=now+timedelta(minutes=5),state='idle',visible=True,work_seconds=300)
        self.assertEqual(totals(self.assignment,now+timedelta(minutes=5))['break_seconds'],300)
        # Reclassifying a pre-reset pause must not erase post-reset consumption.
        TrainingTimeInterval.objects.filter(assignment=self.assignment,end=now).update(state='note_taking')
        self.assertEqual(totals(self.assignment,now+timedelta(minutes=5))['break_seconds'],300)
        with patch('learning.member_script_settings.timezone.now',return_value=now+timedelta(minutes=5)):
            response=self.client.patch(self.url,{'revision':1,'policy':{'break_minutes':0},'reset_break_usage':True},format='json')
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data['rest_today']['break_seconds'],0)
        self.assertEqual(response.data['rest_today']['remaining_seconds'],0)
        self.assertEqual(AuditLog.objects.filter(action='member_break_usage_reset').count(),2)
        self.assignment.refresh_from_db()
        self.assertEqual(totals(self.assignment,now+timedelta(days=1))['reset_credit_seconds'],0)
        self.progress.refresh_from_db()
        self.assertEqual(self.progress.engaged_seconds,125)

    def test_rest_limits_and_reset_permission(self):
        for minutes in (-1,481,1.5):
            self.assertEqual(self.save(policy={'break_minutes':minutes}).status_code,400)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.save(reset_break_usage=True).status_code,403)
        self.assertFalse(AuditLog.objects.filter(action='member_break_usage_reset').exists())
