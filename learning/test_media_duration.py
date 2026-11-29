from .test_access_utils import grant_legacy_admin
import io
import re
import struct
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from .media_duration import probe_duration, automatic_seconds, RemoteMedia, DurationError
from .media_test_utils import wav_bytes, video_bytes
from .models import LibraryFile, Script, ScriptResource, ScriptAssignment, ScriptResourceProgress


class MediaDurationTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear();self.addCleanup(cache.clear)
        self.directory=TemporaryDirectory();self.addCleanup(self.directory.cleanup)
        self.settings_override=override_settings(VIDEO_ROOT=Path(self.directory.name),DOWNLOAD_SERVER_URL='https://dl.example.com/')
        self.settings_override.enable();self.addCleanup(self.settings_override.disable)
        self.admin=get_user_model().objects.create_user(username='duration-admin',is_staff=True)
        grant_legacy_admin(self.admin)
        self.learner=get_user_model().objects.create_user(username='duration-learner')
        self.client=APIClient();self.client.force_authenticate(self.admin)
        self.script=Script.objects.create(title='Automatic duration')

    def asset(self,data=None,kind='audio',name='audio.wav'):
        Path(self.directory.name,name).write_bytes(wav_bytes(5) if data is None else data)
        return LibraryFile.objects.create(name=name,kind=kind,storage_key=name,mime_type='audio/wav' if kind=='audio' else 'video/mp4')

    def test_reads_real_mp4_webm_and_fractional_wav_and_caches_duration(self):
        for name,data,kind,seconds in [('clip.mp4',video_bytes(3),'video',3),('clip.webm',video_bytes(2,format='webm',codec='libvpx'),'video',2),('short.wav',wav_bytes(.5),'audio',.5)]:
            asset=self.asset(data,kind,name)
            self.assertAlmostEqual(probe_duration(asset),seconds,places=2)
            self.assertEqual(automatic_seconds(asset),int(seconds) if seconds>=1 else 1)
            asset.refresh_from_db();self.assertAlmostEqual(asset.duration_seconds,seconds,places=2)
            with patch('learning.media_duration.probe_duration',side_effect=AssertionError('Must reuse metadata')):
                automatic_seconds(asset)

    def test_api_ignores_manual_media_duration_and_uses_source_metadata(self):
        asset=self.asset()
        endpoint=f'/api/admin/scripts/{self.script.pk}/resources/'
        for supplied in (None,0,1,9000):
            values={'title':'Automatic audio','library_file_id':str(asset.pk)}
            if supplied is not None:values['estimated_seconds']=supplied
            response=self.client.post(endpoint,values,format='json')
            self.assertEqual(response.status_code,201,response.data)
            saved=ScriptResource.objects.get(pk=response.data['id'])
            self.assertEqual(saved.estimated_seconds,5);self.assertEqual(saved.source_duration_seconds,5)
        result=self.client.post(endpoint,{'title':'Collection','items':[{'library_file_id':str(asset.pk),'estimated_seconds':1}]},format='json')
        self.assertEqual(result.status_code,201,result.data)
        root=ScriptResource.objects.get(pk=result.data['id']);self.assertEqual(root.estimated_seconds,5)
        self.assertEqual(root.children.get().source_duration_seconds,5)

    def test_duration_endpoint_is_admin_only_and_does_not_trust_client_numbers(self):
        asset=self.asset();url=f'/api/admin/files/{asset.pk}/duration/'
        response=self.client.post(url,{'duration_seconds':1},format='json')
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data,{'duration_seconds':5.0,'estimated_seconds':5,'minimum_seconds':4.0})
        self.client.force_authenticate(self.learner)
        self.assertEqual(self.client.post(url,{},format='json').status_code,403)

    def test_short_clip_uses_fractional_threshold_and_upgrades_legacy_stage(self):
        asset=self.asset(wav_bytes(.5));resource=ScriptResource.objects.create(script=self.script,title='Short clip',kind='audio',storage_key=asset.storage_key,estimated_seconds=9000)
        self.client.post(f'/api/admin/scripts/{self.script.pk}/assign/',{'user_ids':[self.learner.pk]},format='json')
        assignment=ScriptAssignment.objects.get(script=self.script);self.client.force_authenticate(self.learner)
        endpoint=f'/api/scripts/{assignment.pk}/resources/{resource.pk}/activity/'
        opened=self.client.post(endpoint,{'action':'open'},format='json')
        self.assertEqual(opened.status_code,200,opened.data);self.assertAlmostEqual(opened.data['minimum_seconds'],.4)
        self.assertEqual(self.client.post(endpoint,{'action':'complete','duration_seconds':0},format='json').status_code,400)
        progress=ScriptResourceProgress.objects.get(assignment=assignment,resource=resource)
        progress.engaged_seconds=.4;progress.position_seconds=.4;progress.save()
        self.assertEqual(self.client.post(endpoint,{'action':'complete'},format='json').status_code,200)
        resource.refresh_from_db();self.assertEqual(resource.estimated_seconds,1)

    def test_unreadable_or_missing_media_cannot_create_zero_threshold_stage(self):
        asset=self.asset(b'RIFF1234WAVEbroken')
        result=self.client.post(f'/api/admin/scripts/{self.script.pk}/resources/',{'title':'Broken','library_file_id':str(asset.pk),'estimated_seconds':1},format='json')
        self.assertEqual(result.status_code,400,result.data);self.assertFalse(self.script.resources.exists())
        self.assertEqual(self.client.post(f'/api/admin/files/{asset.pk}/duration/',{},format='json').status_code,422)
        asset.storage_key='../outside.wav'
        with self.assertRaises(DurationError):probe_duration(asset)

    def test_remote_mp4_metadata_can_seek_to_tail_without_downloading_whole_video(self):
        data=video_bytes(2)
        # Put a large valid free atom before the trailing movie metadata.
        index=data.index(b'moov')-4
        data=data[:index]+struct.pack('>I4s',8_000_008,b'free')+b'\0'*8_000_000+data[index:]
        reads=[]
        def open_range(request,timeout):
            start,end=map(int,re.fullmatch(r'bytes=(\d+)-(\d+)',request.get_header('Range')).groups())
            end=min(end,len(data)-1);part=data[start:end+1];reads.append(len(part))
            response=io.BytesIO(part);response.status=206;response.headers={'Content-Range':f'bytes {start}-{end}/{len(data)}'}
            return response
        asset=LibraryFile(kind='video',remote_url='https://dl.example.com/clip.mp4')
        with patch('learning.media_duration.build_opener') as opener:
            opener.return_value.open.side_effect=open_range
            self.assertAlmostEqual(probe_duration(asset),2)
        self.assertLess(sum(reads),2_000_000)

    def test_remote_probe_rejects_unapproved_urls_and_unbounded_range_responses(self):
        from .download_library import DownloadError
        with self.assertRaises(DownloadError):RemoteMedia('https://other.example.com/file.mp4')
        response=io.BytesIO(b'bad');response.status=206;response.headers={'Content-Range':'bytes 1-3/10'}
        with patch('learning.media_duration.build_opener') as opener:
            opener.return_value.open.return_value=response
            with self.assertRaises(DurationError):RemoteMedia('https://dl.example.com/file.mp4')
        response=io.BytesIO(b'bad');response.status=200;response.headers={'Content-Length':'1000000000'}
        with patch('learning.media_duration.build_opener') as opener:
            opener.return_value.open.return_value=response
            with self.assertRaises(DurationError):RemoteMedia('https://dl.example.com/file.mp4')

    def test_existing_media_is_rechecked_when_the_source_file_changes(self):
        from .media_duration import sync_resource_duration
        asset=self.asset();automatic_seconds(asset)
        parent=ScriptResource.objects.create(script=self.script,title='Parent',kind='collection',estimated_seconds=5)
        resource=ScriptResource.objects.create(script=self.script,parent=parent,title='Audio',kind='audio',storage_key=asset.storage_key,estimated_seconds=5,source_duration_seconds=5)
        Path(self.directory.name,asset.storage_key).write_bytes(wav_bytes(10))
        self.assertEqual(sync_resource_duration(resource),10)
        resource.refresh_from_db();parent.refresh_from_db();asset.refresh_from_db()
        self.assertEqual(resource.source_duration_seconds,10)
        self.assertEqual(asset.duration_seconds,10)
        self.assertEqual(parent.estimated_seconds,10)

    def test_small_remote_media_without_range_support_is_detected(self):
        data=wav_bytes(.75)
        response=io.BytesIO(data);response.status=200;response.headers={'Content-Length':str(len(data))}
        asset=LibraryFile(kind='audio',remote_url='https://dl.example.com/voice.wav')
        with patch('learning.media_duration.build_opener') as opener:
            opener.return_value.open.return_value=response
            self.assertAlmostEqual(probe_duration(asset),.75)
        self.assertTrue(response.closed)

    def test_remote_deadline_stops_even_a_continuously_trickling_response(self):
        class SlowResponse(io.BytesIO):
            def read1(self,count=-1):return super().read1(1)
        response=SlowResponse(b'data');response.status=200;response.headers={'Content-Length':'4'}
        with patch('learning.media_duration.build_opener') as opener, patch('learning.media_duration.time.monotonic',side_effect=[0,0,0,21]):
            opener.return_value.open.return_value=response
            with self.assertRaises(DurationError):RemoteMedia('https://dl.example.com/video.mp4')
        self.assertTrue(response.closed)

    def test_broken_legacy_media_cannot_bypass_completion_with_zero_client_duration(self):
        asset=self.asset(b'RIFF1234WAVEbroken')
        resource=ScriptResource.objects.create(script=self.script,title='Unavailable media',kind='audio',storage_key=asset.storage_key,estimated_seconds=0)
        assigned=self.client.post(f'/api/admin/scripts/{self.script.pk}/assign/',{'user_ids':[self.learner.pk]},format='json')
        self.assertEqual(assigned.status_code,200,assigned.data)
        assignment=ScriptAssignment.objects.get(script=self.script);self.client.force_authenticate(self.learner)
        endpoint=f'/api/scripts/{assignment.pk}/resources/{resource.pk}/activity/'
        for action in ('open','complete'):
            result=self.client.post(endpoint,{'action':action,'duration_seconds':0,'estimated_seconds':0},format='json')
            self.assertEqual(result.status_code,503,result.data)
        progress=ScriptResourceProgress.objects.get(assignment=assignment,resource=resource)
        self.assertIsNone(progress.completed_at)
        self.assertNotEqual(progress.state,'completed')
