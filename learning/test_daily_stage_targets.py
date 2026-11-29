from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from .models import Script,ScriptAssignment,ScriptResource,ScriptResourceProgress,DailyStageRuleState,ScriptActivityEvent
from .personnel_models import PersonnelRecord
from .daily_stage_targets import synchronize,evaluate
from .script_policy import ScriptPolicyInput

class DailyTargetTests(TestCase):
 def setUp(self):
  self.now=datetime(2026,11,20,12,tzinfo=ZoneInfo('Asia/Tehran'))
  self.user=get_user_model().objects.create_user(username='09121113344')
  self.script=Script.objects.create(title='Daily course',is_published=True,learning_policy={'daily_target_enabled':True,'daily_target_stage':2})
  self.assignment=ScriptAssignment.objects.create(user=self.user,script=self.script)
  self.roots=[ScriptResource.objects.create(script=self.script,title=f'Stage {n}',kind='text',ordering=n) for n in [1,2,3]]
  DailyStageRuleState.objects.filter(assignment=self.assignment).delete()
  synchronize(self.assignment,self.now)
 def test_midnight_fine_and_idempotence(self):
  self.assertEqual(evaluate(self.assignment.pk,self.now+timedelta(days=1,hours=11)),0)
  midnight=(self.now+timedelta(days=2)).replace(hour=0)
  self.assertEqual(evaluate(self.assignment.pk,midnight),1)
  self.assertEqual(evaluate(self.assignment.pk,midnight),0)
  fine=PersonnelRecord.objects.get(kind='penalty')
  self.assertEqual(fine.amount,250)
  self.assertEqual(ScriptActivityEvent.objects.filter(action='daily_target_review').count(),1)
 def test_completion_after_deadline_does_not_erase_missed_day(self):
  deadline=(self.now+timedelta(days=2)).replace(hour=0)
  for root in self.roots[:2]:
   ScriptResourceProgress.objects.create(assignment=self.assignment,resource=root,state='completed',completed_at=deadline+timedelta(minutes=1))
  self.assertEqual(evaluate(self.assignment.pk,deadline+timedelta(hours=1)),1)
  self.assertEqual(evaluate(self.assignment.pk,deadline+timedelta(days=1)),0)
 def test_completed_target_and_archived_or_hidden_content(self):
  for root in self.roots[:2]:
   ScriptResourceProgress.objects.create(assignment=self.assignment,resource=root,state='completed',completed_at=self.now)
  self.assertEqual(evaluate(self.assignment.pk,self.now+timedelta(days=3)),0)
  self.assignment.visible_through=self.roots[0].pk;self.assignment.save()
  self.assertEqual(evaluate(self.assignment.pk,self.now+timedelta(days=4)),0)
 def test_individual_override_and_changed_rule_no_backcharge(self):
  self.assignment.learning_overrides={'policy':{'daily_target_fine':999,'daily_target_stage':1}}
  self.assignment.save();synchronize(self.assignment,self.now)
  self.assertEqual(evaluate(self.assignment.pk,self.now+timedelta(days=2)),1)
  self.assertEqual(PersonnelRecord.objects.get(kind='penalty').amount,999)
  self.assignment.learning_overrides={'policy':{'daily_target_enabled':False}};self.assignment.save()
  self.assertEqual(evaluate(self.assignment.pk,self.now+timedelta(days=10)),0)
 def test_leave_exemption_zero_fine_and_validation(self):
  day=self.now+timedelta(days=1)
  PersonnelRecord.objects.create(user=self.user,kind='leave',title='Leave',status='approved',occurred_at=day,ended_at=day+timedelta(minutes=20))
  self.assertEqual(evaluate(self.assignment.pk,self.now+timedelta(days=2)),0)
  self.assertEqual(ScriptActivityEvent.objects.get(action='daily_target_review').metadata['result'],'leave')
  form=ScriptPolicyInput(data={'daily_target_stage':0,'daily_target_fine':-1})
  self.assertFalse(form.is_valid())
 def test_repeat_daily_and_notifications_not_duplicated(self):
  from .models import Notification
  self.assertEqual(evaluate(self.assignment.pk,self.now+timedelta(days=3)),2)
  self.assertEqual(evaluate(self.assignment.pk,self.now+timedelta(days=3)),0)
  self.assertEqual(PersonnelRecord.objects.filter(kind='penalty').count(),2)
  self.assertEqual(Notification.objects.filter(user=self.user,kind='fine_recorded').count(),2)
 def test_zero_amount_only_reports_and_holiday_exemption(self):
  self.assignment.learning_overrides={'policy':{'daily_target_fine':0,'daily_target_skip_holidays':True}}
  self.assignment.save();synchronize(self.assignment,self.now)
  from unittest.mock import patch
  with patch('learning.attendance_holidays.is_holiday',return_value=True):
   self.assertEqual(evaluate(self.assignment.pk,self.now+timedelta(days=2)),0)
  self.assertEqual(ScriptActivityEvent.objects.get(action='daily_target_review').metadata['result'],'holiday')
  self.assertEqual(evaluate(self.assignment.pk,self.now+timedelta(days=3)),0)
  self.assertFalse(PersonnelRecord.objects.filter(kind='penalty').exists())
 def test_settings_endpoints_and_activity_details(self):
  from rest_framework.test import APIClient
  admin=get_user_model().objects.create_superuser(username='daily-admin')
  client=APIClient();client.force_authenticate(admin)
  url=f'/api/admin/scripts/{self.script.pk}/'
  response=client.patch(url,{'learning_policy':{'daily_target_enabled':True,'daily_target_stage':3,'daily_target_fine':750}},format='json')
  self.assertEqual(response.status_code,200,response.data)
  member=f'/api/admin/scripts/{self.script.pk}/members/{self.user.pk}/settings/'
  response=client.patch(member,{'revision':0,'policy':{'daily_target_stage':1,'daily_target_fine':300}},format='json')
  self.assertEqual(response.status_code,200,response.data)
  self.assertEqual(response.data['effective']['daily_target_fine'],300)
  self.assertEqual(response.data['effective']['daily_target_stage'],1)
  self.assignment.refresh_from_db()
  DailyStageRuleState.objects.filter(assignment=self.assignment).update(next_day=self.now.date()+timedelta(days=1))
  evaluate(self.assignment.pk,self.now+timedelta(days=2))
  response=client.get(f'/api/admin/users/{self.user.pk}/activity/')
  self.assertEqual(response.status_code,200,response.data)
  daily=next(r for r in response.data['results'] if r['action']=='daily_target_review')
  self.assertEqual(daily['daily_target']['fine_tomans'],300)
 def test_reordered_or_new_target_content_gets_fresh_day(self):
  now=self.now+timedelta(days=2)
  self.roots[2].ordering=0;self.roots[2].save()
  self.assertEqual(evaluate(self.assignment.pk,now),0)
  state=DailyStageRuleState.objects.get(assignment=self.assignment)
  self.assertEqual(state.next_day,now.date()+timedelta(days=1))
  self.assertEqual(evaluate(self.assignment.pk,now+timedelta(days=2)),1)
 def test_incremental_requires_new_stages_each_day_and_caps_last_day(self):
  self.script.learning_policy['daily_target_incremental']=True;self.script.save()
  self.assignment.script=self.script
  synchronize(self.assignment,self.now)
  day=(self.now+timedelta(days=1)).replace(hour=10)
  for root in self.roots[:2]:
   ScriptResourceProgress.objects.create(assignment=self.assignment,resource=root,state='completed',completed_at=day)
  self.assertEqual(evaluate(self.assignment.pk,day.replace(hour=0)+timedelta(days=1)),0)
  # Yesterday's two stages cannot satisfy today's obligation.
  self.assertEqual(evaluate(self.assignment.pk,day.replace(hour=0)+timedelta(days=2)),1)
  self.assertEqual(evaluate(self.assignment.pk,day.replace(hour=0)+timedelta(days=2)),0)
  ScriptResourceProgress.objects.create(assignment=self.assignment,resource=self.roots[2],state='completed',completed_at=day+timedelta(days=2))
  self.assertEqual(evaluate(self.assignment.pk,day.replace(hour=0)+timedelta(days=3)),0)
  self.assertEqual(evaluate(self.assignment.pk,day.replace(hour=0)+timedelta(days=4)),0)
