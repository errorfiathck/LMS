from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Script, ScriptAssignment, ScriptResource, ScriptResourceProgress, ScriptActivityEvent, QuizAttempt, ScriptPenalty
from .personnel_models import AdminAccess
from .quiz_flow import expire_attempt
from django.db import transaction

class ScriptArchiveTests(TestCase):
    def setUp(self):
        users=get_user_model()
        self.admin=users.objects.create_user(username='archive-admin',is_staff=True,is_superuser=True)
        self.user=users.objects.create_user(username='archive-member')
        self.script=Script.objects.create(title='Archive me',is_published=False)
        self.lesson=ScriptResource.objects.create(script=self.script,title='Lesson',kind='document',storage_key='guide.txt',mime_type='text/plain')
        self.quiz=ScriptResource.objects.create(script=self.script,title='Quiz',kind='test',ordering=1,quiz=[{'question':'Question','options':['A','B'],'answer_index':0,'pass_percent':75}])
        self.assignment=ScriptAssignment.objects.create(script=self.script,user=self.user,result_snapshot={'keep':'unchanged'})
        self.progress=ScriptResourceProgress.objects.create(assignment=self.assignment,resource=self.lesson,state='completed',page_seconds=41,engaged_seconds=22,completed_at=timezone.now())
        self.qprogress=ScriptResourceProgress.objects.create(assignment=self.assignment,resource=self.quiz,state='in_progress',quiz_score=80,quiz_answers=[0],failed_attempts=1)
        now=timezone.now()
        self.finished=QuizAttempt.objects.create(assignment=self.assignment,resource=self.quiz,started_at=now-timedelta(hours=1),expires_at=now,finished_at=now,questions=self.quiz.quiz,answers=[0],score=100,passed=True,correct=1)
        self.open=QuizAttempt.objects.create(assignment=self.assignment,resource=self.quiz,started_at=now,expires_at=now+timedelta(minutes=20),questions=self.quiz.quiz,answers=[1])
        self.url=f'/api/admin/scripts/{self.script.pk}/'
        self.client=APIClient();self.client.force_authenticate(self.admin)

    def test_delete_preserves_results_files_profile_and_stops_open_exam_without_penalty(self):
        completed=dict(QuizAttempt.objects.filter(pk=self.finished.pk).values().get())
        snapshot=self.assignment.result_snapshot.copy()
        with TemporaryDirectory() as temp,override_settings(VIDEO_ROOT=Path(temp)):
            path=Path(temp)/'guide.txt';path.write_text('private file')
            with self.captureOnCommitCallbacks(execute=True):response=self.client.delete(self.url)
            self.assertEqual(response.status_code,204)
            self.assertTrue(path.exists())
        self.assertFalse(Script.objects.filter(pk=self.script.pk).exists())
        self.assertIsNotNone(Script.all_objects.get(pk=self.script.pk).archived_at)
        self.assertEqual(QuizAttempt.objects.filter(pk=self.finished.pk).values().get(),completed)
        self.progress.refresh_from_db();self.qprogress.refresh_from_db();self.assignment.refresh_from_db();self.open.refresh_from_db()
        self.assertEqual(self.progress.page_seconds,41);self.assertEqual(self.progress.engaged_seconds,22)
        self.assertEqual(self.qprogress.quiz_score,80);self.assertEqual(self.qprogress.failed_attempts,1)
        self.assertEqual(self.assignment.result_snapshot,snapshot)
        self.assertEqual(self.open.reason,'script_archived');self.assertEqual(self.open.answers,[1]);self.assertIsNone(self.open.score)
        self.assertFalse(ScriptPenalty.objects.filter(assignment=self.assignment).exists())
        from .quiz_flow import serialize_attempt
        self.assertFalse(serialize_attempt(self.open)['restart_required'])
        with transaction.atomic():self.assertFalse(expire_attempt(self.open.pk))
        self.assertNotIn(str(self.script.pk),[s['id'] for s in self.client.get('/api/admin/scripts/').data])
        archived=self.client.get('/api/admin/scripts/?include_archived=1').data
        self.assertTrue(any(s['id']==str(self.script.pk) and s['archived_at'] for s in archived))
        profile=self.client.get(f'/api/admin/users/{self.user.pk}/profile/')
        self.assertEqual(profile.status_code,200)
        self.assertTrue(any(s['assignment_id']==str(self.assignment.pk) and s['archived_at'] for s in profile.data['scripts']))
        detail=self.client.get(f'/api/admin/users/{self.user.pk}/learning-paths/{self.assignment.pk}/')
        self.assertEqual(detail.status_code,200)
        self.assertEqual(len(detail.data['attempts']),2)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get('/api/scripts/').data,[])
        self.assertEqual(self.client.post(f'/api/scripts/{self.assignment.pk}/resources/{self.quiz.pk}/activity/',{'action':'quiz_start'},format='json').status_code,404)

    def test_restore_is_draft_and_archived_script_is_immutable(self):
        self.client.delete(self.url)
        self.assertEqual(self.client.patch(self.url,{'is_published':True},format='json').status_code,409)
        self.assertEqual(self.client.post(f'/api/admin/scripts/{self.script.pk}/assign/',{'user_ids':[self.user.pk]},format='json').status_code,404)
        self.assertEqual(self.client.patch(f'/api/admin/script-resources/{self.lesson.pk}/',{'title':'Changed'},format='json').status_code,404)
        self.assertEqual(self.client.delete(self.url).status_code,204)
        self.assertEqual(self.client.patch(self.url,{'restore':True},format='json').status_code,200)
        script=Script.objects.get(pk=self.script.pk)
        self.assertFalse(script.is_published);self.assertIsNone(script.archived_at)
        self.progress.refresh_from_db();self.assertEqual(self.progress.page_seconds,41)

    def test_published_and_read_only_admin_cannot_archive(self):
        self.script.is_published=True;self.script.save()
        self.assertEqual(self.client.delete(self.url).status_code,409)
        self.admin.is_superuser=False;self.admin.save()
        AdminAccess.objects.create(user=self.admin,grants={'training':'read'})
        self.script.is_published=False;self.script.save()
        self.assertEqual(self.client.delete(self.url).status_code,403)
        self.assertIsNone(Script.objects.get(pk=self.script.pk).archived_at)
