import csv
from datetime import timedelta
from io import StringIO

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from .iranian_dates import parse_jalali
from .models import QuizAttempt, Script, ScriptActivityEvent, ScriptAssignment, ScriptResource, ScriptResourceProgress
from .personnel_models import AdminAccess


class ScriptProgressTests(TestCase):
    def test_overview_and_combined_progress(self):
        r=self.client.get('/api/admin/scripts/overview/')
        self.assertEqual(r.status_code,200,r.data)
        r=self.client.get('/api/admin/scripts/overview/progress/')
        self.assertEqual(r.status_code,200,r.data)
        for row in r.data['results']:
            self.assertIn('penalty_total',row)
            self.assertIn('script_id',row)

    def setUp(self):
        users = get_user_model()
        self.admin = users.objects.create_user(username='training', is_staff=True)
        AdminAccess.objects.create(user=self.admin, grants={'training': 'read'})
        self.client = APIClient()
        self.client.force_login(self.admin)
        self.script = Script.objects.create(title='Progress')
        self.test = ScriptResource.objects.create(script=self.script, title='Exam', kind='test')
        self.url = f'/api/admin/scripts/{self.script.pk}/progress/'
        self.date = parse_jalali('1405/08/22').replace(hour=0)

    def member(self, suffix, *, name='', passed=False, exempted=False):
        user = get_user_model().objects.create_user(username=f'+989120000{suffix:03}', first_name=name)
        snapshot = {'review_exemptions': {str(self.test.pk): 42}} if exempted else {}
        assignment = ScriptAssignment.objects.create(script=self.script, user=user, result_snapshot=snapshot)
        ScriptResourceProgress.objects.create(assignment=assignment, resource=self.test,
            state='completed' if passed or exempted else 'available', quiz_score=90 if passed else None)
        return assignment

    def test_status_and_search_distinguish_passes_from_exemptions(self):
        passed = self.member(1, name='علی کریمی', passed=True)
        self.member(2, exempted=True)
        self.member(3)
        response = self.client.get(self.url, {'status': 'all_passed', 'search': 'علي كريمي'})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['summary']['all_passed'], 1)
        self.assertEqual(response.data['results'][0]['assignment_id'], str(passed.pk))
        response = self.client.get(self.url, {'search': '۰۹۱۲۰۰۰۰۰۰۲'})
        self.assertEqual(response.data['results'][0]['status'], 'requirements_met')
        self.assertEqual(response.data['results'][0]['passed'], 0)
        self.assertEqual(response.data['results'][0]['exempted'], 1)

    def test_date_and_status_filters_apply_to_csv_before_pagination(self):
        for i in range(14):
            assignment = self.member(i, name='=Sample' if i == 0 else 'Sample', passed=True)
            event = ScriptActivityEvent.objects.create(assignment=assignment, action='open')
            ScriptActivityEvent.objects.filter(pk=event.pk).update(created_at=self.date)
        outside = self.member(99, passed=True)
        event = ScriptActivityEvent.objects.create(assignment=outside, action='open')
        ScriptActivityEvent.objects.filter(pk=event.pk).update(created_at=self.date + timedelta(days=1))
        params = {'start': '۱۴۰۵/۰۸/۲۲', 'end': '1405/08/22', 'status': 'all_passed', 'page': 2}
        response = self.client.get(self.url, params)
        self.assertEqual(response.data['count'], 14)
        self.assertEqual(len(response.data['results']), 2)
        exported = self.client.get(self.url, {**params, 'export': 'csv'})
        rows = list(csv.reader(StringIO(exported.content.decode('utf-8-sig'))))
        self.assertEqual(len(rows), 15)
        self.assertIn("'=Sample", [row[0] for row in rows])
        self.assertIn('no-store', exported['Cache-Control'])

    def test_exam_date_filters_only_finished_attempts_and_requires_training_permission(self):
        assignment = self.member(1)
        attempt = QuizAttempt.objects.create(assignment=assignment, resource=self.test,
            started_at=self.date, expires_at=self.date + timedelta(hours=1))
        params = {'date_field': 'exam', 'start': '1405/08/22', 'end': '1405/08/22'}
        self.assertEqual(self.client.get(self.url, params).data['count'], 0)
        QuizAttempt.objects.filter(pk=attempt.pk).update(finished_at=self.date + timedelta(hours=1))
        self.assertEqual(self.client.get(self.url, params).data['count'], 1)
        self.assertEqual(self.client.get(self.url, {**params, 'end': '1405/08/21'}).status_code, 400)
        self.client.force_login(assignment.user)
        self.assertEqual(self.client.get(self.url, {'export': 'csv'}).status_code, 403)

    def test_script_sms_confirms_filtered_audience_and_is_replay_safe(self):
        import uuid
        from .personnel_models import SMSOutbox, Team, TeamMembership

        passed = self.member(1, passed=True)
        pending = self.member(2)
        team = Team.objects.create(name='Sales')
        TeamMembership.objects.create(user=passed.user, team=team, started_at=self.date)
        other_script = Script.objects.create(title='Other script')
        outsider = get_user_model().objects.create_user(username='+989120000099')
        ScriptAssignment.objects.create(script=other_script, user=outsider)
        root = '/api/admin/personnel/member-bulk/'
        data = {'kind':'sms','scope':'all','script_id':str(self.script.pk),'body':'Sample message',
                'filters':{'status':'all_passed','team':str(team.pk)},'request_key':str(uuid.uuid4())}
        self.assertEqual(self.client.post(root+'preview/', data, format='json').status_code, 403)
        AdminAccess.objects.filter(user=self.admin).update(grants={'training':'read','broadcasts':'write'})
        preview = self.client.post(root+'preview/', data, format='json')
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertEqual([row['id'] for row in preview.data['recipients']], [passed.user_id])
        self.assertFalse(SMSOutbox.objects.exists())
        token = {'token':preview.data['token']}
        self.assertEqual(self.client.post(root+'commit/', token, format='json').status_code, 201)
        self.assertTrue(self.client.post(root+'commit/', token, format='json').data['duplicate'])
        self.assertEqual(list(SMSOutbox.objects.values_list('user_id',flat=True)), [passed.user_id])
        data.update(filters={},request_key=str(uuid.uuid4()))
        preview = self.client.post(root+'preview/', data, format='json')
        self.assertEqual({row['id'] for row in preview.data['recipients']}, {passed.user_id,pending.user_id})
        pending.user.is_active = False
        pending.user.save(update_fields=['is_active'])
        self.assertEqual(self.client.post(root+'commit/', {'token':preview.data['token']}, format='json').status_code, 409)
        self.assertEqual(SMSOutbox.objects.count(), 1)

    def test_member_detail_is_scoped_and_reports_resource_activity(self):
        assignment = self.member(1)
        resource = ScriptResource.objects.create(script=self.script, title='Video', kind='video')
        ScriptResourceProgress.objects.create(assignment=assignment, resource=resource,
            started_at=self.date, completed_at=self.date + timedelta(seconds=60),
            page_seconds=60, engaged_seconds=45, state='completed')
        ScriptActivityEvent.objects.create(assignment=assignment, resource=resource, action='complete')
        url = f'{self.url}{assignment.pk}/'
        result = self.client.get(url)
        self.assertEqual(result.status_code, 200)
        item = next(row for row in result.data['resources'] if row['id'] == resource.pk)
        self.assertEqual((item['page_seconds'], item['engaged_seconds']), (60, 45))
        self.assertEqual(item['started_at'], self.date)
        self.assertEqual(item['completed_at'], self.date + timedelta(seconds=60))
        self.assertIsNotNone(item['last_activity'])
        self.assertIn('no-store', result['Cache-Control'])
        other = Script.objects.create(title='Other')
        self.assertEqual(self.client.get(f'/api/admin/scripts/{other.pk}/progress/{assignment.pk}/').status_code, 404)
        self.client.force_login(assignment.user)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_registration_range_includes_whole_days_and_matches_csv(self):
        first=self.member(81,name='Before')
        selected=self.member(82,name='Registered on day')
        last=self.member(83,name='After')
        users=get_user_model().objects
        users.filter(pk=first.user_id).update(date_joined=self.date-timedelta(seconds=1))
        users.filter(pk=selected.user_id).update(date_joined=self.date+timedelta(hours=23,minutes=59,seconds=59))
        users.filter(pk=last.user_id).update(date_joined=self.date+timedelta(days=1))
        params={'registered_from':'۱۴۰۵/۰۸/۲۲','registered_to':'1405/08/22'}
        reply=self.client.get(self.url,params)
        self.assertEqual(reply.status_code,200,reply.data)
        self.assertEqual(reply.data['count'],1)
        self.assertEqual(reply.data['results'][0]['assignment_id'],str(selected.pk))
        csv_reply=self.client.get(self.url,{**params,'export':'csv'})
        self.assertEqual(csv_reply.status_code,200)
        lines=list(csv.reader(StringIO(csv_reply.content.decode('utf-8-sig'))))
        self.assertEqual(len(lines),2)
        self.assertEqual(lines[1][0],'Registered on day')
        self.assertEqual(self.client.get(self.url,{'registered_from':'1405/08/23','registered_to':'1405/08/22'}).status_code,400)
        self.assertEqual(self.client.get(self.url,{'registered_to':'1405/13/01'}).status_code,400)
        self.assertEqual(self.client.get(self.url).data['count'],3)

    def test_daily_metrics_merge_sessions_and_ignore_inactive_days(self):
        from .models import TrainingTimeInterval
        from .progress_metrics import performance_metrics
        assignment=self.member(91)
        start=self.date+timedelta(hours=10)
        for left,right,state in [(0,600,'active'),(300,900,'active'),(900,1200,'paused')]:
            TrainingTimeInterval.objects.create(assignment=assignment,resource=self.test,start=start+timedelta(seconds=left),end=start+timedelta(seconds=right),state=state,visible=True)
        TrainingTimeInterval.objects.create(assignment=assignment,start=start+timedelta(days=1),end=start+timedelta(days=1,hours=2),state='disconnected',visible=False)
        item=performance_metrics([assignment.pk])[str(assignment.pk)]
        self.assertEqual(item['active_days'],1)
        self.assertEqual(item['average_engaged_seconds'],900)
        self.assertEqual(item['average_page_seconds'],1200)
        self.assertIsNone(item['average_score'])
        response=self.client.get(self.url)
        row=next(r for r in response.data['results'] if r['assignment_id']==str(assignment.pk))
        self.assertEqual(row['current_stage'],'Exam')
        self.assertEqual(row['average_page_seconds'],1200)
