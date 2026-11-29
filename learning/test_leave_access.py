from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient
from .models import AttendancePolicy,Script,ScriptAssignment,Notification
from .personnel_models import AdminAccess,Team,TeamMembership,PersonnelRecord,SMSOutbox
from .leave_notifications import notify_leave_review

class LeaveAccessTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear();self.addCleanup(cache.clear)
        U=get_user_model()
        self.admin=U.objects.create_user(username='+989121234501',is_staff=True,is_superuser=True)
        self.manager=U.objects.create_user(username='+989121234502',is_staff=True)
        AdminAccess.objects.create(user=self.manager,grants={'attendance':'write'})
        self.reader=U.objects.create_user(username='+989121234503',is_staff=True)
        AdminAccess.objects.create(user=self.reader,grants={'attendance':'read'})
        self.user=U.objects.create_user(username='+989121234504',first_name='امیر',last_name='آزمون')
        self.policy=AttendancePolicy.objects.create(leave_auto_approve=True)
        self.team=Team.objects.create(name='تیم محدودیت مرخصی آزمایشی')
        self.client=APIClient()
        self.now=datetime(2026,11,20,10,tzinfo=ZoneInfo('Asia/Tehran'))
        self.url='/api/admin/attendance/leave/settings/'

    def submit(self,user=None):
        self.client.force_authenticate(user or self.user)
        with patch('learning.leave_requests.timezone.now',return_value=self.now):
            return self.client.post('/api/leave/requests/',{'day':'2026-11-20','hours':2},format='json')

    def settings(self):
        self.client.force_authenticate(self.admin)
        return self.client.get(self.url).data

    def save(self,**changes):
        d=self.settings();body={'version':d['version'],'blocked_user_ids':[u['id'] for u in d['blocked_users']],'blocked_team_ids':d['blocked_team_ids'],'review_admin_ids':d['review_admin_ids'],**changes}
        return self.client.put(self.url,body,format='json')

    def test_fourth_request_can_be_manually_approved(self):
        self.policy.leave_review_admins.add(self.manager)
        for i in range(3):
            user=get_user_model().objects.create_user(username=f'+98912123451{i}')
            self.assertEqual(self.submit(user).data['status'],'approved')
        response=self.submit()
        self.assertEqual(response.status_code,201)
        self.assertEqual(response.data['status'],'pending')
        record=PersonnelRecord.objects.get(pk=response.data['id'])
        sms=SMSOutbox.objects.get(broadcast__audience__purpose='leave_review')
        self.assertEqual(sms.user_id,self.manager.pk)
        self.assertIn('نیازمند تأیید',sms.broadcast.body)
        self.assertIn('https://l.mrmahmudi.ir/#admin-leave',sms.broadcast.body)
        notify_leave_review(record,self.policy)
        self.assertEqual(SMSOutbox.objects.filter(broadcast__audience__purpose='leave_review').count(),1)
        self.client.force_authenticate(self.manager)
        result=self.client.put('/api/admin/attendance/leave/',{'id':str(record.pk),'status':'approved'},format='json')
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.data['status'],'approved')
        self.assertEqual(SMSOutbox.objects.filter(user=self.user,broadcast__audience__purpose='leave_decision').count(),1)

    def test_default_alerts_only_to_authorized_admins_and_revoked_choice_falls_back(self):
        self.policy.leave_auto_approve=False;self.policy.save()
        self.policy.leave_review_admins.add(self.reader)
        response=self.submit()
        self.assertEqual(response.status_code,201)
        recipients=set(SMSOutbox.objects.filter(broadcast__audience__purpose='leave_review').values_list('user_id',flat=True))
        self.assertEqual(recipients,{self.admin.pk,self.manager.pk})
        self.assertFalse(Notification.objects.filter(user=self.reader,kind='leave_review').exists())

    def test_training_blocks_post_and_explains_get_until_all_scripts_completed(self):
        self.policy.active_script_hourly_leave=False;self.policy.save()
        script=Script.objects.create(title='دوره فروش')
        assignment=ScriptAssignment.objects.create(script=script,user=self.user)
        response=self.submit()
        self.assertEqual(response.status_code,403)
        self.assertIn('دوره فروش',response.data['detail'])
        self.assertFalse(PersonnelRecord.objects.filter(user=self.user,kind='leave').exists())
        data=self.client.get('/api/leave/requests/').data
        self.assertFalse(data['eligibility']['allowed'])
        assignment.outcome='completed';assignment.ended_at=self.now;assignment.save()
        other=Script.objects.create(title='دوره دوم',is_published=False)
        pending=ScriptAssignment.objects.create(script=other,user=self.user)
        self.assertEqual(self.submit().status_code,403)
        other.archived_at=self.now;other.save()
        self.assertEqual(self.submit().status_code,201)

    def test_team_and_individual_restrictions_are_dynamic_and_independent(self):
        membership=TeamMembership.objects.create(user=self.user,team=self.team,started_at=self.now)
        self.assertEqual(self.save(blocked_team_ids=[self.team.pk]).status_code,200)
        self.assertEqual(self.submit().status_code,403)
        membership.ended_at=self.now;membership.save()
        self.assertEqual(self.save(blocked_user_ids=[self.user.pk]).status_code,200)
        self.assertEqual(self.submit().status_code,403)
        self.assertEqual(self.save(blocked_user_ids=[]).status_code,200)
        self.assertEqual(self.submit().status_code,201)

    def test_deleted_team_no_longer_blocks_and_can_be_cleared(self):
        TeamMembership.objects.create(user=self.user,team=self.team,started_at=self.now)
        self.policy.leave_blocked_teams.add(self.team)
        self.team.deleted_at=self.now;self.team.save()
        self.assertEqual(self.submit().status_code,201)
        self.assertEqual(self.settings()['blocked_team_ids'],[])
        self.assertEqual(self.save().status_code,200)

    def test_settings_permissions_stale_versions_and_recipient_validation(self):
        d=self.settings();body={'version':d['version'],'blocked_user_ids':[self.user.pk],'blocked_team_ids':[],'review_admin_ids':[self.manager.pk]}
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.get(self.url).status_code,200)
        self.assertEqual(self.client.put(self.url,body,format='json').status_code,403)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get(self.url).status_code,403)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.put(self.url,body,format='json').status_code,200)
        self.assertEqual(self.client.put(self.url,{**body,'blocked_user_ids':[]},format='json').status_code,409)
        self.assertTrue(self.policy.leave_blocked_users.filter(pk=self.user.pk).exists())
        self.assertEqual(self.save(review_admin_ids=[self.reader.pk]).status_code,400)
        self.assertEqual(self.save(blocked_team_ids=[999999]).status_code,400)

    def test_directory_search_team_filters_training_and_pagination(self):
        self.client.force_authenticate(self.manager)
        TeamMembership.objects.create(user=self.user,team=self.team,started_at=self.now)
        ScriptAssignment.objects.create(user=self.user,script=Script.objects.create(title='ناتمام'))
        url='/api/admin/attendance/leave/people/'
        result=self.client.get(url,{'search':'۰۹۱۲۱۲۳۴۵۰۴','team':self.team.pk,'training':'unfinished','page_size':30})
        self.assertEqual(result.status_code,200)
        self.assertEqual([u['id'] for u in result.data['results']],[self.user.pk])
        self.assertTrue(result.data['results'][0]['unfinished_training'])
        self.assertEqual(self.client.get(url,{'training':'completed','team':self.team.pk}).data['count'],0)
        self.assertEqual(self.client.get(url,{'profile_status':'invalid'}).status_code,400)

    def test_alert_failure_rolls_back_request_and_eligibility_blocks_all_sources(self):
        self.policy.leave_auto_approve=False;self.policy.save()
        with patch('learning.leave_notifications.notify_leave_review',side_effect=RuntimeError('queue failure')):
            with self.assertRaises(RuntimeError):self.submit()
        self.assertFalse(PersonnelRecord.objects.filter(kind='leave').exists())
        self.assertFalse(SMSOutbox.objects.exists())

    def test_pending_people_do_not_reserve_auto_capacity(self):
        for i in range(3):
            user=get_user_model().objects.create_user(username=f'pending-leave-{i}')
            PersonnelRecord.objects.create(user=user,kind='leave',source='employee_leave',title='Pending',status='pending',occurred_at=self.now,ended_at=self.now+timedelta(hours=1),minutes=60)
        response=self.submit()
        self.assertEqual(response.status_code,201)
        self.assertEqual(response.data['status'],'approved')
        self.assertFalse(SMSOutbox.objects.filter(broadcast__audience__purpose='leave_review').exists())

    def test_active_script_hourly_requires_manager_and_full_day_is_blocked(self):
        ScriptAssignment.objects.create(script=Script.objects.create(title='Active'), user=self.user)
        response = self.submit()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['status'], 'pending')
        with patch('learning.leave_requests.timezone.now', return_value=self.now):
            full = self.client.post('/api/leave/requests/', {'day':'2026-11-20','hours':8}, format='json')
        self.assertEqual(full.status_code, 403)
        self.policy.active_script_hourly_leave=False
        self.policy.save()
        self.assertEqual(self.submit().status_code, 403)
