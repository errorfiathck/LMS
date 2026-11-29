from .test_access_utils import grant_legacy_admin
from pathlib import Path
from tempfile import TemporaryDirectory
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase,override_settings
from rest_framework.test import APIClient
from .models import Script,ScriptAssignment,ScriptResource,ScriptResourceProgress,ScriptActivityEvent,Notification,DirectMessage,ScriptPenalty


class SelectedUserPanelTests(TestCase):
    def setUp(self):
        cache.clear();self.addCleanup(cache.clear)
        users=get_user_model();self.admin=users.objects.create_user(username='preview-admin',is_staff=True)
        grant_legacy_admin(self.admin)
        self.first=users.objects.create_user(username='preview-first',first_name='First')
        self.second=users.objects.create_user(username='preview-second',is_active=False)
        self.script=Script.objects.create(title='First personal script')
        self.quiz=ScriptResource.objects.create(script=self.script,title='Quiz',kind='test',quiz=[{'question':'Choose','options':['A','B'],'answer_index':1,'pass_percent':80}])
        self.locked=ScriptResource.objects.create(script=self.script,title='Locked',kind='text',text_content='Not yet visible',ordering=1)
        self.assignment=ScriptAssignment.objects.create(user=self.first,script=self.script)
        self.progress=ScriptResourceProgress.objects.create(assignment=self.assignment,resource=self.quiz,state='in_progress',quiz_answers=[0],quiz_score=0,failed_attempts=1,engaged_seconds=5)
        ScriptResourceProgress.objects.create(assignment=self.assignment,resource=self.locked,state='locked')
        self.notice=Notification.objects.create(user=self.first,title='First notice',body='Private',kind='test',dedupe_key='preview-first')
        Notification.objects.create(user=self.second,title='Second notice',body='Other private',kind='test',dedupe_key='preview-second')
        self.message=DirectMessage.objects.create(user=self.first,title='First message',body='First private')
        DirectMessage.objects.create(user=self.second,title='Second message',body='Second private')
        self.client=APIClient();self.client.force_authenticate(self.admin)
        self.url=f'/api/admin/users/{self.first.pk}/staff-panel/'

    def test_admin_selects_user_without_changing_identity_or_results(self):
        before=list(ScriptResourceProgress.objects.values())
        result=self.client.get(self.url)
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(result.data['user']['id'],self.first.pk)
        self.assertEqual([s['title'] for s in result.data['results']],['First personal script'])
        quiz=result.data['results'][0]['resources'][0]
        self.assertEqual(quiz['quiz_answers'],[0]);self.assertNotIn('answer_index',quiz['quiz'][0])
        self.assertEqual(result.data['results'][0]['resources'][1]['text_content'],'')
        self.assertEqual(list(ScriptResourceProgress.objects.values()),before)
        self.assignment.refresh_from_db();self.assertIsNone(self.assignment.acknowledged_at)
        self.assertFalse(ScriptActivityEvent.objects.exists());self.assertFalse(ScriptPenalty.objects.exists())
        self.assertEqual(self.client.get('/api/auth/me/').data['username'],self.admin.username)

    def test_selected_notifications_and_messages_remain_unread_and_scoped(self):
        for section,title in [('notifications','First notice'),('messages','First message')]:
            result=self.client.get(self.url,{'section':section})
            self.assertEqual(result.status_code,200,result.data)
            self.assertEqual([x['title'] for x in result.data['results']],[title])
        self.notice.refresh_from_db();self.message.refresh_from_db()
        self.assertIsNone(self.notice.read_at);self.assertIsNone(self.message.read_at)
        other=self.client.get(f'/api/admin/users/{self.second.pk}/staff-panel/',{'section':'notifications'})
        self.assertFalse(other.data['user']['is_active'])
        self.assertEqual(other.data['results'][0]['title'],'Second notice')

    def test_published_visibility_matches_the_selected_users_panel(self):
        draft=Script.objects.create(title='Unpublished',is_published=False)
        ScriptAssignment.objects.create(user=self.first,script=draft)
        self.assertEqual(len(self.client.get(self.url).data['results']),1)
        self.assertEqual(self.client.get(f'/api/admin/users/{self.second.pk}/staff-panel/').data['results'],[])

    def test_preview_cannot_submit_or_acknowledge_on_behalf_of_user(self):
        self.assertEqual(self.client.post(self.url,{'action':'quiz_submit','answers':[1]},format='json').status_code,405)
        activity=f'/api/scripts/{self.assignment.pk}/resources/{self.quiz.pk}/activity/'
        self.assertEqual(self.client.post(activity,{'action':'quiz_submit','answers':[1]},format='json').status_code,404)
        self.assertEqual(self.client.post(f'/api/scripts/{self.assignment.pk}/acknowledge/',{},format='json').status_code,404)
        self.progress.refresh_from_db();self.assertEqual(self.progress.failed_attempts,1);self.assertEqual(self.progress.quiz_answers,[0])

    def test_employee_anonymous_unknown_user_and_invalid_section(self):
        self.assertEqual(self.client.get('/api/admin/users/999999/staff-panel/').status_code,404)
        self.assertEqual(self.client.get(self.url,{'section':'settings'}).status_code,400)
        self.client.force_authenticate(self.first);self.assertEqual(self.client.get(self.url).status_code,403)
        self.client.force_authenticate(None);self.assertIn(self.client.get(self.url).status_code,(401,403))

    def test_notification_pagination_keeps_the_target_user(self):
        Notification.objects.bulk_create([Notification(user=self.first,title=f'Notice {i}',kind='test',body='Body',dedupe_key=f'preview-page-{i}') for i in range(50)])
        first=self.client.get(self.url,{'section':'notifications'})
        self.assertEqual(len(first.data['results']),50);self.assertIsNotNone(first.data['next'])
        second=self.client.get(first.data['next'])
        self.assertEqual(len(second.data['results']),1);self.assertEqual(second.data['user']['id'],self.first.pk)
        self.assertIsNone(second.data['results'][0]['read_at'])

    def test_message_audio_is_admin_only_scoped_and_does_not_mark_read(self):
        with TemporaryDirectory() as directory,override_settings(VIDEO_ROOT=Path(directory)):
            Path(directory,'voice.wav').write_bytes(b'RIFF1234WAVEdata')
            self.message.audio_storage_key='voice.wav';self.message.audio_mime_type='audio/wav';self.message.audio_file_size=16;self.message.save()
            result=self.client.get(self.url,{'section':'messages'})
            url=result.data['results'][0]['audio_url']
            response=self.client.get(url);self.assertEqual(response.status_code,200)
            self.assertEqual(b''.join(response.streaming_content),b'RIFF1234WAVEdata')
            self.message.refresh_from_db();self.assertIsNone(self.message.read_at)
            self.assertEqual(self.client.get(url.replace(f'/users/{self.first.pk}/',f'/users/{self.second.pk}/')).status_code,404)
            self.client.force_authenticate(self.first);self.assertEqual(self.client.get(url).status_code,403)

    def test_profile_and_leave_preview_match_member_and_preserve_records(self):
        from .models import UserProfile
        from .personnel_models import PersonnelRecord
        from django.utils import timezone
        profile = UserProfile.objects.create(user=self.first, father_name='Selected father')
        before = UserProfile.objects.values().get(pk=profile.pk)
        response = self.client.get(self.url, {'section':'profile'})
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data['profile']['father_name'],'Selected father')
        self.assertEqual(UserProfile.objects.values().get(pk=profile.pk),before)
        PersonnelRecord.objects.create(user=self.first,kind='leave',title='Private leave',occurred_at=timezone.now(),minutes=20,status='approved')
        self.client.force_authenticate(self.first)
        own = self.client.get('/api/leave/requests/')
        self.client.force_authenticate(self.admin)
        preview = self.client.get(self.url,{'section':'leave'})
        self.assertEqual(preview.status_code,200,preview.data)
        for key in ('results','allowance','eligibility','start_time'):
            self.assertEqual(preview.data[key],own.data[key])
        self.assertEqual(self.client.post(self.url,{'section':'leave'},format='json').status_code,405)
