from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .models import Script,ScriptResource,ScriptAssignment,ScriptResourceProgress

class StageArchiveTests(TestCase):
 def test_archive_preserves_results_and_reuse_creates_independent_stage(self):
  admin=get_user_model().objects.create_superuser(username='archive-admin')
  user=get_user_model().objects.create_user(username='archive-staff')
  c=APIClient();c.force_authenticate(admin)
  script=Script.objects.create(title='Source')
  stage=ScriptResource.objects.create(script=script,title='Lesson',kind='collection',text_content='Saved content')
  child=ScriptResource.objects.create(script=script,parent=stage,title='Audio',kind='audio',storage_key='private/lesson.m4a')
  assignment=ScriptAssignment.objects.create(script=script,user=user)
  progress=ScriptResourceProgress.objects.create(assignment=assignment,resource=stage,state='completed',quiz_score=90,quiz_answers=[0],page_seconds=50)
  response=c.post(f'/api/admin/script-resources/{stage.pk}/archive/',{},format='json',secure=True)
  self.assertEqual(response.status_code,200,response.data)
  self.assertFalse(script.resources.exists())
  progress.refresh_from_db();self.assertEqual((progress.quiz_score,progress.quiz_answers,progress.page_seconds),(90,[0],50))
  listing=c.get('/api/admin/stage-archives/',secure=True)
  self.assertEqual(listing.status_code,200)
  self.assertEqual(listing.data[0]['children'][0]['title'],'Audio')
  choices=c.get('/api/admin/stage-archives/?choices=1',secure=True)
  self.assertEqual(choices.status_code,200)
  self.assertEqual(set(choices.data[0]),{'id','title'})
  target=Script.objects.create(title='Target')
  response=c.post('/api/admin/stage-archives/',{'archive_id':str(stage.pk),'script_id':str(target.pk)},format='json',secure=True)
  self.assertEqual(response.status_code,201,response.data)
  copy=target.resources.get(parent__isnull=True);self.assertEqual(copy.text_content,'Saved content');self.assertNotEqual(copy.pk,stage.pk)
  self.assertFalse(copy.progress.exists())
  self.assertEqual(copy.children.get().storage_key,'private/lesson.m4a')
  self.assertFalse(ScriptResource.objects.filter(pk=child.pk).exists())
  self.assertTrue(ScriptResource.all_objects.filter(pk=child.pk).exists())
