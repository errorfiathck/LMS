from .test_access_utils import grant_legacy_admin
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch,MagicMock
from urllib.error import URLError
from django.test import TestCase,override_settings
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .models import LibraryFile,Script,ScriptResource,ScriptAssignment,ScriptResourceProgress
from .download_library import approved_url,DownloadError,SafeRedirect

@override_settings(DOWNLOAD_SERVER_URL='https://dl.mrmahmoodi.com/')
class DownloadLibraryTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear();self.addCleanup(cache.clear)
        U=get_user_model();self.admin=U.objects.create_user(username='download-admin',is_staff=True);self.user=U.objects.create_user(username='download-user');self.client=APIClient();self.client.force_authenticate(self.admin)
        grant_legacy_admin(self.admin)
    def response(self,body=b'',headers=None):
        result=MagicMock();result.__enter__.return_value=result;result.read.return_value=body;result.headers=headers or {};return result
    @patch('learning.download_library.fetch')
    def test_tree_lists_immediate_folders_and_files_and_rejects_external_links(self,fetch):
        fetch.return_value=self.response(b'<title>Index of /</title><a href="course/">Course</a><a href="guide.pdf">PDF</a><a href="https://evil.invalid/a.mp4">bad</a><a href="?C=N">sort</a>')
        response=self.client.get('/api/admin/download-library/')
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual([e['path'] for e in response.data['entries']],['course/','guide.pdf'])
        self.assertTrue(response.data['entries'][0]['is_folder'])
        fetch.return_value=self.response(b'<title>Index of /course/</title><a href="../">up</a><a href="clip.mp4">Video</a>')
        nested=self.client.get('/api/admin/download-library/',{'path':'course/'})
        self.assertEqual([e['path'] for e in nested.data['entries']],['course/clip.mp4'])
    @patch('learning.download_library.fetch')
    def test_import_is_idempotent_and_private_catalog_access_is_enforced(self,fetch):
        fetch.return_value=self.response(headers={'Content-Type':'video/mp4','Content-Length':'1234'})
        first=self.client.post('/api/admin/download-library/import/',{'path':'course/clip.mp4'},format='json')
        self.assertEqual(first.status_code,201,first.data)
        self.assertEqual(first.data['source'],'download')
        self.assertEqual(self.client.post('/api/admin/download-library/import/',{'path':'course/clip.mp4'},format='json').status_code,200)
        self.assertEqual(LibraryFile.objects.count(),1)
        asset=LibraryFile.objects.get();self.assertEqual(asset.remote_url,'https://dl.mrmahmoodi.com/course/clip.mp4')
        self.assertEqual(self.client.get(first.data['url']).status_code,302)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get('/api/admin/download-library/').status_code,403)
        self.assertEqual(self.client.get(first.data['url']).status_code,403)
    def test_paths_redirects_and_credentials_cannot_escape_the_download_host(self):
        for url in ('http://dl.mrmahmoodi.com/file.pdf','https://evil.invalid/a','https://dl.mrmahmoodi.com:444/a','https://u:p@dl.mrmahmoodi.com/a','https://dl.mrmahmoodi.com/../private','https://dl.mrmahmoodi.com/%2e%2e/private','https://dl.mrmahmoodi.com/%252e%252e/private'):
            with self.assertRaises(DownloadError):approved_url(url)
        with self.assertRaises(DownloadError):SafeRedirect().redirect_request(None,None,302,'',{},'https://evil.invalid/a')
    @patch('learning.download_library.build_opener')
    def test_expired_certificate_has_actionable_error_and_is_not_bypassed(self,opener):
        opener.return_value.open.side_effect=URLError('CERTIFICATE_VERIFY_FAILED certificate has expired')
        response=self.client.get('/api/admin/download-library/')
        self.assertEqual(response.status_code,502);self.assertIn('گواهی HTTPS',response.data['detail'])
        self.assertEqual(opener.return_value.open.call_count,1)
    @patch('learning.download_library.fetch')
    def test_remote_catalog_deletion_does_not_delete_host_files(self,fetch):
        fetch.return_value=self.response(headers={'Content-Type':'application/pdf'})
        asset=self.client.post('/api/admin/download-library/import/',{'path':'guide.pdf'},format='json').data
        fetch.reset_mock()
        self.assertEqual(self.client.delete(f"/api/admin/files/{asset['id']}/",{'confirm':True},format='json').status_code,204)
        fetch.assert_not_called()

    @patch('learning.download_library.fetch')
    def test_audio_webm_keeps_its_type_and_catalog_status(self,fetch):
        fetch.return_value=self.response(headers={'Content-Type':'audio/webm','Content-Length':'200'})
        response=self.client.post('/api/admin/download-library/import/',{'path':'voice.webm'},format='json')
        self.assertEqual(response.data['kind'],'audio')
        self.assertEqual(LibraryFile.objects.get().mime_type,'audio/webm')
        fetch.return_value=self.response(b'<title>Index of /</title><a href="voice.webm">voice</a>')
        self.assertTrue(self.client.get('/api/admin/download-library/').data['entries'][0]['in_library'])

    def test_preview_validates_host_path_and_requires_admin(self):
        result=self.client.get('/api/admin/download-library/preview/',{'path':'آموزش/video.mp4'})
        self.assertEqual(result.status_code,302)
        self.assertTrue(result['Location'].startswith('https://dl.mrmahmoodi.com/'))
        self.assertEqual(result['Cache-Control'],'private, no-store')
        self.assertEqual(self.client.get('/api/admin/download-library/preview/',{'path':'../private'}).status_code,400)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get('/api/admin/download-library/preview/',{'path':'video.mp4'}).status_code,403)

    @patch('learning.download_library.fetch')
    def test_encoded_special_filename_does_not_break_directory_listing(self,fetch):
        fetch.return_value=self.response(b'<title>Index of /</title><a href="guide%23final.pdf">PDF</a><a href="question%3F.pdf">PDF</a>')
        response=self.client.get('/api/admin/download-library/')
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual({e['path'] for e in response.data['entries']},{'guide#final.pdf','question?.pdf'})
        fetch.return_value=self.response(headers={'Content-Type':'application/pdf','Content-Length':'100'})
        imported=self.client.post('/api/admin/download-library/import/',{'path':'guide#final.pdf'},format='json')
        self.assertEqual(imported.status_code,201,imported.data)
        self.assertTrue(LibraryFile.objects.get().remote_url.endswith('guide%23final.pdf'))

    @patch('learning.download_library.fetch')
    def test_hidden_root_allows_known_subfolder_and_direct_file_import(self,fetch):
        fetch.return_value=self.response(b'')
        root=self.client.get('/api/admin/download-library/')
        self.assertEqual(root.status_code,502)
        self.assertIn('مسیر مستقیم',root.data['detail'])
        fetch.return_value=self.response(b'<title>Index of /courses/</title><a href="lesson.pdf">PDF</a>')
        folder=self.client.get('/api/admin/download-library/',{'path':'courses/'})
        self.assertEqual(folder.status_code,200)
        self.assertEqual(folder.data['entries'][0]['path'],'courses/lesson.pdf')
        fetch.return_value=self.response(headers={'Content-Type':'application/pdf','Content-Length':'300'})
        imported=self.client.post('/api/admin/download-library/import/',{'path':'courses/lesson.pdf'},format='json')
        self.assertEqual(imported.status_code,201)
        self.assertEqual(LibraryFile.objects.get().remote_url,'https://dl.mrmahmoodi.com/courses/lesson.pdf')

    @patch('learning.download_library.fetch')
    def test_direct_import_cannot_accept_external_urls_or_traversal(self,fetch):
        for path in ('https://example.com/a.pdf','../a.pdf','%2e%2e/a.pdf','/a.pdf'):
            result=self.client.post('/api/admin/download-library/import/',{'path':path},format='json')
            self.assertEqual(result.status_code,400)
        self.assertFalse(LibraryFile.objects.exists())
        fetch.assert_not_called()

    @patch('learning.download_library.fetch')
    def test_all_remote_formats_can_be_imported_and_preview_metadata_is_classified(self,fetch):
        fetch.return_value=self.response(headers={'Content-Type':'application/octet-stream','Content-Length':'100'})
        for name,kind,preview in [('design.psd','other','other'),('archive.rar','other','other'),('recording.mkv','video','video'),('README','other','other'),('notes.json','document','text')]:
            with self.subTest(name=name):
                response=self.client.post('/api/admin/download-library/import/',{'path':'course/'+name},format='json')
                self.assertEqual(response.status_code,201,response.data);self.assertEqual(response.data['kind'],kind);self.assertEqual(response.data['preview_kind'],preview)
        fetch.return_value=self.response(b'<title>Index of /</title><a href="movie.mov">Movie</a><a href="data.custom">Data</a>')
        entries=self.client.get('/api/admin/download-library/').data['entries']
        self.assertEqual({e['name']:e['preview_kind'] for e in entries},{'movie.mov':'video','data.custom':'other'})

class CollectionStageTests(TestCase):
    def setUp(self):
        self.directory=TemporaryDirectory();self.addCleanup(self.directory.cleanup);self.config=override_settings(VIDEO_ROOT=Path(self.directory.name));self.config.enable();self.addCleanup(self.config.disable)
        U=get_user_model();self.admin=U.objects.create_user(username='collection-admin',is_staff=True);self.user=U.objects.create_user(username='collection-learner')
        grant_legacy_admin(self.admin)
        self.client=APIClient();self.client.force_authenticate(self.admin);self.script=Script.objects.create(title='Multi-file training')
        self.assets=[]
        for index in range(2):
            key=f'file{index}.txt';(Path(self.directory.name)/key).write_text('Learning content')
            self.assets.append(LibraryFile.objects.create(name=key,kind='document',storage_key=key,mime_type='text/plain',file_size=16))
    def create(self):
        response=self.client.post(f'/api/admin/scripts/{self.script.pk}/resources/',{'title':'Two resources in one step','kind':'collection','items':[{'library_file_id':str(a.pk),'estimated_seconds':0} for a in self.assets]},format='json')
        self.assertEqual(response.status_code,201,response.data)
        return ScriptResource.objects.get(pk=response.data['id'])
    def test_collection_persists_order_edits_clones_and_reorders_as_one_stage(self):
        root=self.create();self.assertEqual(root.children.count(),2)
        data=self.client.get(f'/api/admin/scripts/{self.script.pk}/').data
        self.assertEqual(len(data['resources']),1);self.assertEqual(len(data['resources'][0]['children']),2)
        self.assertEqual(data['resources'][0]['children'][0]['library_file_id'],str(self.assets[0].pk))
        edit=self.client.patch(f'/api/admin/script-resources/{root.pk}/',{'items':[{'library_file_id':str(self.assets[1].pk),'estimated_seconds':12}]},format='json')
        self.assertEqual(edit.status_code,200,edit.data);self.assertEqual(root.children.get().storage_key,self.assets[1].storage_key)
        clone=self.client.post(f'/api/admin/scripts/{self.script.pk}/clone/',{},format='json')
        copied=Script.objects.get(pk=clone.data['id']);self.assertEqual(copied.resources.filter(parent__isnull=True).count(),1)
        self.assertEqual(copied.resources.filter(parent__isnull=False).count(),1)
    def test_children_track_independently_and_parent_cannot_be_completed_early(self):
        root=self.create();next_stage=ScriptResource.objects.create(script=self.script,title='Next step',kind='text',text_content='Next',ordering=1)
        self.client.post(f'/api/admin/scripts/{self.script.pk}/assign/',{'user_ids':[self.user.pk]},format='json')
        assignment=ScriptAssignment.objects.get(script=self.script);children=list(root.children.all());self.client.force_authenticate(self.user)
        def activity(resource,action):return self.client.post(f'/api/scripts/{assignment.pk}/resources/{resource.pk}/activity/',{'action':action},format='json')
        self.assertEqual(activity(root,'complete').status_code,400)
        self.assertEqual(activity(children[1],'open').status_code,403)
        self.assertEqual(activity(next_stage,'open').status_code,403)
        self.assertEqual(activity(children[0],'open').status_code,200)
        self.assertEqual(activity(children[0],'complete').status_code,200)
        self.assertEqual(ScriptResourceProgress.objects.get(assignment=assignment,resource=root).state,'in_progress')
        self.assertEqual(activity(children[1],'open').status_code,200)
        self.assertEqual(activity(children[1],'complete').status_code,200)
        self.assertEqual(ScriptResourceProgress.objects.get(assignment=assignment,resource=root).state,'completed')
        self.assertEqual(activity(next_stage,'open').status_code,200)
        payload=self.client.get('/api/scripts/').data[0];self.assertEqual(len(payload['resources']),2)
        self.assertEqual(payload['resources'][0]['children'][1]['state'],'completed')
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.patch(f'/api/admin/script-resources/{root.pk}/',{'title':'Frozen'},format='json').status_code,200)
        self.assertEqual(self.client.delete(f'/api/admin/files/{self.assets[0].pk}/',{'confirm':True},format='json').status_code,409)
    def test_invalid_duplicate_and_missing_files_do_not_create_partial_stage(self):
        for items in ([],[{'library_file_id':str(self.assets[0].pk)}]*2,[{'library_file_id':'not-a-uuid'}]):
            response=self.client.post(f'/api/admin/scripts/{self.script.pk}/resources/',{'title':'Bad','kind':'collection','items':items},format='json')
            self.assertEqual(response.status_code,400,response.data)
        self.assertFalse(self.script.resources.exists())

    @override_settings(DOWNLOAD_SERVER_URL='https://dl.mrmahmoodi.com/')
    def test_large_collection_has_no_fixed_file_count_cap(self):
        assets=LibraryFile.objects.bulk_create([LibraryFile(name=f'file-{i}.txt',kind='document',storage_key=f'remote/test-{i}',remote_url=f'https://dl.mrmahmoodi.com/batch/file-{i}.txt',mime_type='text/plain') for i in range(600)])
        result=self.client.post(f'/api/admin/scripts/{self.script.pk}/resources/',{'title':'Large collection','kind':'collection','items':[{'library_file_id':str(a.pk),'estimated_seconds':0} for a in assets]},format='json')
        self.assertEqual(result.status_code,201,result.data)
        payload=self.client.get(f'/api/admin/scripts/{self.script.pk}/').data
        self.assertEqual(len(payload['resources'][0]['children']),600)
    def test_media_child_enforces_its_own_watch_duration(self):
        from .media_test_utils import video_bytes
        first=self.assets[0];first.kind='video';first.mime_type='video/mp4';first.save()
        (Path(self.directory.name)/first.storage_key).write_bytes(video_bytes(5))
        result=self.client.post(f'/api/admin/scripts/{self.script.pk}/resources/',{'title':'Watch and read','kind':'collection','items':[{'library_file_id':str(first.pk),'estimated_seconds':5},{'library_file_id':str(self.assets[1].pk),'estimated_seconds':0}]},format='json')
        self.assertEqual(result.status_code,201,result.data)
        root=ScriptResource.objects.get(pk=result.data['id']);video=root.children.get(kind='video')
        self.client.post(f'/api/admin/scripts/{self.script.pk}/assign/',{'user_ids':[self.user.pk]},format='json')
        assignment=ScriptAssignment.objects.get(script=self.script);self.client.force_authenticate(self.user)
        url=f'/api/scripts/{assignment.pk}/resources/{video.pk}/activity/'
        self.assertEqual(self.client.post(url,{'action':'complete'},format='json').status_code,400)
        progress=ScriptResourceProgress.objects.get(assignment=assignment,resource=video)
        progress.engaged_seconds=4;progress.position_seconds=4;progress.save()
        self.assertEqual(self.client.post(url,{'action':'complete'},format='json').status_code,200)
        next_progress=ScriptResourceProgress.objects.get(assignment=assignment,resource=root.children.get(kind='document'))
        self.assertEqual(next_progress.state,'available')
        self.assertNotEqual(ScriptResourceProgress.objects.get(assignment=assignment,resource=root).state,'completed')

