from datetime import datetime, time, timedelta
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from .iranian_dates import TEHRAN, jalali_string
from .models import AttendancePolicy, Script, ScriptAssignment, ScriptActivityEvent, ScriptResource, ScriptResourceProgress, TrainingTimeInterval


class TrainingTimeTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.user = get_user_model().objects.create_user(username='training-time-staff')
        self.admin = get_user_model().objects.create_superuser(username='training-time-admin')
        self.now = datetime(2026, 11, 18, 10, 0, tzinfo=TEHRAN)
        self.script = Script.objects.create(title='Sales', is_published=True)
        self.assignment = ScriptAssignment.objects.create(user=self.user, script=self.script, acknowledged_at=self.now)
        self.resource = ScriptResource.objects.create(script=self.script, title='First', kind='audio')
        ScriptResourceProgress.objects.create(assignment=self.assignment, resource=self.resource, state='available')
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.token = str(uuid4())
        self.sequence = 0
        self.url = f'/api/scripts/{self.assignment.pk}/time/'

    def tearDown(self):
        from django.core.cache import cache
        cache.clear()

    def send(self, seconds, state='active', visible=True, **extra):
        self.sequence += 1
        with patch('learning.training_time.timezone.now', return_value=self.now+timedelta(seconds=seconds)):
            return self.client.post(self.url, {'session_id':self.token, 'sequence':self.sequence,
                'resource_id':str(self.resource.pk), 'state':state, 'visible':visible,
                'claim':self.sequence==1, **extra}, format='json', secure=True)

    def test_counting_deduplication_stale_tabs_and_workday_break_boundary(self):
        self.assertEqual(self.send(0).status_code, 200)
        reply = self.send(10, 'paused')
        self.assertEqual(reply.data['interaction_seconds'], 10)
        reply = self.send(20, 'active')
        self.assertEqual((reply.data['page_seconds'], reply.data['break_seconds']), (20, 10))
        self.sequence -= 1
        self.assertTrue(self.send(25).data['stale'])
        self.assertEqual(self.send(26, session_id=str(uuid4()), claim=True).status_code, 409)
        reply = self.send(40, 'active')
        self.assertEqual(reply.data['interaction_seconds'], 25)  # Only first 15 seconds of a missed pulse.
        self.assertEqual(reply.data['break_seconds'], 10)
        self.assertEqual(self.send(45, 'away', visible=False).status_code, 200)
        reply = self.send(8*3600+60, 'active')
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply.data['break_seconds'],25)
        self.assertFalse(reply.data['warning'])
        self.assertEqual(ScriptActivityEvent.objects.filter(action='break_warning').count(), 0)
        self.assertEqual(self.send(8*3600+70).data['break_seconds'], reply.data['break_seconds'])

    def test_threshold_defaults_settings_and_buffering(self):
        self.script.learning_policy = {'break_minutes': 2}
        self.script.save()
        self.send(0, 'paused')
        reply = self.send(15)
        self.assertFalse(reply.data['warning'])
        self.send(30, 'buffering')
        reply = self.send(45)
        self.assertEqual(reply.data['break_seconds'],15)
        self.send(60, 'away', visible=False)
        reply = self.send(135)
        self.assertEqual(reply.data['break_seconds'],30)
        self.assertFalse(reply.data['warning'])
        for second in (136,151,166,181):
            self.send(second,'away',visible=False)
        reply=self.send(196)
        self.assertEqual(reply.data['break_seconds'],90)
        self.assertTrue(reply.data['warning'])
        self.assertEqual(reply.data['remaining_seconds'],30)

    def test_pause_notes_permissions_and_stage_time_filter_clipping(self):
        for second, state in [(0,'active'),(10,'paused'),(20,'active'),(30,'paused'),(40,'active'),(50,'paused'),(60,'active')]:
            self.assertEqual(self.send(second,state).status_code,200)
        self.assertEqual(ScriptActivityEvent.objects.filter(action='note_taking').count(),1)
        date = jalali_string(self.now)
        report = f'/api/admin/scripts/{self.script.pk}/progress/{self.assignment.pk}/time/'
        self.assertEqual(self.client.get(report, secure=True).status_code,403)
        self.client.force_authenticate(self.admin)
        response = self.client.get(report, {'start':date,'end':date,'from_time':'10:00:05','to_time':'10:00:55', 'resource':str(self.resource.pk)}, secure=True)
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data['summary']['page_seconds'],50)
        self.assertEqual(response.data['summary']['interaction_seconds'],25)
        self.assertEqual(response.data['summary']['break_seconds'],0)
        self.assertEqual(response.data['notes'][0]['details']['pause_count'],3)
        self.assertEqual(self.client.get(report,{'start':date,'from_time':'11:00','to_time':'10:00'},secure=True).status_code,400)
        self.assertEqual(self.client.get(report,{'resource':str(uuid4())},secure=True).status_code,404)

    def test_midnight_shift_and_warning_summary(self):
        AttendancePolicy.objects.create(start_time=time(20))
        self.now = self.now.replace(hour=23,minute=59,second=50)
        self.send(0,'away',visible=False)
        reply=self.send(20,'active')
        self.assertEqual(reply.status_code,200)
        # The overnight shift continues into the following civil day.
        self.assertEqual(reply.data['break_seconds'],5)
        self.assertEqual(TrainingTimeInterval.objects.count(),3)
        self.assertTrue(self.client.get('/api/scripts/monitoring/',secure=True).data['incomplete'])
        self.assignment.ended_at=self.now
        self.assignment.save()
        self.assertFalse(self.client.get('/api/scripts/monitoring/',secure=True).data['incomplete'])
        self.assertEqual(self.send(30).status_code,409)

    def test_locked_cross_assignment_and_missing_acknowledgement(self):
        locked = ScriptResource.objects.create(script=self.script,title='Locked',kind='text')
        ScriptResourceProgress.objects.create(assignment=self.assignment,resource=locked,state='locked')
        self.assertEqual(self.send(0,resource_id=str(locked.pk)).status_code,403)
        other = ScriptResource.objects.create(script=Script.objects.create(title='Other'),title='Other',kind='text')
        self.assertEqual(self.send(0,resource_id=str(other.pk)).status_code,404)
        self.assignment.acknowledged_at=None
        self.assignment.save()
        self.assertEqual(self.send(0).status_code,409)

    def test_existing_totals_baseline_and_daily_reset_do_not_duplicate_time(self):
        progress = self.assignment.progress.get()
        progress.engaged_seconds = 70
        progress.page_seconds = 100
        progress.save()
        self.send(0)
        reply = self.send(10)
        self.assertEqual(reply.data['total_interaction_seconds'],80)
        self.assertEqual(reply.data['total_page_seconds'],110)
        progress.engaged_seconds = 80
        progress.page_seconds = 110
        progress.save()
        reply = self.send(20)
        self.assertEqual(reply.data['total_interaction_seconds'],90)
        self.assertEqual(reply.data['total_page_seconds'],120)

    def test_settings_can_change_allowance_without_resetting_progress(self):
        self.client.force_authenticate(self.admin)
        url = f'/api/admin/scripts/{self.script.pk}/'
        response = self.client.patch(url, {'learning_policy':{'break_minutes':45}}, format='json', secure=True)
        self.assertEqual(response.status_code,200,response.data)
        self.script.refresh_from_db()
        self.assertEqual(self.script.learning_policy['break_minutes'],45)
        self.assertEqual(self.assignment.progress.get().state,'available')
        self.assertEqual(self.client.patch(url,{'learning_policy':{'break_minutes':-1}},format='json',secure=True).status_code,400)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.send(0).data['break_allowance_seconds'],45*60)

    def test_profile_report_uses_personnel_permission_and_checks_user(self):
        from .personnel_models import AdminAccess
        admin = get_user_model().objects.create_user(username='accounts-reader', is_staff=True)
        AdminAccess.objects.create(user=admin, grants={'accounts':'read'})
        self.send(0)
        self.send(10)
        self.client.force_authenticate(admin)
        url = f'/api/admin/users/{self.user.pk}/learning-paths/{self.assignment.pk}/time/'
        self.assertEqual(self.client.get(url,{'start':jalali_string(self.now)}, secure=True).status_code,200)
        self.assertEqual(self.client.get(url.replace(f'users/{self.user.pk}/',f'users/{self.admin.pk}/'),secure=True).status_code,404)
        self.assertEqual(self.client.get(f'/api/admin/scripts/{self.script.pk}/progress/{self.assignment.pk}/time/',secure=True).status_code,403)

    def test_historical_heartbeats_report_before_monitor_without_inventing_breaks(self):
        def event(second, active, page):
            row=ScriptActivityEvent.objects.create(assignment=self.assignment,resource=self.resource,
                action='heartbeat',active_seconds=active,metadata={'page_seconds':page})
            ScriptActivityEvent.objects.filter(pk=row.pk).update(created_at=self.now+timedelta(seconds=second))
        event(5,3,5)
        event(10,0,5)
        event(15,5,5)
        self.client.force_authenticate(self.admin)
        url=f'/api/admin/scripts/{self.script.pk}/progress/{self.assignment.pk}/time/'
        date=jalali_string(self.now)
        response=self.client.get(url,{'start':date,'from_time':'10:00:02','to_time':'10:00:12'},secure=True)
        self.assertEqual(response.status_code,200,response.data)
        self.assertAlmostEqual(response.data['summary']['interaction_seconds'],3.8)
        self.assertEqual(response.data['summary']['page_seconds'],10)
        self.assertEqual(response.data['summary']['break_seconds'],0)
        self.assertTrue(response.data['includes_historical_samples'])
        filtered=self.client.get(url,{'start':date,'state':'paused'},secure=True)
        self.assertEqual(filtered.data['summary']['page_seconds'],0)
        # Native timing owns everything from its first sample onward.
        TrainingTimeInterval.objects.create(assignment=self.assignment,resource=self.resource,
            start=self.now+timedelta(seconds=8),end=self.now+timedelta(seconds=15),
            state='active',visible=True,work_seconds=7)
        response=self.client.get(url,{'start':date},secure=True)
        self.assertEqual(response.data['summary']['page_seconds'],15)
        self.assertEqual(response.data['summary']['interaction_seconds'],10)

    def test_historical_samples_midnight_future_and_invalid_values(self):
        self.now=self.now.replace(hour=0,minute=0,second=0)
        row=ScriptActivityEvent.objects.create(assignment=self.assignment,resource=self.resource,
            action='heartbeat',active_seconds=5,metadata={'page_seconds':10})
        ScriptActivityEvent.objects.filter(pk=row.pk).update(created_at=self.now+timedelta(seconds=5))
        invalid=ScriptActivityEvent.objects.create(assignment=self.assignment,resource=self.resource,
            action='heartbeat',metadata={'page_seconds':'not-a-number'})
        ScriptActivityEvent.objects.filter(pk=invalid.pk).update(created_at=self.now+timedelta(seconds=10))
        self.client.force_authenticate(self.admin)
        url=f'/api/admin/scripts/{self.script.pk}/progress/{self.assignment.pk}/time/'
        with patch('learning.training_time.timezone.now',return_value=self.now+timedelta(hours=16)):
            response=self.client.get(url,{'start':jalali_string(self.now)},secure=True)
            self.assertEqual(response.data['summary']['page_seconds'],5)
            self.assertEqual(response.data['summary']['interaction_seconds'],2.5)
            future=self.client.get(url,{'start':jalali_string(self.now),'from_time':'18:00'},secure=True)
            self.assertTrue(future.data['range_in_future'])

    def test_recorded_media_pause_counts_work_break_but_waiting_does_not(self):
        def event(second,action,**fields):
            row=ScriptActivityEvent.objects.create(assignment=self.assignment,resource=self.resource,action=action,**fields)
            ScriptActivityEvent.objects.filter(pk=row.pk).update(created_at=self.now+timedelta(seconds=second))
        event(0,'pause')
        event(10,'heartbeat',metadata={'page_seconds':10,'playing':False})
        event(10,'waiting')
        event(20,'heartbeat',metadata={'page_seconds':10,'playing':False})
        event(20,'playing')
        event(30,'heartbeat',active_seconds=10,metadata={'page_seconds':10,'playing':True})
        self.client.force_authenticate(self.admin)
        url=f'/api/admin/scripts/{self.script.pk}/progress/{self.assignment.pk}/time/'
        response=self.client.get(url,{'start':jalali_string(self.now)},secure=True)
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data['summary'],{'interaction_seconds':10,'page_seconds':30,'break_seconds':10,'buffering_seconds':10,'note_taking_seconds':0,'unverified_seconds':0})
        filtered=self.client.get(url,{'start':jalali_string(self.now),'state':'paused','from_time':'10:00:05','to_time':'10:00:10'},secure=True)
        self.assertEqual(filtered.data['summary']['break_seconds'],5)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.send(40).data['break_seconds'],10)
        self.assertEqual(self.send(50).data['break_seconds'],10)
        self.client.force_authenticate(self.admin)
        AttendancePolicy.objects.create(start_time=time(11))
        outside=self.client.get(url,{'start':jalali_string(self.now),'to_time':'10:01'},secure=True)
        self.assertEqual(outside.data['summary']['break_seconds'],0)

    def test_report_projects_absence_before_return_and_never_double_counts(self):
        self.send(0)
        self.send(10,'away',visible=False)
        self.client.force_authenticate(self.admin)
        url=f'/api/admin/scripts/{self.script.pk}/progress/{self.assignment.pk}/time/'
        with patch('learning.training_time.timezone.now',return_value=self.now+timedelta(seconds=70)):
            report=self.client.get(url,{'start':jalali_string(self.now)},secure=True)
        self.assertEqual(report.data['summary']['break_seconds'],15)
        self.assertEqual(report.data['summary']['page_seconds'],10)
        self.assertEqual(TrainingTimeInterval.objects.count(),1)  # Report is read-only.
        self.client.force_authenticate(self.user)
        self.send(70)
        self.client.force_authenticate(self.admin)
        with patch('learning.training_time.timezone.now',return_value=self.now+timedelta(seconds=70)):
            report=self.client.get(url,{'start':jalali_string(self.now)},secure=True)
        self.assertEqual(report.data['summary']['break_seconds'],15)
        other=ScriptResource.objects.create(script=self.script,title='Other',kind='text')
        with patch('learning.training_time.timezone.now',return_value=self.now+timedelta(seconds=80)):
            report=self.client.get(url,{'start':jalali_string(self.now),'resource':str(other.pk)},secure=True)
        self.assertEqual(report.data['count'],0)

    def test_note_cycles_refund_rest_without_granting_playback_credit(self):
        for second,state in [(0,'active'),(10,'paused'),(20,'active'),(30,'paused'),(40,'active'),(50,'paused')]:
            self.send(second,state)
        reply=self.send(60,'active')
        self.assertEqual(reply.data['break_seconds'],0)
        self.assertEqual(reply.data['note_taking_seconds'],30)
        self.assertEqual(reply.data['interaction_seconds'],30)
        self.assertEqual(ScriptActivityEvent.objects.filter(action='note_taking').count(),1)
        self.assertEqual(TrainingTimeInterval.objects.filter(state='note_taking').count(),3)
        self.client.force_authenticate(self.admin)
        with patch('learning.training_time.timezone.now',return_value=self.now+timedelta(seconds=60)):
            response=self.client.get(f'/api/admin/scripts/{self.script.pk}/progress/{self.assignment.pk}/time/',
                {'start':jalali_string(self.now),'state':'note_taking'},secure=True)
        self.assertEqual(response.data['summary']['note_taking_seconds'],30)
        self.assertEqual(response.data['summary']['break_seconds'],0)
        self.assertEqual(response.data['notes'][0]['action'],'note_taking')

    def test_note_detection_excludes_long_pauses_video_and_connection_loss(self):
        self.resource.kind='video';self.resource.save()
        for second,state in [(0,'active'),(10,'paused'),(20,'active'),(30,'paused'),(40,'active'),(50,'paused'),(60,'active')]:
            reply=self.send(second,state)
        self.assertEqual(reply.data['note_taking_seconds'],0)
        self.assertEqual(reply.data['break_seconds'],30)
        self.resource.kind='audio';self.resource.save()
        self.send(70,'paused')
        reply=self.send(220,'active')  # no updates: outage, not a completed note pause
        self.assertEqual(reply.data['note_taking_seconds'],0)
        self.assertEqual(ScriptActivityEvent.objects.filter(action='note_taking').count(),0)

    def test_old_merged_away_time_and_next_day_offline_do_not_consume_rest(self):
        TrainingTimeInterval.objects.create(assignment=self.assignment,resource=self.resource,
            start=self.now,end=self.now+timedelta(hours=3),state='away',visible=False,work_seconds=10800)
        self.assertEqual(self.send(3*3600).data['break_seconds'],0)
        self.send(3*3600+1,'away',visible=False)
        reply=self.send(24*3600+120)
        self.assertEqual(reply.data['break_seconds'],0)
        self.client.force_authenticate(self.admin)
        with patch('learning.training_time.timezone.now',return_value=self.now+timedelta(days=1,seconds=120)):
            response=self.client.get(f'/api/admin/scripts/{self.script.pk}/progress/{self.assignment.pk}/time/',
                {'start':jalali_string(self.now),'state':'disconnected'},secure=True)
        self.assertGreater(response.data['summary']['unverified_seconds'],10000)
        self.assertEqual(response.data['summary']['break_seconds'],0)

    def test_historical_audio_cycles_are_notes_only_for_explicit_short_resumes(self):
        def event(second,action,**fields):
            row=ScriptActivityEvent.objects.create(assignment=self.assignment,resource=self.resource,action=action,**fields)
            ScriptActivityEvent.objects.filter(pk=row.pk).update(created_at=self.now+timedelta(seconds=second))
        for second in (0,30,60):
            event(second,'pause',metadata={'visible':True})
            event(second+10,'heartbeat',metadata={'playing':False,'page_seconds':10})
            event(second+10,'play')
        self.client.force_authenticate(self.admin)
        response=self.client.get(f'/api/admin/scripts/{self.script.pk}/progress/{self.assignment.pk}/time/',
            {'start':jalali_string(self.now)},secure=True)
        self.assertEqual(response.data['summary']['note_taking_seconds'],30)
        self.assertEqual(response.data['summary']['break_seconds'],0)
        self.assertTrue(any(note['action']=='note_taking' for note in response.data['notes']))

    def test_note_classification_cannot_be_claimed_by_client_and_long_pause_is_rest(self):
        self.assertEqual(self.send(0,state='note_taking').status_code,400)
        self.sequence=0
        for second,state in [(0,'active'),(10,'paused'),(20,'active'),(30,'paused'),(40,'active'),(50,'paused')]:
            self.send(second,state)
        for second in range(60,191,10):
            self.send(second,'paused')
        result=self.send(200,'active')
        self.assertEqual(result.data['note_taking_seconds'],0)
        self.assertGreater(result.data['break_seconds'],120)

    def test_note_cycle_across_midnight_keeps_full_pause_duration(self):
        self.now=self.now.replace(hour=23,minute=57,second=0)
        self.send(0,'paused')
        for second in range(10,221,10):
            self.send(second,'paused')
        self.send(230,'active')
        self.assertEqual(ScriptActivityEvent.objects.filter(action='audio_pause_resumed').count(),0)

    def test_screen_locked_audio_never_consumes_break(self):
        self.send(0, 'background_audio', visible=False)
        reply=self.send(10, 'audio_suspended', visible=False)
        self.assertEqual(reply.data['interaction_seconds'],10)
        self.assertGreaterEqual(reply.data['page_seconds'],reply.data['interaction_seconds'])
        reply=self.send(20, 'background_audio', visible=False)
        self.assertEqual(reply.data['break_seconds'],0)
        self.assertEqual(reply.data['interaction_seconds'],10)
        reply=self.send(3600, 'active')
        self.assertEqual(reply.data['break_seconds'],0)
        self.assertEqual(reply.data['interaction_seconds'],25)

    def test_background_audio_requires_hidden_audio_resource(self):
        self.assertEqual(self.send(0,'background_audio').status_code,400)
        self.resource.kind='video'
        self.resource.save()
        self.assertEqual(self.send(0,'background_audio',visible=False).status_code,200)
        reply=self.send(10,'audio_suspended',visible=False)
        self.assertEqual(reply.data['interaction_seconds'],10)
        self.assertGreaterEqual(reply.data['page_seconds'],reply.data['interaction_seconds'])
        self.resource.kind='document'
        self.resource.save()
        self.assertEqual(self.send(20,'background_audio',visible=False).status_code,400)

    def test_note_detection_when_resume_initially_buffers(self):
        self.send(0)
        for base in (10,40,70):
            self.send(base,'paused',media_event='pause')
            reply=self.send(base+10,'buffering',media_event='play')
            self.send(base+11,'active',media_event='playing')
        self.assertEqual(reply.data['note_taking_seconds'],30)
        self.assertEqual(reply.data['break_seconds'],0)
        self.assertEqual(ScriptActivityEvent.objects.filter(action='audio_pause_resumed').count(),3)
        self.assertEqual(ScriptActivityEvent.objects.filter(action='note_taking').count(),1)

    def test_recover_missing_player_marker_from_recorded_cycles_is_idempotent(self):
        from .training_time import recover_recorded_note_taking
        parent=ScriptResource.objects.create(script=self.script,title='Collection',kind='collection')
        self.resource.parent=parent
        self.resource.save()
        for second in (0,30,60):
            for action,at in (('pause',second),('play',second+10)):
                event=ScriptActivityEvent.objects.create(assignment=self.assignment,resource=self.resource,action=action,metadata={'visible':True})
                ScriptActivityEvent.objects.filter(pk=event.pk).update(created_at=self.now+timedelta(seconds=at))
        TrainingTimeInterval.objects.create(assignment=self.assignment,resource=parent,start=self.now,
            end=self.now+timedelta(seconds=100),state='idle',visible=True,work_seconds=100)
        end=self.now+timedelta(seconds=110)
        self.assertEqual(recover_recorded_note_taking(self.assignment,end),30)
        self.assertEqual(recover_recorded_note_taking(self.assignment,end),0)
        rows=list(self.assignment.time_intervals.all())
        self.assertEqual(sum((r.end-r.start).total_seconds() for r in rows),100)
        self.assertEqual(sum((r.end-r.start).total_seconds() for r in rows if r.state=='note_taking'),30)
        self.assertEqual(sum(r.work_seconds for r in rows),70)

    def test_member_report_is_read_only_and_scoped_to_own_assignment(self):
        self.send(0)
        self.send(10,'paused')
        self.send(20,'active')
        self.client.force_authenticate(self.user)
        url=f'/api/scripts/{self.assignment.pk}/activity-report/'
        filters={'start':jalali_string(self.now),'end':jalali_string(self.now)}
        before=list(TrainingTimeInterval.objects.values())
        with patch('learning.training_time.timezone.now',return_value=self.now+timedelta(seconds=20)):
            result=self.client.get(url,filters,secure=True)
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(result.data['summary']['interaction_seconds'],10)
        self.assertEqual(result.data['summary']['break_seconds'],10)
        self.assertEqual(list(TrainingTimeInterval.objects.values()),before)
        other=get_user_model().objects.create_user(username='other-report')
        self.client.force_authenticate(other)
        self.assertEqual(self.client.get(url,filters,secure=True).status_code,404)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.post(url,{},format='json',secure=True).status_code,405)
