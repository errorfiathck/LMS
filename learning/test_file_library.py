from .test_access_utils import grant_legacy_admin
from pathlib import Path
from tempfile import TemporaryDirectory
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase,override_settings
from django.core.cache import cache
from rest_framework.test import APIClient
from .models import LibraryFile,Script,ScriptResource

class FileLibraryTests(TestCase):
    def setUp(self):
        cache.clear();self.addCleanup(cache.clear)
        self.directory=TemporaryDirectory();self.addCleanup(self.directory.cleanup)
        self.override=override_settings(VIDEO_ROOT=Path(self.directory.name));self.override.enable();self.addCleanup(self.override.disable)
        self.admin=get_user_model().objects.create_user(username='library-admin',is_staff=True)
        grant_legacy_admin(self.admin)
        self.staff=get_user_model().objects.create_user(username='library-staff')
        self.client=APIClient();self.client.force_authenticate(self.admin)
        self.script=Script.objects.create(title='Library training')
    def upload(self,name='guide.pdf',data=b'%PDF-1.4\n%%EOF',kind='document'):
        return self.client.post('/api/admin/files/',{'kind':kind,'file':SimpleUploadedFile(name,data,content_type='application/pdf' if kind=='document' else 'application/octet-stream')},format='multipart')
    def test_upload_list_select_stream_and_reuse_after_script_delete(self):
        response=self.upload();self.assertEqual(response.status_code,201,response.data)
        asset=LibraryFile.objects.get();self.assertTrue(asset.storage_key.startswith('library/'))
        self.assertTrue((Path(self.directory.name)/asset.storage_key).is_file())
        self.assertEqual(self.client.get('/api/admin/files/?kind=document&search=guide').data[0]['id'],str(asset.pk))
        selected=self.client.post(f'/api/admin/scripts/{self.script.pk}/resources/',{'title':'PDF','kind':'document','library_file_id':str(asset.pk)},format='json')
        self.assertEqual(selected.status_code,201,selected.data)
        self.assertEqual(ScriptResource.objects.get().storage_key,asset.storage_key)
        preview=self.client.get(response.data['url'],HTTP_RANGE='bytes=0-3')
        self.assertEqual(preview.status_code,206);self.assertEqual(b''.join(preview.streaming_content),b'%PDF')
        self.assertEqual(preview['Cache-Control'],'private, no-store')
        with self.captureOnCommitCallbacks(execute=True): self.client.delete(f'/api/admin/scripts/{self.script.pk}/')
        self.assertTrue((Path(self.directory.name)/asset.storage_key).exists())
        self.assertEqual(self.client.get(response.data['url'],HTTP_RANGE='bytes=999-').status_code,416)
    def test_staff_cannot_browse_upload_or_read_library(self):
        response=self.upload();self.client.force_authenticate(self.staff)
        self.assertEqual(self.client.get('/api/admin/files/').status_code,403)
        self.assertEqual(self.upload().status_code,403)
        self.assertEqual(self.client.get(response.data['url']).status_code,403)
    def test_direct_resource_upload_invalid_kind_missing_file_and_bad_signature_rejected(self):
        result=self.client.post(f'/api/admin/scripts/{self.script.pk}/resources/',{'title':'No device upload','kind':'document','file':SimpleUploadedFile('x.txt',b'hello')},format='multipart')
        self.assertEqual(result.status_code,400)
        self.assertEqual(self.upload(data=b'fake').status_code,400)
        asset=self.upload().data
        wrong=self.client.post(f'/api/admin/scripts/{self.script.pk}/resources/',{'title':'Wrong type','kind':'audio','estimated_seconds':10,'library_file_id':asset['id']},format='json')
        self.assertEqual(wrong.status_code,400)
        item=LibraryFile.objects.get();(Path(self.directory.name)/item.storage_key).unlink()
        missing=self.client.post(f'/api/admin/scripts/{self.script.pk}/resources/',{'title':'Missing','kind':'document','library_file_id':asset['id']},format='json')
        self.assertEqual(missing.status_code,400)
        self.assertFalse(ScriptResource.objects.exists())
    def test_other_files_download_as_attachments_and_cannot_escape_root(self):
        response=self.upload(name='data.csv',data=b'a,b\n1,2',kind='other');self.assertEqual(response.status_code,201,response.data)
        download=self.client.get(response.data['url']);self.assertIn('attachment',download['Content-Disposition']);download.close()
        item=LibraryFile.objects.get();item.storage_key='../outside.csv';item.save()
        self.assertEqual(self.client.get(response.data['url']).status_code,404)
    def test_upload_requires_csrf_for_session_authentication(self):
        client=APIClient(enforce_csrf_checks=True);client.force_login(self.admin)
        result=client.post('/api/admin/files/',{'kind':'document','file':SimpleUploadedFile('x.txt',b'text')},format='multipart')
        self.assertEqual(result.status_code,403)
    def test_media_and_image_uploads_validate_content_and_filter_by_kind(self):
        samples=[('voice.mp3',b'ID3'+b'\x00'*20,'audio'),('clip.mp4',b'\x00\x00\x00\x18ftyp'+b'\x00'*20,'video'),('picture.png',b'\x89PNG\r\n\x1a\n'+b'\x00'*20,'image')]
        for name,data,kind in samples:
            response=self.upload(name=name,data=data,kind=kind)
            self.assertEqual(response.status_code,201,response.data)
            listing=self.client.get('/api/admin/files/',{'kind':kind}).data
            self.assertEqual(len(listing),1);self.assertEqual(listing[0]['name'],name)
    def test_assignment_uses_library_file_and_staff_can_stream_only_assigned_content(self):
        from .media_test_utils import video_bytes
        contents=video_bytes(10)
        asset=self.upload(name='clip.mp4',data=contents,kind='video').data
        result=self.client.post(f'/api/admin/scripts/{self.script.pk}/resources/',{'title':'Watch video','kind':'video','estimated_seconds':10,'library_file_id':asset['id']},format='json')
        self.assertEqual(result.status_code,201,result.data)
        self.client.force_authenticate(self.staff)
        self.assertEqual(self.client.get(f"/api/scripts/resources/{result.data['id']}/file/").status_code,404)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.post(f'/api/admin/scripts/{self.script.pk}/assign/',{'user_ids':[self.staff.pk]},format='json').status_code,200)
        self.client.force_authenticate(self.staff)
        response=self.client.get(f"/api/scripts/resources/{result.data['id']}/file/",HTTP_RANGE='bytes=0-3')
        self.assertEqual(response.status_code,206);self.assertEqual(b''.join(response.streaming_content),contents[:4])
    def test_remote_media_ranges_require_assignment(self):
        from email.message import Message
        from io import BytesIO
        from unittest.mock import patch
        from urllib.parse import urljoin
        from django.conf import settings
        from .models import ScriptResource

        contents = b'audio for playback'
        remote_url = urljoin(settings.DOWNLOAD_SERVER_URL, 'lesson.mp3')
        asset = LibraryFile.objects.create(name='lesson.mp3', kind='audio', mime_type='audio/mpeg',
            remote_url=remote_url, storage_key='remote/lesson', file_size=len(contents))
        resource = ScriptResource.objects.create(script=self.script, title='Remote audio',
            kind='audio', mime_type=asset.mime_type, storage_key=asset.storage_key)
        endpoint = f'/api/scripts/resources/{resource.pk}/file/'
        upstream = BytesIO(contents)
        upstream.status = 200
        upstream.headers = Message()
        upstream.headers['Content-Length'] = str(len(contents))

        with patch('learning.download_library.open_media_download', return_value=upstream) as load:
            self.client.force_authenticate(self.staff)
            self.assertEqual(self.client.get(endpoint, {'buffer': '1'}).status_code, 404)
            load.assert_not_called()

            self.client.force_authenticate(self.admin)
            response = self.client.post(f'/api/admin/scripts/{self.script.pk}/assign/',
                {'user_ids': [self.staff.pk]}, format='json')
            self.assertEqual(response.status_code, 200)
            self.client.force_authenticate(self.staff)
            response = self.client.get(endpoint, {'buffer': '1'})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response['Content-Type'], 'audio/mpeg')
            self.assertEqual(response['Cache-Control'], 'private, no-store')
            self.assertEqual(b''.join(response.streaming_content), contents)
            response.close()
            self.assertTrue(upstream.closed)
            load.assert_called_once_with(remote_url)

            remainder = BytesIO(contents[4:])
            remainder.status = 206
            remainder.headers = Message()
            remainder.headers['Content-Length'] = str(len(contents) - 4)
            remainder.headers['Content-Range'] = f'bytes 4-{len(contents) - 1}/{len(contents)}'
            load.return_value = remainder
            result = self.client.get(endpoint, HTTP_RANGE='bytes=4-')
            self.assertEqual(result.status_code, 206)
            self.assertEqual(result['Content-Range'], remainder.headers['Content-Range'])
            self.assertEqual(b''.join(result.streaming_content), contents[4:])
            result.close()
            load.assert_called_with(remote_url, 'bytes=4-')


    def test_delete_unused_file_removes_disk_and_catalog_and_audits(self):
        asset=self.upload().data;item=LibraryFile.objects.get();path=Path(self.directory.name)/item.storage_key
        endpoint=f"/api/admin/files/{asset['id']}/"
        self.assertEqual(self.client.delete(endpoint,{},format='json').status_code,400)
        self.assertTrue(path.exists())
        result=self.client.delete(endpoint,{'confirm':True},format='json')
        self.assertEqual(result.status_code,204);self.assertFalse(path.exists());self.assertFalse(LibraryFile.objects.exists())
        from .models import AuditLog
        self.assertTrue(AuditLog.objects.filter(action='library_file_deleted',object_id=asset['id']).exists())
        self.assertEqual(self.client.get(asset['url']).status_code,404)
    def test_used_file_cannot_be_deleted_and_staff_cannot_delete(self):
        asset=self.upload().data;item=LibraryFile.objects.get();path=Path(self.directory.name)/item.storage_key
        self.client.post(f'/api/admin/scripts/{self.script.pk}/resources/',{'title':'Use file','kind':'document','library_file_id':asset['id']},format='json')
        self.assertEqual(self.client.get('/api/admin/files/').data[0]['usage_count'],1)
        endpoint=f"/api/admin/files/{asset['id']}/"
        self.assertEqual(self.client.delete(endpoint,{'confirm':True},format='json').status_code,409)
        self.assertTrue(path.exists());self.assertTrue(LibraryFile.objects.exists())
        self.client.force_authenticate(self.staff)
        self.assertEqual(self.client.delete(endpoint,{'confirm':True},format='json').status_code,403)
    def test_delete_failure_preserves_catalog_and_missing_file_can_be_cleaned(self):
        from unittest.mock import patch
        asset=self.upload().data;endpoint=f"/api/admin/files/{asset['id']}/"
        with patch('pathlib.Path.unlink',side_effect=PermissionError()):
            self.assertEqual(self.client.delete(endpoint,{'confirm':True},format='json').status_code,503)
        self.assertTrue(LibraryFile.objects.exists())
        item=LibraryFile.objects.get();(Path(self.directory.name)/item.storage_key).unlink()
        self.assertEqual(self.client.delete(endpoint,{'confirm':True},format='json').status_code,204)

    def test_multiple_files_in_single_api_request_are_not_silently_discarded(self):
        response=self.client.post('/api/admin/files/',{'kind':'document','file':[SimpleUploadedFile('one.txt',b'one'),SimpleUploadedFile('two.txt',b'two')]},format='multipart')
        self.assertEqual(response.status_code,400)
        self.assertFalse(LibraryFile.objects.exists())

    def test_arbitrary_formats_and_extensionless_files_are_accepted(self):
        for name in ['archive.rar','backup.7z','design.psd','clip.mkv','program.exe','custom.unfamiliar','README']:
            with self.subTest(name=name):
                result=self.upload(name=name,data=b'arbitrary file content',kind='auto')
                self.assertEqual(result.status_code,201,result.data)
                self.assertEqual(result.data['name'],name)
                self.assertIn('preview_kind',result.data)
        asset=self.upload(name='package.custom',data=b'package contents',kind='auto').data
        selected=self.client.post(f'/api/admin/scripts/{self.script.pk}/resources/',{'title':'Custom file','library_file_id':asset['id']},format='json')
        self.assertEqual(selected.status_code,201,selected.data);self.assertEqual(selected.data['kind'],'document')

    def test_text_preview_is_inline_plain_text_and_download_remains_attachment(self):
        result=self.upload(name='notes.json',data=b'{"note":"<script>unsafe()</script>"}',kind='auto')
        self.assertEqual(result.status_code,201,result.data);self.assertEqual(result.data['preview_kind'],'text')
        response=self.client.get(result.data['preview_url']);self.assertTrue(response['Content-Type'].startswith('text/plain'));self.assertIn('inline',response['Content-Disposition']);response.close()
        response=self.client.get(result.data['url']+'?download=1');self.assertIn('attachment',response['Content-Disposition']);response.close()

    def test_active_file_formats_are_accepted_but_not_executed_even_with_ranges(self):
        for name in ['page.html','vector.svg','code.js']:
            result=self.upload(name=name,data=b'<script>window.bad=true</script>',kind='auto')
            self.assertEqual(result.status_code,201,result.data);self.assertEqual(result.data['preview_kind'],'other')
            for headers in [{},{'HTTP_RANGE':'bytes=0-7'}]:
                response=self.client.get(result.data['preview_url'],**headers)
                self.assertIn('attachment',response['Content-Disposition']);self.assertEqual(response['Content-Type'],'application/octet-stream');response.close()

    def test_media_preview_metadata_and_explicit_download(self):
        result=self.upload(name='clip.mov',data=b'media bytes',kind='auto');self.assertEqual(result.status_code,201,result.data)
        self.assertEqual(result.data['kind'],'video');self.assertEqual(result.data['preview_kind'],'video')
        response=self.client.get(result.data['preview_url'],HTTP_RANGE='bytes=0-4');self.assertEqual(response.status_code,206);self.assertEqual(response['Content-Type'],'video/quicktime');self.assertEqual(b''.join(response.streaming_content),b'media')
        response=self.client.get(result.data['url']+'?download=1');self.assertIn('attachment',response['Content-Disposition']);response.close()
