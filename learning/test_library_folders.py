from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .models import LibraryFolder,LibraryFile
class LibraryFolderTests(TestCase):
 def setUp(self):
  self.u=get_user_model().objects.create_superuser(username='+989120001234',password=None);self.c=APIClient();self.c.force_authenticate(self.u)
 def test_tree_rename_and_move_preserve_storage(self):
  self.assertEqual(self.c.post('/api/admin/library-folders/',{'path':'A/B'},format='json').status_code,200)
  f=LibraryFile.objects.create(name='v.mp4',kind='video',storage_key='library/test.mp4',folder_path='A/B')
  self.assertEqual(self.c.patch('/api/admin/library-folders/',{'path':'A','target':'C'},format='json').status_code,200)
  f.refresh_from_db();self.assertEqual(f.folder_path,'C/B');self.assertEqual(f.storage_key,'library/test.mp4')
  self.assertEqual(self.c.delete('/api/admin/library-folders/',{'path':'C'},format='json').status_code,400)
  self.assertEqual(self.c.patch(f'/api/admin/files/{f.pk}/folder/',{'path':''},format='json').status_code,200)
 def test_bad_paths_and_permissions(self):
  for path in ['../x','A/../B','A\\B','A//B','.secret']:
   self.assertEqual(self.c.post('/api/admin/library-folders/',{'path':path},format='json').status_code,400)
  self.c.force_authenticate(None);self.assertIn(self.c.get('/api/admin/library-folders/').status_code,[401,403])
