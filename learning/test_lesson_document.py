import json,base64
from django.test import SimpleTestCase
from rest_framework.exceptions import ValidationError
from .lesson_document import lesson_metrics,PREFIX
from .script_management import ResourceInput
class LessonDocumentTests(SimpleTestCase):
 def doc(self,blocks):return PREFIX+json.dumps(blocks)
 def test_plain_content_preserved(self):self.assertEqual(lesson_metrics('one two three'),(3,0))
 def test_structured_reading_time_excludes_metadata_and_counts_images(self):
  text=self.doc([{'type':'paragraph','text':'one two three'},{'type':'image','text':'','src':'https://example.com/image.png'}])
  s=ResourceInput(data={'title':'Lesson','kind':'text','text_content':text});self.assertTrue(s.is_valid(),s.errors);self.assertEqual(s.validated_data['estimated_seconds'],16)
 def test_empty_or_malformed_required_content_rejected(self):
  for text in [PREFIX+'broken',self.doc([]),self.doc([None]),self.doc([{'type':'script','text':'x'}]),self.doc([{'type':'paragraph','text':' '}])]:
   with self.subTest(text=text),self.assertRaises(ValidationError):lesson_metrics(text,True)
 def test_unsafe_or_missing_images_rejected(self):
  for src in ['','javascript:alert(1)','http://example.com/a.png','https://user:pass@example.com/a','data:image/svg+xml;base64,AAAA','data:image/png;base64,AAAA']:
   with self.subTest(src=src),self.assertRaises(ValidationError):lesson_metrics(self.doc([{'type':'image','text':'','src':src}]))
 def test_embedded_png_and_optional_empty_content(self):
  src='data:image/png;base64,'+'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII='
  self.assertEqual(lesson_metrics(self.doc([{'type':'image','text':'','src':src}]),True),(0,1));self.assertEqual(lesson_metrics(self.doc([])),(0,0))
 def test_document_limits(self):
  for blocks in [[{'type':'paragraph','text':'x'}]*301,[{'type':'paragraph','text':'x'*2000001}]]:
   with self.assertRaises(ValidationError):lesson_metrics(self.doc(blocks))
