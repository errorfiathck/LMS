import uuid
from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Script,ScriptResource,ScriptAssignment,ScriptResourceProgress,ScriptActivityEvent
from .quiz_flow import reset_training

class ScriptMediaResumeTests(TestCase):
    def setUp(self):
        cache.clear();self.addCleanup(cache.clear)
        self.user=get_user_model().objects.create_user(username='resume-staff')
        self.script=Script.objects.create(title='Resume video')
        self.video=ScriptResource.objects.create(script=self.script,title='Video',kind='video',estimated_seconds=120,source_duration_seconds=120)
        self.assignment=ScriptAssignment.objects.create(script=self.script,user=self.user)
        self.progress=ScriptResourceProgress.objects.create(assignment=self.assignment,resource=self.video,state='available')
        self.client=APIClient();self.client.force_authenticate(self.user);self.token=str(uuid.uuid4());self.seq=0;self.now=timezone.now()
        self.url=f'/api/scripts/{self.assignment.pk}/resources/{self.video.pk}/activity/'
        self.probe=patch('learning.media_duration.sync_resource_duration');self.probe.start();self.addCleanup(self.probe.stop)
    def action(self,action,at=0,position=0,**extra):
        self.seq+=1
        with patch('learning.views.timezone.now',return_value=self.now+timedelta(seconds=at)):
            return self.client.post(self.url,{'action':action,'session_id':self.token,'sequence':self.seq,'position_seconds':position,**extra},format='json')
    def test_forward_and_backward_seeks_are_allowed_and_skipped_time_is_not_counted(self):
        self.assertEqual(self.action('open').status_code,200)
        self.action('play');self.action('heartbeat',5,5,visible=True,playing=True)
        self.action('seek',6,100);self.action('playing',6,100)
        self.action('heartbeat',8,102,visible=True,playing=True)
        self.action('seek',9,10);self.action('playing',9,10)
        self.action('heartbeat',12,13,visible=True,playing=True)
        self.progress.refresh_from_db();self.assertEqual(self.progress.engaged_seconds,10);self.assertEqual(self.progress.position_seconds,13)
        self.assertEqual(self.action('complete',13,119).status_code,400)
    def test_new_session_restores_checkpoint_and_old_session_cannot_overwrite_it(self):
        self.action('open');self.action('seek',1,45);self.action('close',2,46)
        self.progress.refresh_from_db();saved=self.progress.position_saved_at;old=self.token
        self.token=str(uuid.uuid4());self.seq=0
        response=self.action('open',30,0,position_ready=False)
        self.assertEqual(response.data['position_seconds'],46);self.assertEqual(response.data['position_saved_at'],saved)
        stale=self.client.post(self.url,{'action':'close','session_id':old,'sequence':99,'position_seconds':2},format='json')
        self.assertEqual(stale.status_code,409);self.progress.refresh_from_db();self.assertEqual(self.progress.position_seconds,46)
    def test_close_can_overtake_queued_heartbeat_without_position_regression_or_duplicate_credit(self):
        self.action('open');self.action('play')
        self.seq=9;self.action('close',10,10)
        self.progress.refresh_from_db();self.assertEqual(self.progress.engaged_seconds,10)
        events=ScriptActivityEvent.objects.count()
        for sequence in (3,10):
            response=self.client.post(self.url,{'action':'heartbeat','session_id':self.token,'sequence':sequence,'position_seconds':3,'visible':True,'playing':True},format='json')
            self.assertEqual(response.status_code,200);self.assertTrue(response.data['stale'])
        self.progress.refresh_from_db();self.assertEqual(self.progress.position_seconds,10);self.assertEqual(self.progress.engaged_seconds,10)
        self.assertEqual(ScriptActivityEvent.objects.count(),events)
    def test_unready_media_does_not_overwrite_a_saved_bookmark(self):
        self.progress.position_seconds=42;self.progress.save()
        self.action('open',position_ready=False)
        self.action('heartbeat',4,0,visible=True,playing=True,position_ready=False)
        self.action('close',5,0,position_ready=False)
        self.progress.refresh_from_db();self.assertEqual(self.progress.position_seconds,42);self.assertEqual(self.progress.engaged_seconds,0)
    def test_review_of_completed_script_saves_position_without_changing_results_or_engagement(self):
        self.assignment.outcome='completed';self.assignment.ended_at=self.now;self.assignment.save()
        self.progress.state='completed';self.progress.engaged_seconds=100;self.progress.position_seconds=120;self.progress.save()
        self.action('open');response=self.action('seek',10,30);self.assertEqual(response.status_code,200)
        self.action('close',15,35);self.progress.refresh_from_db();self.assignment.refresh_from_db()
        self.assertEqual(self.progress.position_seconds,35);self.assertEqual(self.progress.engaged_seconds,100)
        self.assertEqual(self.progress.state,'completed');self.assertEqual(self.assignment.outcome,'completed')
    def test_bad_sequence_and_foreign_or_locked_resources_are_rejected(self):
        self.action('open')
        for value in (0,-1,True,'2',1.5,10**20):
            response=self.client.post(self.url,{'action':'seek','session_id':self.token,'sequence':value,'position_seconds':5},format='json')
            self.assertEqual(response.status_code,400)
        self.progress.state='locked';self.progress.save();self.assertEqual(self.action('seek',1,12).status_code,403)
        other=get_user_model().objects.create_user(username='resume-other');self.client.force_authenticate(other)
        self.assertEqual(self.action('open').status_code,404)
    def test_training_restart_invalidates_previous_local_resume_generation(self):
        self.action('open');self.action('seek',1,55)
        quiz=ScriptResource.objects.create(script=self.script,title='Quiz',kind='test',ordering=1)
        ScriptResourceProgress.objects.create(assignment=self.assignment,resource=quiz,state='available',failed_attempts=1)
        reset_training(self.assignment)
        self.token=str(uuid.uuid4());self.seq=0
        response=self.action('open',10)
        self.assertEqual(response.data['position_seconds'],0);self.assertEqual(response.data['resume_revision'],1)
        payload=self.client.get('/api/scripts/').data[0]['resources'][0]
        self.assertEqual(payload['resume_revision'],1)
