from .test_access_utils import grant_legacy_admin
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Script, ScriptResource, ScriptAssignment, ScriptResourceProgress, ScriptActivityEvent, AuditLog, QuizAttempt

class AccountProfileTests(TestCase):
    def setUp(self):
        User=get_user_model()
        self.admin=User.objects.create_superuser(username='+989334754367',password=None,first_name='Artin',last_name='Zakeri')
        self.staff=User.objects.create_user(username='+989121112233',first_name='Test',last_name='Staff')
        self.other=User.objects.create_user(username='+989121114455',is_active=False)
        self.script=Script.objects.create(title='Team onboarding')
        self.resource=ScriptResource.objects.create(script=self.script,title='Intro',kind='text',estimated_seconds=10)
        self.assignment=ScriptAssignment.objects.create(script=self.script,user=self.staff,assigned_by=self.admin)
        self.progress=ScriptResourceProgress.objects.create(assignment=self.assignment,resource=self.resource,state='completed',engaged_seconds=12.5,page_seconds=15.5,started_at=timezone.now(),completed_at=timezone.now())
        self.open=ScriptActivityEvent.objects.create(assignment=self.assignment,resource=self.resource,action='open')
        ScriptActivityEvent.objects.create(assignment=self.assignment,resource=self.resource,action='heartbeat',active_seconds=1)
        ScriptActivityEvent.objects.create(assignment=self.assignment,resource=self.resource,action='quiz_failed',metadata={'score':0})
        AuditLog.objects.create(actor=self.staff,action='otp_login',object_type='auth.User',object_id=str(self.staff.pk),metadata={'mode':'development','must_not_expose':'secret'})
        AuditLog.objects.create(actor=self.admin,action='account_updated',object_type='auth.User',object_id=str(self.staff.pk))
        self.client=APIClient();self.client.force_authenticate(self.admin)
    def test_activity_date_range_includes_both_tehran_days_and_sources(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        start=datetime(2026,1,2,tzinfo=ZoneInfo('Asia/Tehran'))
        end=start+timedelta(days=1)
        for action,stamp in [('before',start-timedelta(microseconds=1)),('inside',start),('after',end)]:
            event=ScriptActivityEvent.objects.create(assignment=self.assignment,resource=self.resource,action=action)
            ScriptActivityEvent.objects.filter(pk=event.pk).update(created_at=stamp)
        for action,stamp in [('audit_before',start-timedelta(microseconds=1)),('audit_inside',end-timedelta(microseconds=1)),('audit_after',end)]:
            event=AuditLog.objects.create(actor=self.staff,action=action)
            AuditLog.objects.filter(pk=event.pk).update(created_at=stamp)
        url=f'/api/admin/users/{self.staff.pk}/activity/'
        response=self.client.get(url,{'start':'2026-01-02','end':'2026-01-02'})
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data['count'],2)
        self.assertEqual({e['action'] for e in response.data['results']},{'inside','audit_inside'})
        self.assertEqual(self.client.get(url,{'end':'2026-01-02'}).data['count'],4)
        for category,expected in [('account','audit_inside'),('learning','inside')]:
            data=self.client.get(url,{'start':'2026-01-02','end':'2026-01-02','category':category}).data
            self.assertEqual(data['count'],1);self.assertEqual(data['results'][0]['action'],expected)
        for i in range(22):
            e=ScriptActivityEvent.objects.create(assignment=self.assignment,resource=self.resource,action='open')
            ScriptActivityEvent.objects.filter(pk=e.pk).update(created_at=start+timedelta(minutes=i+1))
        response=self.client.get(url,{'start':'2026-01-02','end':'2026-01-02'})
        self.assertEqual(response.data['count'],24)
        self.assertIn('start=2026-01-02',response.data['next']);self.assertIn('end=2026-01-02',response.data['next'])
        last=self.client.get(url,{'start':'2026-01-02','end':'2026-01-02','page':2})
        self.assertEqual(len(last.data['results']),4)

    def test_activity_rejects_invalid_or_reversed_dates(self):
        url=f'/api/admin/users/{self.staff.pk}/activity/'
        for params in [{'start':'bad'},{'end':'2026-02-30'},{'start':'2026-01-03','end':'2026-01-02'}]:
            self.assertEqual(self.client.get(url,params).status_code,400)

    def test_profile_has_real_metrics_and_ordered_resources_without_sensitive_fields(self):
        result=self.client.get(f'/api/admin/users/{self.staff.pk}/profile/')
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(result.data['user']['first_name'],'Test')
        summary=result.data['summary']
        self.assertEqual(summary['assigned'],1);self.assertEqual(summary['completed'],1)
        self.assertEqual(summary['engaged_seconds'],12.5);self.assertEqual(summary['page_seconds'],15.5)
        self.assertEqual(summary['rating'],'excellent')
        self.assertEqual(result.data['scripts'][0]['resources'][0]['state'],'completed')
        self.assertEqual(summary['activity_count'],5)
        self.assertEqual(len(result.data['recent_activity']),4)
        self.assertNotIn('password',result.data['user'])
        self.assertNotIn('must_not_expose',str(result.data))
    def test_empty_admin_profile_is_not_rated_bad(self):
        result=self.client.get(f'/api/admin/users/{self.admin.pk}/profile/')
        self.assertEqual(result.status_code,200,result.data)
        self.assertIsNone(result.data['summary']['score'])
        self.assertIsNone(result.data['summary']['rating'])
        self.assertEqual(result.data['scripts'],[])
        self.assertFalse(result.data['permissions']['can_delete'])
        self.assertTrue(result.data['permissions']['is_self'])
    def test_feed_filters_and_heartbeat_option_do_not_mix_users(self):
        other_assignment=ScriptAssignment.objects.create(script=self.script,user=self.other)
        ScriptActivityEvent.objects.create(assignment=other_assignment,resource=self.resource,action='other_private_activity')
        AuditLog.objects.create(actor=self.other,action='other_private_login',object_type='auth.User',object_id=str(self.other.pk))
        url=f'/api/admin/users/{self.staff.pk}/activity/'
        default=self.client.get(url)
        self.assertEqual(default.status_code,200,default.data)
        self.assertEqual(default.data['count'],4)
        self.assertNotIn('other_private',str(default.data))
        self.assertEqual(self.client.get(url+'?heartbeats=1').data['count'],5)
        self.assertEqual(self.client.get(url+'?category=account').data['count'],2)
        self.assertEqual(self.client.get(url+'?category=assessment').data['count'],1)
        self.assertEqual(self.client.get(url+f'?assignment={other_assignment.pk}').data['count'],0)
        self.assertEqual(self.client.get(url+'?category=bad').status_code,400)
        self.assertEqual(self.client.get(url+'?assignment=bad').status_code,400)
    def test_feed_pagination_is_stable_and_covers_all_events(self):
        ScriptActivityEvent.objects.bulk_create([ScriptActivityEvent(assignment=self.assignment,resource=self.resource,action='play') for i in range(25)])
        url=f'/api/admin/users/{self.staff.pk}/activity/?category=learning'
        first=self.client.get(url)
        second=self.client.get(first.data['next'])
        self.assertEqual(first.data['count'],27)
        self.assertEqual(len(first.data['results']),20)
        self.assertEqual(len(second.data['results']),7)
        ids1={r['id'] for r in first.data['results']};ids2={r['id'] for r in second.data['results']}
        self.assertFalse(ids1&ids2)
    def test_summary_and_filters_work_across_the_whole_directory(self):
        summary=self.client.get('/api/admin/users/summary/')
        self.assertEqual(summary.data,{'total':3,'active':2,'admins':1})
        self.assertEqual(self.client.get('/api/admin/users/?role=admin').data['count'],1)
        self.assertEqual(self.client.get('/api/admin/users/?active=0').data['count'],1)
        self.assertEqual(self.client.get('/api/admin/users/?search=09121112233').data['count'],1)
        self.assertEqual(self.client.get('/api/admin/users/?search=0912111').data['count'],1)
        self.assertEqual(self.client.get('/api/admin/users/?search=0912111&active=').data['count'],2)
    def test_profile_and_feed_require_admin_permission(self):
        for user in (self.staff,None):
            self.client.force_authenticate(user)
            for url in ('/api/admin/users/summary/',f'/api/admin/users/{self.other.pk}/profile/',f'/api/admin/users/{self.other.pk}/activity/'):
                self.assertEqual(self.client.get(url).status_code,403)
    def test_self_deactivation_and_superuser_demotion_are_rejected(self):
        url=f'/api/admin/users/{self.admin.pk}/'
        self.assertEqual(self.client.patch(url,{'is_active':False},format='json').status_code,400)
        self.assertEqual(self.client.patch(url,{'is_staff':False},format='json').status_code,400)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_staff and self.admin.is_active)
    def test_regular_manager_can_view_but_not_edit_superuser(self):
        manager=get_user_model().objects.create_user(username='+989121119999',is_staff=True)
        grant_legacy_admin(manager)
        self.client.force_authenticate(manager)
        result=self.client.get(f'/api/admin/users/{self.admin.pk}/profile/')
        self.assertEqual(result.status_code,200)
        self.assertFalse(result.data['permissions']['can_edit'])
        self.assertEqual(self.client.patch(f'/api/admin/users/{self.admin.pk}/',{'first_name':'Changed'},format='json').status_code,403)
    def test_unknown_user_is_not_a_server_error(self):
        self.assertEqual(self.client.get('/api/admin/users/99999/profile/').status_code,404)
        self.assertEqual(self.client.get('/api/admin/users/99999/activity/').status_code,404)

    def test_learning_path_reports_historical_questions_and_skip_events(self):
        now = timezone.now()
        quiz = ScriptResource.objects.create(script=self.script, kind='test', title='Edited exam', ordering=1,
            quiz=[{'question':'New question','options':['X','Y'],'answer_index':1}])
        questions = [
            {'question':'Original question','options':['A','B'],'answer_index':0,'pass_percent':75},
            {'question':'Unanswered question','options':['C','D'],'answer_index':1},
        ]
        attempt = QuizAttempt.objects.create(assignment=self.assignment, resource=quiz, questions=questions,
            answers=[1,None], started_at=now-timedelta(minutes=3), expires_at=now, finished_at=now,
            reason='timeout', score=0, wrong=1, unanswered=1)
        ScriptActivityEvent.objects.create(assignment=self.assignment, resource=quiz, action='quiz_failed',
            metadata={'attempt_id':str(attempt.pk),'score':0})
        active = QuizAttempt.objects.create(assignment=self.assignment, resource=quiz, questions=questions,
            answers=[0,None], started_at=now, expires_at=now+timedelta(minutes=3))
        ScriptActivityEvent.objects.create(assignment=self.assignment, resource=self.resource, action='skip',
            metadata={'resource_title':'Original Intro'})
        ScriptActivityEvent.objects.create(assignment=self.assignment, resource=self.resource, action='skip')

        url=f'/api/admin/users/{self.staff.pk}/learning-paths/{self.assignment.pk}/'
        response=self.client.get(url)
        self.assertEqual(response.status_code,200,response.data)
        self.assertIn('no-store',response['Cache-Control'])
        results={row['id']:row for row in response.data['attempts']}
        self.assertEqual(len(results),3)  # Two timed attempts and one legacy event.
        self.assertEqual(results[str(attempt.pk)]['score'],0)
        self.assertEqual(results[str(attempt.pk)]['pass_percent'],75)
        self.assertEqual(results[str(attempt.pk)]['questions'],[
            {'number':1,'question':'Original question','status':'wrong','selected_answer':'B','correct_answer':'A'},
            {'number':2,'question':'Unanswered question','status':'unanswered','selected_answer':None,'correct_answer':'D'},
        ])
        self.assertIsNone(results[str(active.pk)]['questions'])
        self.assertEqual([row['title'] for row in response.data['skips']],['Intro','Original Intro'])
        self.assertTrue(response.data['stages'][0]['was_skipped'])
        self.assertEqual(self.client.get(f'/api/admin/users/{self.other.pk}/learning-paths/{self.assignment.pk}/').status_code,404)
        self.client.force_authenticate(self.staff)
        self.assertEqual(self.client.get(url).status_code,403)

class ManagementRoleTests(TestCase):
    def setUp(self):
        User=get_user_model()
        self.senior=User.objects.create_user(username='+989334245784',first_name='Mr.',last_name='Mahmoudi',is_staff=True,is_superuser=True)
        grant_legacy_admin(self.senior)
        self.manager=User.objects.create_user(username='+989334754367',first_name='Artin',last_name='Zakeri',is_staff=True,is_superuser=False)
        grant_legacy_admin(self.manager)
        self.client=APIClient()
    def test_both_roles_have_admin_access_and_correct_role_flags(self):
        for user in (self.senior,self.manager):
            self.client.force_authenticate(user)
            me=self.client.get('/api/auth/me/').data
            self.assertTrue(me['is_staff']);self.assertEqual(me['is_superuser'],user==self.senior)
            self.assertEqual(self.client.get('/api/admin/dashboard/').status_code,200)
            self.assertEqual(self.client.get('/api/admin/scripts/').status_code,200)
            self.assertEqual(self.client.get('/api/admin/users/').status_code,200)
    def test_manager_cannot_modify_senior_or_grant_superuser_status(self):
        self.client.force_authenticate(self.manager)
        self.assertEqual(self.client.patch(f'/api/admin/users/{self.senior.pk}/',{'first_name':'Changed'},format='json').status_code,403)
        self.assertEqual(self.client.delete(f'/api/admin/users/{self.senior.pk}/').status_code,403)
        self.client.patch(f'/api/admin/users/{self.manager.pk}/',{'is_superuser':True},format='json')
        self.manager.refresh_from_db();self.assertFalse(self.manager.is_superuser)
        self.senior.refresh_from_db();self.assertEqual(self.senior.first_name,'Mr.')
    def test_both_accounts_can_log_in_via_real_code_validation_without_sending_sms(self):
        from django.test import override_settings
        from django.core.cache import cache
        from unittest.mock import patch
        cache.clear()
        with override_settings(OTP_MODE='sms'):
            for user in (self.senior,self.manager):
                client=APIClient()
                with patch('learning.otp.import_string') as adapter:
                    result=client.post('/api/auth/otp/request/',{'phone_number':'0'+user.username[3:]},format='json')
                    self.assertEqual(result.status_code,202,result.data)
                    code=adapter.return_value.call_args.args[1]
                result=client.post('/api/auth/otp/verify/',{'challenge_id':result.data['challenge_id'],'code':code},format='json')
                self.assertEqual(result.status_code,200,result.data)
                self.assertEqual(result.data['is_superuser'],user==self.senior)
                self.assertEqual(client.get('/api/admin/dashboard/').status_code,200)

class SuspensionRecordTests(TestCase):
    def test_transitions_and_legacy_fallback(self):
        from .accounts import suspension_record
        u=get_user_model().objects.create_user(username='suspended',is_active=False)
        self.assertIsNone(suspension_record(u)['at'])
        e=AuditLog.objects.create(action='account_updated',object_type='auth.User',object_id=str(u.pk),metadata={'changed_fields':['is_active']})
        self.assertEqual(suspension_record(u),{'at':e.created_at,'estimated':True})
        precise=AuditLog.objects.create(action='account_updated',object_type='auth.User',object_id=str(u.pk),metadata={'active_before':True,'active_after':False})
        AuditLog.objects.create(action='account_updated',object_type='auth.User',object_id=str(u.pk),metadata={'active_before':False,'active_after':False})
        self.assertEqual(suspension_record(u),{'at':precise.created_at,'estimated':False})
        u.is_active=True
        self.assertIsNone(suspension_record(u)['at'])

    def test_update_records_exact_transition(self):
        from .accounts import suspension_record
        admin=get_user_model().objects.create_superuser(username='suspension-admin')
        user=get_user_model().objects.create_user(username='+989121119999')
        client=APIClient();client.force_authenticate(admin)
        response=client.patch(f'/api/admin/users/{user.pk}/',{'is_active':False},format='json')
        self.assertEqual(response.status_code,200,response.data)
        user.refresh_from_db()
        self.assertIsNotNone(suspension_record(user)['at'])
        self.assertFalse(suspension_record(user)['estimated'])
