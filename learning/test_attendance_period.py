from django.test import SimpleTestCase
from .attendance_period import period_cards
from .attendance_overview import Filters
from collections import defaultdict
class PeriodTests(SimpleTestCase):
 def test_counts_ties_leave_and_recorded_fee(self):
  people=[{'id':i,'name':str(i)} for i in [1,2,3]]
  days=defaultdict(list)
  for uid in [1,2]:
   days[uid]=[{'day':'2026-11-29','status':'late','attendance':{'entry':'2026-11-29T11:00:00+03:30','exit':None,'late_minutes':60,'minutes':0},'late_penalty_rials':5000,'leave':[]},{'day':'2026-11-30','status':'present','attendance':{'entry':'2026-11-30T10:00:00+03:30','exit':None,'minutes':0,'late_minutes':0},'leave':[{'id':'one','status':'approved','day_minutes':20,'start':'2026-11-30T12:00:00+03:30','end':'2026-11-30T12:20:00+03:30','title':'hourly'}]}]
  days[3]=[{'day':'2026-11-29','status':'absent','attendance':None,'leave':[]},{'day':'2026-11-30','status':'holiday','attendance':None,'leave':[]}]
  cards={c['key']:c for c in period_cards(people,days)}
  self.assertEqual(cards['present']['value'],2)
  self.assertEqual(cards['most_present']['value'],2)
  self.assertEqual({r['user_id'] for r in cards['best_punctual']['rows']},{1,2})
  self.assertEqual(cards['best_punctual']['value'],1)
  self.assertEqual(cards['late']['value'],2)
  self.assertEqual(cards['late']['rows'][0]['penalty_rials'],5000)
  self.assertEqual(len(cards['most_late']['rows']),2)
  self.assertEqual(cards['hourly']['value'],2)
  self.assertEqual(cards['full']['value'],0)
  self.assertEqual(cards['absent']['value'],1)
  self.assertEqual(cards['least_present']['rows'][0]['user_id'],3)
 def test_multi_month_valid_and_year_limit(self):
  self.assertTrue(Filters(data={'start':'2026-01-01','end':'2026-11-30'}).is_valid())
  self.assertFalse(Filters(data={'start':'2024-01-01','end':'2026-11-30'}).is_valid())
