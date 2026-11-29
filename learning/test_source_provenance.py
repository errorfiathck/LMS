from django.test import TestCase,override_settings
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .models import LibraryFile
from .test_access_utils import grant_legacy_admin

class SourceProvenanceTests(TestCase):
    def setUp(self):
        self.admin=get_user_model().objects.create_user(username='source-admin',is_staff=True)
        grant_legacy_admin(self.admin);self.client=APIClient();self.client.force_authenticate(self.admin)
    def asset(self,name,url,key):
        return LibraryFile.objects.create(name=name,kind='document',remote_url=url,storage_key=key,mime_type='application/pdf')
    @override_settings(DOWNLOAD_SERVER_URL='https://new.example.com/new-base/')
    def test_existing_remote_imports_keep_full_original_folder_and_host(self):
        nested=self.asset('same.pdf','https://dl.example.com/10k/chapter%201/same.pdf','remote/one')
        root=self.asset('same.pdf','https://dl.example.com/same.pdf','remote/two')
        persian=self.asset('درس.pdf','https://old.example.com/%D9%81%D8%B1%D9%88%D8%B4/lesson.pdf','remote/three')
        results={row['id']:row for row in self.client.get('/api/admin/files/').data}
        self.assertEqual(results[str(nested.pk)]['source_folder'],'public_html/10k/chapter 1')
        self.assertEqual(results[str(nested.pk)]['source_folder_name'],'chapter 1')
        self.assertEqual(results[str(nested.pk)]['source_path'],'public_html/10k/chapter 1/same.pdf')
        self.assertEqual(results[str(root.pk)]['source_folder'],'public_html')
        self.assertEqual(results[str(persian.pk)]['source_folder'],'public_html/فروش')
        self.assertEqual(results[str(persian.pk)]['source_host'],'old.example.com')
        self.assertNotIn('remote_url',results[str(nested.pk)])
    def test_local_uploads_do_not_expose_private_storage_paths_and_staff_cannot_list(self):
        item=self.asset('guide.pdf','','library/private/path/guide.pdf')
        response=self.client.get('/api/admin/files/')
        row=response.data[0];self.assertEqual(row['source'],'local')
        for key in ('source_folder','source_folder_name','source_path','source_host'):self.assertIsNone(row[key])
        self.assertNotIn(item.storage_key,str(response.data))
        staff=get_user_model().objects.create_user(username='source-staff');self.client.force_authenticate(staff)
        self.assertEqual(self.client.get('/api/admin/files/').status_code,403)
