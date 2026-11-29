from .test_access_utils import grant_legacy_admin
from pathlib import Path
from tempfile import TemporaryDirectory
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase,override_settings
from rest_framework.test import APIClient
from .models import Script,ScriptResource,ScriptAssignment,ScriptResourceProgress,ScriptActivityEvent,AuditLog

class ScriptManagementTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear();self.addCleanup(cache.clear)
        U=get_user_model()
        self.admin=U.objects.create_user(username='+989334754367',is_staff=True)
        grant_legacy_admin(self.admin)
        self.user=U.objects.create_user(username='+989121111111')
        self.client=APIClient();self.client.force_authenticate(self.admin)
        self.script=Script.objects.create(title='Onboarding',description='Original roadmap')
        self.resource=ScriptResource.objects.create(script=self.script,title='Read',kind='text',text_content='Original text',estimated_seconds=10)
    def assign(self):
        self.client.post(f'/api/admin/scripts/{self.script.pk}/assign/',{'user_ids':[self.user.pk]},format='json')
        return ScriptAssignment.objects.get(script=self.script,user=self.user)
    def test_visible_edit_actions_can_save_metadata_of_assigned_script(self):
        assignment=self.assign()
        progress=ScriptResourceProgress.objects.get(assignment=assignment,resource=self.resource)
        progress.engaged_seconds=5;progress.state='in_progress';progress.save()
        response=self.client.patch(f'/api/admin/scripts/{self.script.pk}/',{'title':'Updated','description':'New description','is_published':False},format='json')
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data['assignment_count'],1)
        self.script.refresh_from_db();progress.refresh_from_db()
        self.assertEqual(self.script.title,'Updated');self.assertFalse(self.script.is_published)
        self.assertEqual(progress.engaged_seconds,5)
        self.assertTrue(AuditLog.objects.filter(action='script_updated',object_id=str(self.script.pk)).exists())
    def test_draft_text_and_quiz_are_fully_editable_and_answer_keys_stay_admin_only(self):
        result=self.client.patch(f'/api/admin/script-resources/{self.resource.pk}/',{'title':'Knowledge check','kind':'test','quiz':[{'question':'Ready?','options':['Yes','No'],'answer_index':1,'pass_percent':60}]},format='json')
        self.assertEqual(result.status_code,200,result.data)
        admin=self.client.get(f'/api/admin/scripts/{self.script.pk}/').data
        self.assertEqual(admin['resources'][0]['quiz'][0]['answer_index'],1)
        self.assign();self.client.force_authenticate(self.user)
        staff=self.client.get('/api/scripts/').data[0]
        self.assertNotIn('answer_index',staff['resources'][0]['quiz'][0])
    def test_revised_copy_has_independent_resources_and_no_assignments_or_progress(self):
        assignment=self.assign()
        response=self.client.post(f'/api/admin/scripts/{self.script.pk}/clone/',{},format='json')
        self.assertEqual(response.status_code,201,response.data)
        clone=Script.objects.get(pk=response.data['id'])
        self.assertFalse(clone.is_published);self.assertEqual(clone.assignments.count(),0)
        resource=clone.resources.get()
        self.assertNotEqual(resource.pk,self.resource.pk)
        self.assertEqual(resource.text_content,self.resource.text_content)
        edited=self.client.patch(f'/api/admin/script-resources/{resource.pk}/',{'text_content':'Revised text'},format='json')
        self.assertEqual(edited.status_code,200)
        self.resource.refresh_from_db();self.assertEqual(self.resource.text_content,'Original text')
        self.assertTrue(ScriptResourceProgress.objects.filter(assignment=assignment).exists())
    def test_assigned_curriculum_remains_protected_from_draft_edit_endpoints(self):
        self.assign()
        self.assertEqual(self.client.patch(f'/api/admin/script-resources/{self.resource.pk}/',{'title':'Changed'},format='json').status_code,200)
        self.assertEqual(self.client.delete(f'/api/admin/script-resources/{self.resource.pk}/').status_code,409)
    def test_delete_assigned_draft_preserves_records_and_other_scripts(self):
        assignment=self.assign()
        ScriptActivityEvent.objects.create(assignment=assignment,resource=self.resource,action='open')
        other=Script.objects.create(title='Keep this')
        other_assignment=ScriptAssignment.objects.create(script=other,user=self.user)
        self.assertEqual(self.client.delete(f'/api/admin/scripts/{self.script.pk}/').status_code,409)
        self.script.is_published=False;self.script.save()
        response=self.client.delete(f'/api/admin/scripts/{self.script.pk}/')
        self.assertEqual(response.status_code,204)
        self.assertFalse(Script.objects.filter(pk=self.script.pk).exists())
        self.assertTrue(ScriptAssignment.objects.filter(pk=assignment.pk).exists())
        self.assertTrue(ScriptResourceProgress.objects.filter(assignment_id=assignment.pk).exists())
        self.assertTrue(ScriptActivityEvent.objects.filter(assignment_id=assignment.pk,action='open').exists())
        self.assertTrue(ScriptAssignment.objects.filter(pk=other_assignment.pk).exists())
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())
        self.assertTrue(AuditLog.objects.filter(action='script_archived',object_id=str(self.script.pk)).exists())
    def test_shared_private_file_survives_source_delete_until_last_copy_is_deleted(self):
        with TemporaryDirectory() as directory,override_settings(VIDEO_ROOT=Path(directory)):
            path=Path(directory)/'guide.txt';path.write_text('private training')
            self.resource.kind='document';self.resource.storage_key='guide.txt';self.resource.mime_type='text/plain';self.resource.save()
            response=self.client.post(f'/api/admin/scripts/{self.script.pk}/clone/',{},format='json')
            clone=Script.objects.get(pk=response.data['id'])
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.client.delete(f'/api/admin/scripts/{self.script.pk}/').status_code,204)
            self.assertTrue(path.exists())
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.client.delete(f'/api/admin/scripts/{clone.pk}/').status_code,204)
            self.assertFalse(path.exists())
    def test_file_replacement_validates_before_save_and_cleans_old_upload(self):
        with TemporaryDirectory() as directory,override_settings(VIDEO_ROOT=Path(directory)):
            old=Path(directory)/'old.txt';old.write_text('old file')
            self.resource.kind='document';self.resource.storage_key='old.txt';self.resource.mime_type='text/plain';self.resource.save()
            invalid=self.client.patch(f'/api/admin/script-resources/{self.resource.pk}/',{'file':SimpleUploadedFile('bad.pdf',b'not a PDF',content_type='application/pdf')},format='multipart')
            self.assertEqual(invalid.status_code,400);self.assertTrue(old.exists())
            with self.captureOnCommitCallbacks(execute=True):
                asset=self.client.post('/api/admin/files/',{'kind':'document','file':SimpleUploadedFile('new.txt',b'New document',content_type='text/plain')},format='multipart')
                saved=self.client.patch(f'/api/admin/script-resources/{self.resource.pk}/',{'title':'Updated file','library_file_id':asset.data['id']},format='json')
                self.assertEqual(saved.status_code,200,saved.data)
            self.resource.refresh_from_db()
            self.assertFalse(old.exists())
            self.assertEqual((Path(directory)/self.resource.storage_key).read_bytes(),b'New document')
    def test_malformed_updates_do_not_mutate_content_or_create_files(self):
        self.assertEqual(self.client.patch(f'/api/admin/scripts/{self.script.pk}/',{'title':' '},format='json').status_code,400)
        self.assertEqual(self.client.post('/api/admin/scripts/',{'title':'x'*201},format='json').status_code,400)
        self.assertEqual(self.client.patch(f'/api/admin/script-resources/{self.resource.pk}/',{'text_content':''},format='json').status_code,400)
        self.assertEqual(self.client.patch(f'/api/admin/script-resources/{self.resource.pk}/',{'kind':'test','quiz':[{'question':'?','options':['A','B'],'answer_index':-1}]},format='json').status_code,400)
        self.resource.refresh_from_db();self.assertEqual(self.resource.kind,'text')
        self.assertEqual(self.resource.text_content,'Original text')
    def test_filtered_performance_does_not_hide_staff_assigned_to_other_scripts(self):
        self.assign()
        other=Script.objects.create(title='Other')
        ScriptAssignment.objects.create(script=other,user=self.user)
        result=self.client.get(f'/api/admin/script-performance/?script_id={other.pk}')
        self.assertEqual(len(result.data),1)
        self.assertEqual(result.data[0]['script_id'],str(other.pk))
        self.assertEqual(self.client.get('/api/admin/script-performance/?script_id=bad').status_code,400)
    def test_mutations_are_admin_only_and_require_csrf(self):
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.delete(f'/api/admin/scripts/{self.script.pk}/').status_code,403)
        self.assertEqual(self.client.post(f'/api/admin/scripts/{self.script.pk}/clone/',{},format='json').status_code,403)
        secure=APIClient(enforce_csrf_checks=True);secure.force_login(self.admin)
        self.assertEqual(secure.patch(f'/api/admin/scripts/{self.script.pk}/',{'title':'No CSRF'},format='json').status_code,403)
        secure.get('/api/auth/csrf/')
        self.assertEqual(secure.patch(f'/api/admin/scripts/{self.script.pk}/',{'title':'Valid edit'},format='json',HTTP_X_CSRFTOKEN=secure.cookies['csrftoken'].value).status_code,200)

    def test_new_stage_is_appended_after_deletions_without_duplicate_ordering(self):
        second=ScriptResource.objects.create(script=self.script,title='Second',kind='text',text_content='Second content',ordering=5)
        self.client.delete(f'/api/admin/script-resources/{self.resource.pk}/')
        response=self.client.post(f'/api/admin/scripts/{self.script.pk}/resources/',{'title':'New last stage','kind':'text','text_content':'New content'},format='json')
        self.assertEqual(response.status_code,201,response.data)
        self.assertEqual(response.data['ordering'],6)
        self.assertEqual(list(self.script.resources.values_list('title',flat=True)),['Second','New last stage'])

    def test_saved_answer_keys_grade_each_question_and_gate_next_stage(self):
        questions=[{'question':'First','options':['A','B','C'],'answer_index':2,'pass_percent':100},
                   {'question':'Second','options':['X','Y'],'answer_index':1,'pass_percent':100}]
        saved=self.client.patch(f'/api/admin/script-resources/{self.resource.pk}/',{'kind':'test','quiz':questions},format='json')
        self.assertEqual(saved.status_code,200,saved.data)
        next_stage=ScriptResource.objects.create(script=self.script,title='Next',kind='text',text_content='After passing',ordering=1)
        assignment=self.assign()
        self.client.force_authenticate(self.user)
        endpoint=f'/api/scripts/{assignment.pk}/resources/{self.resource.pk}/activity/'
        self.client.post(f'/api/scripts/{assignment.pk}/acknowledge/',{},format='json')
        import uuid
        for answers in ([2,0],):
            key=str(uuid.uuid4());self.client.post(endpoint,{'action':'quiz_start','attempt_id':key},format='json')
            result=self.client.post(endpoint,{'action':'quiz_submit','answers':answers,'attempt_id':key},format='json')
            self.assertEqual(result.status_code,200,result.data)
            self.assertFalse(result.data['passed'])
            self.assertEqual(result.data['score'],33.33)
            self.assertEqual(ScriptResourceProgress.objects.get(assignment=assignment,resource=next_stage).state,'locked')
        key=str(uuid.uuid4());self.client.post(endpoint,{'action':'quiz_start','attempt_id':key},format='json')
        result=self.client.post(endpoint,{'action':'quiz_submit','answers':[2,1],'attempt_id':key},format='json')
        self.assertTrue(result.data['passed']);self.assertEqual(result.data['score'],100)
        progress=ScriptResourceProgress.objects.get(assignment=assignment,resource=self.resource)
        self.assertEqual(progress.quiz_answers,[2,1]);self.assertEqual(progress.quiz_score,100)
        self.assertEqual(progress.state,'completed')
        self.assertEqual(ScriptResourceProgress.objects.get(assignment=assignment,resource=next_stage).state,'available')
        self.assertTrue(ScriptActivityEvent.objects.filter(assignment=assignment,action='quiz_failed').exists())
        self.assertTrue(ScriptActivityEvent.objects.filter(assignment=assignment,action='quiz_passed').exists())

    def test_quiz_requires_explicit_valid_answer_key_for_every_question(self):
        for key in (None,-1,2,True,'1'):
            question={'question':'Choose','options':['A','B']}
            if key is not None: question['answer_index']=key
            response=self.client.patch(f'/api/admin/script-resources/{self.resource.pk}/',{'kind':'test','quiz':[question]},format='json')
            self.assertEqual(response.status_code,400,response.data)
        self.resource.refresh_from_db();self.assertEqual(self.resource.kind,'text')

    def test_resource_type_is_inferred_from_selected_library_file(self):
        with TemporaryDirectory() as directory,override_settings(VIDEO_ROOT=Path(directory)):
            from .media_test_utils import wav_bytes
            asset=self.client.post('/api/admin/files/',{'kind':'audio','file':SimpleUploadedFile('voice.wav',wav_bytes(60),content_type='audio/wav')},format='multipart')
            self.assertEqual(asset.status_code,201,asset.data)
            url=f'/api/admin/scripts/{self.script.pk}/resources/'
            response=self.client.post(url,{'title':'Listen','library_file_id':asset.data['id'],'estimated_seconds':60},format='json')
            self.assertEqual(response.status_code,201,response.data)
            self.assertEqual(response.data['kind'],'audio')
            invalid=self.client.post(url,{'title':'Listen','library_file_id':asset.data['id'],'estimated_seconds':0},format='json')
            self.assertEqual(invalid.status_code,201)
            self.assertEqual(ScriptResource.objects.get(pk=invalid.data['id']).estimated_seconds,60)
            updated=self.client.patch(f'/api/admin/script-resources/{self.resource.pk}/',{'library_file_id':asset.data['id'],'estimated_seconds':60},format='json')
            self.assertEqual(updated.status_code,200,updated.data)
            self.resource.refresh_from_db()
            self.assertEqual(self.resource.kind,'audio')

    def test_quiz_template_can_be_saved_and_invalid_import_is_rejected(self):
        import json
        template=json.loads((Path(__file__).resolve().parent.parent/'frontend/public/quiz-template.json').read_text())
        questions=[dict(q,pass_percent=template['pass_percent']) for q in template['questions']]
        endpoint=f'/api/admin/scripts/{self.script.pk}/resources/'
        response=self.client.post(endpoint,{'title':'Imported quiz','quiz':questions},format='json')
        self.assertEqual(response.status_code,201,response.data)
        self.assertEqual(response.data['kind'],'test')
        self.assertEqual(ScriptResource.objects.get(pk=response.data['id']).quiz,questions)
        questions[0]['answer_index']=True
        invalid=self.client.post(endpoint,{'title':'Invalid quiz','quiz':questions},format='json')
        self.assertEqual(invalid.status_code,400)
        self.assertEqual(self.script.resources.filter(kind='test').count(),1)

    def test_assigned_reorder_preserves_completion_and_checkpoints_without_messages(self):
        from .models import DirectMessage
        from django.utils import timezone

        future = ScriptResource.objects.create(script=self.script, title='Future', kind='text', ordering=2)
        current = ScriptResource.objects.create(script=self.script, title='Current', kind='text', ordering=1)
        assignment = self.assign()
        assignment.acknowledged_at = timezone.now()
        assignment.save(update_fields=['acknowledged_at'])
        completed = assignment.progress.get(resource=self.resource)
        completed.state = 'completed'
        completed.completed_at = timezone.now()
        completed.save()
        active = assignment.progress.get(resource=current)
        active.state = 'in_progress'
        active.started_at = timezone.now()
        active.position_seconds = 45
        active.engaged_seconds = 52
        active.save()
        before = [str(r.pk) for r in (self.resource, current, future)]
        after = [str(r.pk) for r in (future, current, self.resource)]
        url = f'/api/admin/scripts/{self.script.pk}/reorder/'
        payload = {'resource_ids': after, 'previous_resource_ids': before}
        messages = DirectMessage.objects.count()

        self.assertEqual(self.client.post(url, payload, format='json').status_code, 409)
        payload['preserve_progress'] = True
        response = self.client.post(url, payload, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual([r['id'] for r in response.data['resources']], after)
        self.assertEqual(self.client.post(url, payload, format='json').status_code, 409)
        active.refresh_from_db()
        completed.refresh_from_db()
        self.assertEqual((active.state, active.position_seconds, active.engaged_seconds), ('locked', 45, 52))
        self.assertEqual(completed.state, 'completed')
        self.assertIsNotNone(completed.completed_at)
        self.assertEqual(assignment.progress.get(resource=future).state, 'available')
        self.assertEqual(DirectMessage.objects.count(), messages)
        self.assertFalse(assignment.activity_events.filter(action='step_update_required').exists())
        self.client.force_authenticate(self.user)
        result = self.client.post(f'/api/scripts/{assignment.pk}/resources/{future.pk}/activity/', {'action':'skip', 'confirmed':True}, format='json')
        self.assertEqual(result.status_code, 200, result.data)
        active.refresh_from_db()
        self.assertEqual((active.state, active.position_seconds), ('available', 45))
