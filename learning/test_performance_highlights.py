from django.test import SimpleTestCase
from .performance_highlights import performance_highlight,combine_highlights
class PerformanceHighlightsTests(SimpleTestCase):
 def test_boundaries_and_incomplete_evidence(self):
  self.assertEqual(performance_highlight(),'not_started')
  self.assertEqual(performance_highlight(started=True),'neutral')
  self.assertEqual(performance_highlight(started=True,average=74.99),'poor')
  self.assertEqual(performance_highlight(started=True,average=75),'good')
  self.assertEqual(performance_highlight(completed=True,average=50),'poor')
  self.assertEqual(performance_highlight(completed=True,average=90),'good')
  self.assertEqual(performance_highlight(started=True,failed=True,average=90),'poor')
 def test_multiple_scripts_not_mislabeled(self):
  self.assertEqual(combine_highlights(['good','poor']),'poor')
  self.assertEqual(combine_highlights(['good','not_started']),'neutral')
  self.assertEqual(combine_highlights(['not_started','not_started']),'not_started')
