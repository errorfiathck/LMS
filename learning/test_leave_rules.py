from datetime import datetime,timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient
from .attendance_penalties import TZ
from .models import AttendancePolicy,AttendanceLeaveRule,Script,ScriptAssignment
from .personnel_models import Team,TeamMembership,PersonnelRecord,AdminAccess,SMSOutbox


class LeaveRuleTests(TestCase):
    def setUp(self):
        self.admin=get_user_model().objects.create_superuser(username='rule-admin',password='x')
        self.user=get_user_model().objects.create_user(username='+989121234511')
        self.other=get_user_model().objects.create_user(username='+989121234512')
        self.reader=get_user_model().objects.create_user(username='rule-reader',is_staff=True)
        AdminAccess.objects.create(user=self.reader,grants={'attendance':'read'})
        self.team=Team.objects.create(name='Rule team')
        TeamMembership.objects.create(team=self.team,user=self.user,started_at=datetime(2026,1,1,tzinfo=TZ))
        self.policy=AttendancePolicy.objects.create(leave_auto_approve=True,leave_auto_daily_limit=10)
        self.client=APIClient()
        self.client.force_authenticate(self.admin)
        self.url='/api/admin/attendance/leave/rules/'
        self.now=datetime(2026,11,21,9,tzinfo=TZ)

    def rule(self,**values):
        data={'title':'Dated rule','start_date':'2026-11-21','end_date':'2026-11-22',
            'start_time':'12:00','end_time':'14:00','weekdays':[],'action':'block','audience':{'mode':'all'}}
        data.update(values)
        self.client.force_authenticate(self.admin)
        result=self.client.post(self.url,data,format='json')
        self.assertEqual(result.status_code,201,result.data)
        return result.data

    def submit(self,user=None,start='12:00',end='13:00',day='2026-11-21'):
        self.client.force_authenticate(user or self.user)
        with patch('learning.leave_requests.timezone.now',return_value=self.now):
            return self.client.post('/api/leave/requests/',{'day':day,'start_time':start,'end_time':end},format='json')

    def test_interval_boundaries_weekdays_and_disabled_rules(self):
        row=self.rule(weekdays=[5])
        self.assertEqual(self.submit().status_code,400)
        self.assertFalse(PersonnelRecord.objects.filter(kind='leave').exists())
        self.assertEqual(self.submit(start='11:00',end='12:00').data['status'],'approved')
        self.assertEqual(self.submit(self.other,start='14:00',end='15:00').data['status'],'approved')
        self.assertEqual(self.submit(day='2026-11-22').data['status'],'approved')
        self.client.force_authenticate(self.admin)
        result=self.client.patch(self.url,{'id':row['id'],'updated_at':row['updated_at'],'enabled':False},format='json')
        self.assertEqual(result.status_code,200)
        self.assertEqual(self.submit(self.other).data['status'],'approved')

    def test_dynamic_team_manual_review_exclusions_and_block_precedence(self):
        row=self.rule(action='manual',audience={'mode':'criteria','team_ids':[self.team.pk]})
        result=self.submit()
        self.assertEqual(result.data['status'],'pending')
        self.assertFalse(SMSOutbox.objects.filter(user=self.user,broadcast__audience__purpose='leave_decision').exists())
        self.assertEqual(self.submit(self.other).data['status'],'approved')
        self.client.force_authenticate(self.admin)
        preview=self.client.post(self.url,{'preview':True,'audience':row['audience']},format='json')
        self.assertEqual({u['id'] for u in preview.data['results']},{self.user.pk})
        self.rule(audience={'mode':'all','excluded_user_ids':[self.user.pk]})
        self.assertEqual(self.submit(self.user,start='13:00',end='14:00').data['status'],'pending')
        self.rule(audience={'mode':'selected','user_ids':[self.user.pk]})
        self.assertEqual(self.submit(self.user,start='13:00',end='14:00').status_code,400)
        self.client.force_authenticate(self.admin)
        response=self.client.put('/api/admin/attendance/leave/',{'id':result.data['id'],'status':'approved'},format='json')
        self.assertEqual(response.status_code,403)

    def test_validation_permissions_archive_and_concurrent_edit(self):
        row=self.rule(start_time=None,end_time=None)
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.get(self.url).status_code,200)
        self.assertEqual(self.client.post(self.url,row,format='json').status_code,403)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get(self.url).status_code,403)
        self.client.force_authenticate(self.admin)
        for changes in [{'end_date':'2026-11-20'},{'start_time':'15:00','end_time':'14:00'},{'start_time':'12:00','end_time':None},{'audience':{'mode':'selected','user_ids':[]}},{'weekdays':[7]}]:
            self.assertEqual(self.client.post(self.url,{**row,**changes},format='json').status_code,400)
        response=self.client.put(self.url,{**row,'title':'Edited'},format='json')
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(self.client.patch(self.url,{'id':row['id'],'updated_at':row['updated_at'],'enabled':False},format='json').status_code,409)
        self.assertEqual(self.client.delete(self.url,{'id':row['id'],'updated_at':response.data['updated_at']},format='json').status_code,204)
        self.assertEqual(self.client.get(self.url).data['results'],[])
        self.assertIsNotNone(AttendanceLeaveRule.objects.get(pk=row['id']).archived_at)
        self.assertEqual(self.submit().data['status'],'approved')

    def test_manager_can_approve_and_team_changes_are_rechecked(self):
        self.rule(action='manual',audience={'mode':'criteria','team_ids':[self.team.pk]})
        response=self.submit()
        self.assertEqual(response.data['status'],'pending')
        self.client.force_authenticate(self.admin)
        approved=self.client.put('/api/admin/attendance/leave/',{'id':response.data['id'],'status':'approved'},format='json')
        self.assertEqual(approved.status_code,200,approved.data)
        self.assertEqual(approved.data['status'],'approved')
        TeamMembership.objects.filter(user=self.user,team=self.team).update(ended_at=self.now)
        self.assertEqual(self.submit(day='2026-11-22').data['status'],'approved')

    def test_retried_create_is_idempotent(self):
        import uuid
        row=self.rule(request_key=str(uuid.uuid4()))
        self.client.force_authenticate(self.admin)
        again=self.client.post(self.url,row,format='json')
        self.assertEqual(again.status_code,200,again.data)
        self.assertEqual(AttendanceLeaveRule.objects.count(),1)
        changed=self.client.post(self.url,{**row,'title':'Changed after timeout'},format='json')
        self.assertEqual(changed.status_code,409)
