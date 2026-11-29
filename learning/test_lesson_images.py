import tempfile,base64,json
from django.test import TestCase,override_settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient
from .models import LessonImage,Script,ScriptResource,ScriptAssignment,ScriptResourceProgress
from .lesson_document import PREFIX,lesson_metrics
PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')
class LessonImageTests(TestCase):
 def setUp(self):
  root=tempfile.TemporaryDirectory();self.addCleanup(root.cleanup)
  settings=override_settings(VIDEO_ROOT=root.name);settings.enable();self.addCleanup(settings.disable)
  U=get_user_model();self.admin=U.objects.create_superuser(username='+989120008001',password=None);self.user=U.objects.create_user(username='+989120008002');self.other=U.objects.create_user(username='+989120008003')
  self.c=APIClient();self.c.force_authenticate(self.admin)
  response=self.c.post('/api/admin/lesson-images/',{'file':SimpleUploadedFile('image.png',PNG,content_type='image/png')},format='multipart');self.assertEqual(response.status_code,201,response.data);self.url=response.data['url']
  self.script=Script.objects.create(title='Private images',is_published=True)
  self.resource=ScriptResource.objects.create(script=self.script,kind='text',title='Lesson',text_content=PREFIX+json.dumps([{'type':'image','text':'Alt','src':self.url}]))
  self.assignment=ScriptAssignment.objects.create(script=self.script,user=self.user)
  self.progress=ScriptResourceProgress.objects.create(assignment=self.assignment,resource=self.resource,state='available')
 def get_image(self,status):
  response=self.c.get(self.url);self.assertEqual(response.status_code,status)
  if hasattr(response,'close'):response.close()
 def test_assigned_user_and_admin_access(self):
  self.get_image(200);self.c.force_authenticate(self.user);self.get_image(200);self.assertEqual(lesson_metrics(self.resource.text_content,True),(1,1))
 def test_other_user_and_anonymous_denied(self):
  self.c.force_authenticate(self.other);self.get_image(403);self.c.force_authenticate(None);self.assertIn(self.c.get(self.url).status_code,[401,403])
 def test_locked_unpublished_or_removed_reference_denied(self):
  self.c.force_authenticate(self.user);self.progress.state='locked';self.progress.save();self.get_image(403)
  self.progress.state='available';self.progress.save();self.script.is_published=False;self.script.save();self.get_image(403)
  self.script.is_published=True;self.script.save();self.resource.text_content='No image';self.resource.save();self.get_image(403)
 def test_upload_requires_admin_and_rejects_invalid_content(self):
  response=self.c.post('/api/admin/lesson-images/',{'file':SimpleUploadedFile('bad.png',b'invalid',content_type='image/png')},format='multipart');self.assertEqual(response.status_code,400)
  self.c.force_authenticate(self.user);self.assertEqual(self.c.post('/api/admin/lesson-images/',{},format='multipart').status_code,403);self.assertEqual(LessonImage.objects.count(),1)
