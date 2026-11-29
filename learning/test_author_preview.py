from pathlib import Path
from tempfile import TemporaryDirectory
from django.contrib.auth import get_user_model
from django.test import TestCase,override_settings
from rest_framework.test import APIClient
from .models import Script, ScriptResource, ScriptAssignment, ScriptResourceProgress, ScriptActivityEvent, ScriptPenalty, LibraryFile
from .personnel_models import AdminAccess

class AuthorPreviewTests(TestCase):
    def setUp(self):
        users=get_user_model()
        self.admin=users.objects.create_user(username='author-preview-admin',is_staff=True)
        AdminAccess.objects.create(user=self.admin,grants={'training':'read'})
        self.employee=users.objects.create_user(username='author-preview-employee')
        self.script=Script.objects.create(title='Unpublished preview',is_published=False)
        self.stage=ScriptResource.objects.create(script=self.script,title='Draft PDF',kind='document',storage_key='preview.pdf',mime_type='application/pdf')
        self.quiz=ScriptResource.objects.create(script=self.script,title='Draft quiz',kind='test',quiz=[{'question':'Choose','options':['A','B'],'answer_index':1,'pass_percent':80}],ordering=1)
        self.client=APIClient();self.client.force_login(self.admin)
    def test_draft_content_and_answer_keys_available_only_to_authorized_admin_without_assignments(self):
        response=self.client.get('/api/admin/scripts/');self.assertEqual(response.status_code,200)
        script=next(s for s in response.data if s['id']==str(self.script.pk))
        self.assertFalse(script['is_published']);self.assertEqual(script['resources'][1]['quiz'][0]['answer_index'],1)
        self.assertFalse(ScriptAssignment.objects.exists());self.assertFalse(ScriptResourceProgress.objects.exists());self.assertFalse(ScriptActivityEvent.objects.exists());self.assertFalse(ScriptPenalty.objects.exists())
        self.assertEqual(self.client.post(f'/api/admin/scripts/{self.script.pk}/resources/',{'kind':'text','title':'Not allowed'},format='json').status_code,403)
        self.client.force_login(self.employee);self.assertEqual(self.client.get('/api/admin/scripts/').status_code,403)
        self.assertEqual(self.client.get(f'/api/scripts/resources/{self.stage.pk}/file/').status_code,404)
    def test_draft_files_can_render_same_origin_and_require_training_capability(self):
        with TemporaryDirectory() as root,override_settings(VIDEO_ROOT=root):
            Path(root,'preview.pdf').write_bytes(b'%PDF-1.4\n%%EOF')
            response=self.client.get(f'/api/scripts/resources/{self.stage.pk}/file/');self.assertEqual(response.status_code,200)
            self.assertEqual(response['X-Frame-Options'],'SAMEORIGIN');self.assertEqual(b''.join(response.streaming_content),b'%PDF-1.4\n%%EOF')
            asset=LibraryFile.objects.create(name='preview.pdf',kind='document',storage_key='preview.pdf',mime_type='application/pdf',file_size=15)
            response=self.client.get(f'/api/admin/files/{asset.pk}/content/');self.assertEqual(response.status_code,200);self.assertEqual(response['X-Frame-Options'],'SAMEORIGIN');response.close()
            AdminAccess.objects.filter(user=self.admin).update(grants={'accounts':'write'})
            self.assertEqual(self.client.get(f'/api/scripts/resources/{self.stage.pk}/file/').status_code,403)
            self.assertEqual(self.client.get(f'/api/admin/files/{asset.pk}/content/').status_code,403)

    def test_local_quiz_template_download_is_available_in_debug_only(self):
        from unittest.mock import patch
        import json
        with TemporaryDirectory() as root,patch('config.urls.FRONTEND_DIST',Path(root)):
            Path(root,'quiz-template.json').write_text('{"questions":[{"question":"Q","options":["A","B"],"answer_index":0}]}')
            with override_settings(DEBUG=True):
                response=self.client.get('/quiz-template.json');self.assertEqual(response.status_code,200)
                self.assertEqual(json.loads(b''.join(response.streaming_content))['questions'][0]['answer_index'],0)
            with override_settings(DEBUG=False):self.assertEqual(self.client.get('/quiz-template.json').status_code,404)

    def test_restricted_admin_retains_access_to_their_own_assigned_learning(self):
        AdminAccess.objects.filter(user=self.admin).update(grants={'assets':'read'})
        self.script.is_published=True;self.script.save()
        assignment=ScriptAssignment.objects.create(script=self.script,user=self.admin)
        progress=ScriptResourceProgress.objects.create(assignment=assignment,resource=self.stage,state='available')
        with TemporaryDirectory() as root,override_settings(VIDEO_ROOT=root):
            Path(root,'preview.pdf').write_bytes(b'%PDF-1.4\n%%EOF')
            response=self.client.get(f'/api/scripts/resources/{self.stage.pk}/file/');self.assertEqual(response.status_code,200);response.close()
            progress.state='locked';progress.save()
            self.assertEqual(self.client.get(f'/api/scripts/resources/{self.stage.pk}/file/').status_code,403)
