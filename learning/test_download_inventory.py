import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch,MagicMock
from django.test import TestCase,override_settings,SimpleTestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .test_access_utils import grant_legacy_admin
from .models import LibraryFile

@override_settings(DOWNLOAD_SERVER_URL='https://dl.mrmahmoodi.com/',DOWNLOAD_SERVER_INDEX_URL='https://dl.mrmahmoodi.com/academy-index.php',DOWNLOAD_SERVER_INDEX_TOKEN='synthetic-token-for-inventory-tests-only')
class DownloadInventoryTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear();self.addCleanup(cache.clear)
        self.user=get_user_model().objects.create_user(username='inventory-admin',is_staff=True)
        grant_legacy_admin(self.user);self.client=APIClient();self.client.force_authenticate(self.user)
    def response(self,data):
        result=MagicMock();result.__enter__.return_value=result;result.read.return_value=json.dumps(data).encode();return result
    @patch('learning.download_library.build_opener')
    def test_authenticated_root_and_nested_folders_keep_public_paths_and_catalog_status(self,opener):
        opener.return_value.open.return_value=self.response({'path':'','entries':[{'name':'10k','is_folder':True},{'name':'Guide.pdf','is_folder':False}]})
        response=self.client.get('/api/admin/download-library/')
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data['source'],'private_index')
        self.assertEqual([e['path'] for e in response.data['entries']],['10k/','Guide.pdf'])
        req=opener.return_value.open.call_args.args[0]
        self.assertEqual(req.full_url,'https://dl.mrmahmoodi.com/academy-index.php?path=')
        self.assertEqual(req.get_header('Authorization'),'Bearer synthetic-token-for-inventory-tests-only')
        self.assertNotIn('synthetic-token',str(response.data))
        opener.return_value.open.return_value=self.response({'path':'10k/','entries':[{'name':'درس.mp4','is_folder':False},{'name':'Chapter 2','is_folder':True}]})
        response=self.client.get('/api/admin/download-library/',{'path':'10k/'})
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual({e['path'] for e in response.data['entries']},{'10k/درس.mp4','10k/Chapter 2/'})
        preview=self.client.get('/api/admin/download-library/preview/',{'path':'10k/درس.mp4'})
        self.assertEqual(preview.status_code,302);self.assertNotIn('public_html',preview['Location'])
    @patch('learning.download_library.build_opener')
    def test_empty_folder_is_success_and_malformed_or_unsafe_inventory_is_rejected(self,opener):
        opener.return_value.open.return_value=self.response({'path':'','entries':[]})
        self.assertEqual(self.client.get('/api/admin/download-library/').status_code,200)
        for data in ({'path':'other/','entries':[]},{'path':'','entries':[{'name':'../secret','is_folder':True}]},{'path':'','entries':[{'name':'.env','is_folder':False}]},{'path':'','entries':[{'name':'folder','is_folder':'yes'}]},[]):
            opener.return_value.open.return_value=self.response(data)
            self.assertEqual(self.client.get('/api/admin/download-library/').status_code,502)
    @patch('learning.download_library.build_opener')
    def test_traversal_and_invalid_configuration_never_send_the_token(self,opener):
        self.assertEqual(self.client.get('/api/admin/download-library/',{'path':'../'}).status_code,502)
        with override_settings(DOWNLOAD_SERVER_INDEX_URL='https://evil.invalid/index.php'):
            self.assertEqual(self.client.get('/api/admin/download-library/').status_code,502)
        with override_settings(DOWNLOAD_SERVER_INDEX_TOKEN=''):
            self.assertEqual(self.client.get('/api/admin/download-library/').status_code,502)
        opener.assert_not_called()
    def test_inventory_redirects_are_rejected(self):
        from .download_library import NoIndexRedirect,DownloadError
        with self.assertRaises(DownloadError):NoIndexRedirect().redirect_request(None,None,302,'',{},'https://dl.mrmahmoodi.com/elsewhere')

class DownloadIndexPHPTests(SimpleTestCase):
    def test_real_endpoint_enforces_token_and_lists_only_safe_direct_children(self):
        if not shutil.which('php'):self.skipTest('PHP not installed')
        source=Path(__file__).resolve().parent.parent/'deployment/download-index/academy-index.php'
        with TemporaryDirectory() as temp:
            base=Path(temp);root=base/'public_html';root.mkdir()
            shutil.copy(source,root/'academy-index.php')
            token='synthetic-php-index-token-at-least-32-characters'
            (base/'.academy-index-token').write_text(token)
            (root/'10k').mkdir();(root/'10k'/'درس.mp4').write_bytes(b'media')
            (root/'guide.pdf').write_bytes(b'pdf');(root/'.env').write_text('private');(root/'config.php').write_text('private')
            (root/'escape').symlink_to(base,target_is_directory=True)
            def run(path='',authorization=None):
                env={**os.environ,'INVENTORY_TEST_PATH':path,'INVENTORY_TEST_AUTH':authorization or ''}
                code='$_GET["path"]=getenv("INVENTORY_TEST_PATH"); $_SERVER["HTTP_AUTHORIZATION"]=getenv("INVENTORY_TEST_AUTH"); $_SERVER["REQUEST_METHOD"]="GET"; include '+json.dumps(str(root/'academy-index.php'))+';'
                result=subprocess.run(['php','-r',code],env=env,capture_output=True,text=True,check=True)
                return json.loads(result.stdout)
            self.assertIn('error',run())
            result=run(authorization='Bearer '+token)
            self.assertEqual({e['name'] for e in result['entries']},{'10k','guide.pdf'})
            self.assertEqual(run('10k/','Bearer '+token)['entries'],[{'name':'درس.mp4','is_folder':False}])
            self.assertIn('error',run('../','Bearer '+token))
            self.assertIn('error',run('escape/','Bearer '+token))
            self.assertIn('error',run('.hidden/','Bearer '+token))
