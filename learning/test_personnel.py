import io
import tempfile
import uuid
from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient
from .personnel_models import Team, TeamMembership, AdminAccess, PersonnelRecord as Record, PersonnelAttachment, SMSOutbox
from .models import Notification, DirectMessage, AuditLog

class PersonnelTests(TestCase):
    def setUp(self):
        cache.clear();self.addCleanup(cache.clear)
        directory=tempfile.TemporaryDirectory();self.addCleanup(directory.cleanup)
        config=override_settings(VIDEO_ROOT=__import__('pathlib').Path(directory.name));config.enable();self.addCleanup(config.disable)
        User=get_user_model()
        self.super=User.objects.create_superuser(username='+989120000001',password='x')
        self.admin=User.objects.create_user(username='+989120000002',is_staff=True)
        self.user=User.objects.create_user(username='+989120000003',first_name='First')
        self.other=User.objects.create_user(username='+989120000004',first_name='Second')
        self.client=APIClient();self.client.force_login(self.super)
        self.team=Team.objects.create(name='Test sales');self.second=Team.objects.create(name='Test content')
        self.root='/api/admin/personnel/'
        self.now=timezone.now()-timedelta(hours=1)
    def url(self,s):return self.root+s
    def create_record(self,**kw):
        return Record.objects.create(user=self.user,kind='salary',title='Salary',occurred_at=self.now,period='2026-11',amount=100,**kw)
    def post_record(self,**kw):
        data={'kind':'salary','title':'Salary','occurred_at':self.now.isoformat(),'period':'2026-11','amount':'100.00',**kw}
        return self.client.post(self.url(f'users/{self.user.pk}/records/'),data,format='json')
    def grant(self,**grants):
        AdminAccess.objects.update_or_create(user=self.admin,defaults={'grants':grants});self.client.force_login(self.admin)
    def test_membership_move_remove_and_filter(self):
        url=self.url(f'users/{self.user.pk}/team/')
        for team in [self.team,self.second]:
            response=self.client.put(url,{'team_id':team.pk},format='json');self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(TeamMembership.objects.filter(user=self.user).count(),2)
        self.assertEqual(TeamMembership.objects.filter(user=self.user,ended_at__isnull=True).count(),2)
        self.assertEqual(self.client.get(f'/api/admin/users/?team={self.team.pk}').data['count'],1)
        self.assertEqual(self.client.get(f'/api/admin/users/?team={self.second.pk}').data['count'],1)
        self.assertEqual(self.client.patch(self.url('teams/'),{'id':self.second.pk,'active':False},format='json').status_code,400)
        self.assertEqual(self.client.put(url,{'team_id':None},format='json').status_code,200)
        self.assertFalse(TeamMembership.objects.filter(user=self.user,ended_at__isnull=True).exists())
        self.assertEqual(self.client.get('/api/admin/users/?team=none').data['count'],4)
    def test_records_validate_month_amount_interval_and_overlap(self):
        for values in [{'period':'1405-13'},{'amount':'-1'},{'period':''},{'title':' '}]:self.assertEqual(self.post_record(**values).status_code,400)
        response=self.post_record();self.assertEqual(response.status_code,201,response.data)
        end=self.now+timedelta(minutes=30)
        response=self.post_record(kind='attendance',ended_at=end.isoformat());self.assertEqual(response.status_code,201,response.data)
        self.assertEqual(self.post_record(kind='attendance',ended_at=end.isoformat()).status_code,400)
        self.assertEqual(self.post_record(kind='attendance',ended_at=(self.now-timedelta(minutes=1)).isoformat()).status_code,400)
        self.assertEqual(self.post_record(kind='leave',minutes=0,ended_at=end.isoformat()).status_code,400)
    def test_assets_exclusive_transfer_and_history(self):
        response=self.post_record(kind='phone',reference='IMEI-123');self.assertEqual(response.status_code,201,response.data)
        pk=response.data['id']
        self.assertEqual(self.post_record(kind='phone',reference='IMEI-123').status_code,400)
        response=self.client.post(self.url(f'records/{pk}/transfer/'),{'user_id':self.other.pk,'occurred_at':timezone.now().isoformat(),'details':'Handover'},format='json')
        self.assertEqual(response.status_code,201,response.data)
        old=Record.objects.get(pk=pk);new=Record.objects.get(pk=response.data['id'])
        self.assertEqual(old.status,'closed');self.assertEqual(old.ended_at,new.occurred_at);self.assertEqual(new.user,self.other)
        self.assertEqual(self.client.post(self.url(f'records/{pk}/transfer/'),{'user_id':self.other.pk,'occurred_at':timezone.now().isoformat()},format='json').status_code,404)
    def test_instagram_transfer_and_future_rejection(self):
        r=self.post_record(kind='instagram',reference='company.account').data
        self.assertEqual(self.client.post(self.url(f"records/{r['id']}/transfer/"),{'user_id':self.other.pk,'occurred_at':(timezone.now()+timedelta(days=1)).isoformat()},format='json').status_code,400)
        self.assertEqual(self.client.post(self.url(f"records/{r['id']}/transfer/"),{'user_id':self.other.pk,'occurred_at':timezone.now().isoformat()},format='json').status_code,201)
    def test_record_archive_preserves_evidence_and_protects_user(self):
        r=self.create_record();url=self.url(f'records/{r.pk}/')
        self.assertEqual(self.client.delete(url).status_code,204)
        self.assertTrue(Record.objects.get(pk=r.pk).archived_at)
        self.assertEqual(self.client.patch(url,{'title':'changed'},format='json').status_code,400)
        self.assertEqual(self.client.get(self.url(f'users/{self.user.pk}/records/')).data['count'],0)
        self.assertEqual(self.client.get(self.url(f'users/{self.user.pk}/records/?archived=1')).data['count'],1)
        self.assertEqual(self.client.delete(f'/api/admin/users/{self.user.pk}/').status_code,409)
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())
    def test_scope_read_write_and_no_salary_leak(self):
        self.create_record();Record.objects.create(user=self.user,kind='phone',title='Phone',reference='123',occurred_at=self.now)
        self.grant(accounts='read',assets='read')
        response=self.client.get(self.url(f'users/{self.user.pk}/records/'));self.assertEqual(response.status_code,200);self.assertEqual([r['kind'] for r in response.data['results']],['phone'])
        self.assertEqual(self.client.get(self.url(f'users/{self.user.pk}/records/?kind=salary')).status_code,403)
        self.assertEqual(self.post_record().status_code,403)
        self.assertEqual(self.client.patch(f'/api/admin/users/{self.user.pk}/',{'first_name':'Hack'},format='json').status_code,403)
        self.assertEqual(self.client.get('/api/admin/scripts/').status_code,403)
        self.assertEqual(self.client.get('/django-admin/').status_code,403)
        self.assertEqual(self.client.get('/api/auth/me/').status_code,200)
    def test_admin_privileges_super_only_and_self_escalation_denied(self):
        self.grant(accounts='write',personnel='write')
        for url,data in [(self.url(f'users/{self.admin.pk}/access/'),{'is_admin':True,'grants':{'payroll':'write'}}),(f'/api/admin/users/{self.user.pk}/',{'is_staff':True}),(f'/api/admin/users/{self.super.pk}/',{'phone_number':'+989120000099'})]:self.assertEqual(self.client.put(url,data,format='json').status_code,403)
        self.assertEqual(self.client.post('/api/admin/users/',{'phone_number':'+989120000055','role':'admin'},format='json').status_code,403)
        self.client.force_login(self.super)
        response=self.client.put(self.url(f'users/{self.other.pk}/access/'),{'is_admin':True,'grants':{'accounts':'read','payroll':'write'}},format='json');self.assertEqual(response.status_code,200,response.data)
        self.other.refresh_from_db();self.assertTrue(self.other.is_staff)
        self.assertEqual(self.client.put(self.url(f'users/{self.super.pk}/access/'),{'is_admin':False,'grants':{}},format='json').status_code,400)
        self.assertEqual(self.client.put(self.url(f'users/{self.other.pk}/access/'),{'is_admin':True,'grants':{'unknown':'write'}},format='json').status_code,400)
        self.assertEqual(self.client.put(self.url(f'users/{self.other.pk}/access/'),{'is_admin':False,'grants':{}},format='json').status_code,200)
    def test_private_attachments_validation_and_permission(self):
        with tempfile.TemporaryDirectory() as root,override_settings(VIDEO_ROOT=root):
            r=self.create_record();url=self.url(f'records/{r.pk}/attachments/')
            bad=SimpleUploadedFile('slip.pdf',b'<html>bad</html>',content_type='application/pdf');self.assertEqual(self.client.post(url,{'file':bad}).status_code,400)
            good=SimpleUploadedFile('slip.pdf',b'%PDF-1.7\ncontents',content_type='application/pdf');response=self.client.post(url,{'file':good});self.assertEqual(response.status_code,201,response.data)
            link=response.data['attachments'][0]['url'];download=self.client.get(link);self.assertEqual(download.status_code,200);self.assertEqual(b''.join(download.streaming_content),b'%PDF-1.7\ncontents')
            self.assertEqual(download['Cache-Control'],'private, no-store')
            self.grant(accounts='read');self.assertEqual(self.client.get(link).status_code,403)
            self.client.force_login(self.user);self.assertEqual(self.client.get(link).status_code,403)
    def test_report_clips_attendance_counts_approved_leave_and_csv(self):
        tz=timezone.get_current_timezone();start=timezone.make_aware(__import__('datetime').datetime(2026,11,1),tz)
        Record.objects.create(user=self.user,kind='attendance',title='Shift',occurred_at=start-timedelta(hours=1),ended_at=start+timedelta(hours=2))
        for status in ['approved','pending']:Record.objects.create(user=self.user,kind='leave',title='Leave',occurred_at=start+timedelta(hours=3),ended_at=start+timedelta(hours=4),minutes=60,status=status)
        Record.objects.create(user=self.user,kind='tardiness',title='Late',occurred_at=start,minutes=12)
        Record.objects.create(user=self.user,kind='penalty',title='Penalty',occurred_at=start,amount=50)
        url=self.url(f'reports/?start=2026-11-01&end=2026-11-01&user={self.user.pk}')
        response=self.client.get(url);self.assertEqual(response.status_code,200,response.data);r=response.data['results'][0]
        self.assertEqual(r['attendance_minutes'],120);self.assertEqual(r['leave_minutes'],60);self.assertEqual(r['tardiness_minutes'],12);self.assertEqual(r['penalty_tomans'],'50.00')
        self.assertIn('attendance',r);csv=self.client.get(url+'&export=csv');self.assertEqual(csv.status_code,200);self.assertIn('text/csv',csv['Content-Type'])
        self.assertEqual(self.client.get(self.url('reports/?start=2026-12-01&end=2026-11-01')).status_code,400)
        self.grant(personnel='read');r=self.client.get(url).data['results'][0];self.assertNotIn('paid_tomans',r);self.assertNotIn('attendance',r)
    def test_broadcast_team_individual_dedupe_and_sms_queue(self):
        TeamMembership.objects.create(user=self.user,team=self.team,started_at=self.now)
        payload={'title':'Team announcement','body':'Hello','channel':'announcement','audience':'teams','ids':[self.team.pk],'sms':True,'request_key':str(uuid.uuid4())}
        response=self.client.post(self.url('broadcasts/'),payload,format='json');self.assertEqual(response.status_code,201,response.data);self.assertEqual(response.data['recipients'],1)
        self.assertEqual(Notification.objects.filter(user=self.user,title='Team announcement').count(),1);self.assertEqual(Notification.objects.filter(user=self.other).count(),0);self.assertEqual(SMSOutbox.objects.count(),1)
        self.assertEqual(self.client.post(self.url('broadcasts/'),payload,format='json').status_code,200);self.assertEqual(SMSOutbox.objects.count(),1)
        payload.update(channel='message',audience='users',ids=[self.other.pk],request_key=str(uuid.uuid4()),sms=False)
        self.assertEqual(self.client.post(self.url('broadcasts/'),payload,format='json').status_code,201);self.assertEqual(DirectMessage.objects.get().user,self.other)
        payload.update(ids=[],request_key=str(uuid.uuid4()));self.assertEqual(self.client.post(self.url('broadcasts/'),payload,format='json').status_code,400)
    @override_settings(PERSONNEL_SMS_SENDER='learning.ippanel.send_personnel_message')
    def test_sms_worker_claims_once_and_does_not_retry_unknown_delivery(self):
        payload={'title':'Hello','body':'SMS','channel':'announcement','audience':'users','ids':[self.user.pk,self.other.pk],'sms':True,'request_key':str(uuid.uuid4())}
        self.client.post(self.url('broadcasts/'),payload,format='json')
        with patch('learning.ippanel.send_personnel_message',side_effect=[None,TimeoutError]) as sender:
            call_command('process_personnel_sms',stdout=io.StringIO());call_command('process_personnel_sms',stdout=io.StringIO());self.assertEqual(sender.call_count,2)
        self.assertEqual(SMSOutbox.objects.filter(status='sent').count(),1);self.assertEqual(SMSOutbox.objects.filter(status='uncertain').count(),1)
    @override_settings(SALES_IMPORT_TOKEN='test-only-connector-token')
    def test_sales_api_idempotency_atomic_validation_and_user_mapping(self):
        payload={'source':'crm','sales':[{'external_id':'sale-1','user_id':self.user.pk,'occurred_at':self.now.isoformat(),'amount':'1234.50','title':'Deal'}]}
        url='/api/integrations/sales/'
        self.assertEqual(self.client.post(url,payload,format='json').status_code,403)
        self.client.credentials(HTTP_AUTHORIZATION='Bearer test-only-connector-token')
        response=self.client.post(url,payload,format='json');self.assertEqual(response.status_code,200,response.data);self.assertEqual(response.data['created'],1)
        payload['sales'][0]['amount']='1500.00';self.assertEqual(self.client.post(url,payload,format='json').data['updated'],1);self.assertEqual(Record.objects.filter(source='crm').count(),1)
        payload['sales'].append({**payload['sales'][0],'external_id':'sale-2','user_id':999999});self.assertEqual(self.client.post(url,payload,format='json').status_code,400);self.assertEqual(Record.objects.filter(source='crm').count(),1)
        self.assertTrue(AuditLog.objects.filter(action='personnel_sales_imported').exists())
    def test_non_admin_and_anonymous_denied(self):
        for identity in [self.user,None]:
            self.client.logout()
            if identity:self.client.force_login(identity)
            for url in ['teams/','capabilities/',f'users/{self.user.pk}/records/','broadcasts/']:
                self.assertEqual(self.client.get(self.url(url)).status_code,403)

    def test_automatic_quiz_penalty_retained_once_and_in_report(self):
        from .models import Script, ScriptAssignment, ScriptPenalty
        script=Script.objects.create(title='Test learning')
        assignment=ScriptAssignment.objects.create(script=script,user=self.user)
        penalty=ScriptPenalty.objects.create(assignment=assignment,amount_tomans=500000)
        penalty.save()
        self.assertEqual(Record.objects.filter(source='learning_penalty',external_id=str(penalty.pk)).count(),1)
        row=Record.objects.get(source='learning_penalty',external_id=str(penalty.pk))
        self.assertEqual(row.user,self.user)
        self.assertEqual(self.client.patch(self.url(f'records/{row.pk}/'),{'amount':'250000.00'},format='json').status_code,200)
        day=timezone.localdate().isoformat()
        response=self.client.get(self.url(f'reports/?start={day}&end={day}&user={self.user.pk}'))
        self.assertEqual(response.data['results'][0]['penalty_tomans'],'250000.00')

    def test_leave_crosses_period_boundary_without_double_counting(self):
        from datetime import datetime
        start=timezone.make_aware(datetime(2026,10,31,23))
        Record.objects.create(user=self.user,kind='leave',title='Split leave',occurred_at=start,ended_at=start+timedelta(hours=2),minutes=60,status='approved')
        for day in ['2026-10-31','2026-11-01']:
            response=self.client.get(self.url(f'reports/?start={day}&end={day}&user={self.user.pk}'))
            self.assertEqual(response.data['results'][0]['leave_minutes'],30)

    def test_broadcast_request_key_cannot_silently_change_payload(self):
        payload={'title':'First','body':'Text','channel':'message','audience':'users','ids':[self.user.pk],'request_key':str(uuid.uuid4())}
        self.assertEqual(self.client.post(self.url('broadcasts/'),payload,format='json').status_code,201)
        payload['body']='Different text'
        self.assertEqual(self.client.post(self.url('broadcasts/'),payload,format='json').status_code,400)
        self.assertEqual(DirectMessage.objects.count(),1)

    @override_settings(PERSONNEL_SMS_SENDER='learning.ippanel.send_personnel_message')
    def test_sms_phone_changes_cancel_delivery_and_never_send_to_old_number(self):
        payload={'title':'Hello','body':'SMS','channel':'announcement','audience':'users','ids':[self.user.pk],'sms':True,'request_key':str(uuid.uuid4())}
        self.client.post(self.url('broadcasts/'),payload,format='json')
        self.user.username='+989120000099';self.user.save()
        with patch('learning.ippanel.send_personnel_message') as sender:
            call_command('process_personnel_sms',stdout=io.StringIO());sender.assert_not_called()
        self.assertEqual(SMSOutbox.objects.get().status,'cancelled')

    def test_new_admin_starts_without_implicit_permissions(self):
        result=self.client.post('/api/admin/users/',{'phone_number':'+989120000088','role':'admin'},format='json')
        self.assertEqual(result.status_code,201,result.data)
        admin=get_user_model().objects.get(pk=result.data['id'])
        self.assertEqual(AdminAccess.objects.get(user=admin).grants,{})
        self.client.force_login(admin)
        self.assertEqual(self.client.get('/api/admin/users/').status_code,403)
        self.assertEqual(self.client.get(self.url('capabilities/')).data['grants'],{})

    def test_superuser_can_delegate_scripts_without_other_admin_sections(self):
        access_url = self.url(f'users/{self.other.pk}/access/')
        grant = self.client.put(access_url, {'is_admin': True, 'grants': {'training': 'write'}}, format='json')
        self.assertEqual(grant.status_code, 200, grant.data)
        self.assertEqual(grant.data['grants'], {'training': 'write'})
        self.other.refresh_from_db()
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url('capabilities/')).data['grants'], {'training': 'write'})

        script = self.client.post('/api/admin/scripts/', {'title': 'Delegated script'}, format='json')
        self.assertEqual(script.status_code, 201, script.data)
        script_url = f"/api/admin/scripts/{script.data['id']}/"
        step = self.client.post(script_url + 'resources/', {
            'title': 'Assessment', 'kind': 'test',
            'quiz': [{'question': 'Which is correct?', 'options': ['A', 'B'], 'answer_index': 0}],
        }, format='json')
        self.assertEqual(step.status_code, 201, step.data)
        change = self.client.patch(f"/api/admin/script-resources/{step.data['id']}/", {'title': 'Updated assessment'}, format='json')
        self.assertEqual(change.status_code, 200, change.data)
        self.assertEqual(self.client.patch(script_url, {'is_published': True}, format='json').status_code, 200)
        self.assertEqual(self.client.get('/api/admin/files/').status_code, 200)
        self.assertEqual(self.client.get('/api/admin/script-recipients/').status_code, 200)
        self.assertEqual(self.client.get(script_url + 'teams/').status_code, 200)
        self.assertEqual(self.client.post(script_url + 'assign/', {'user_ids': [self.user.pk]}, format='json').status_code, 200)
        self.assertEqual(self.client.get('/api/admin/scripts/performance/', {'script_id': script.data['id']}).status_code, 200)
        self.assertEqual(self.client.get(script_url + 'ranking/').status_code, 200)
        for route in ['/api/admin/users/', '/api/admin/dashboard/', self.url(f'users/{self.user.pk}/records/'), access_url]:
            self.assertEqual(self.client.get(route).status_code, 403, route)

    def test_instagram_duplicate_active_access_rejected_without_partial_transfer(self):
        first=Record.objects.create(user=self.user,kind='instagram',title='Access',reference='company',occurred_at=self.now)
        Record.objects.create(user=self.other,kind='instagram',title='Access',reference='company',occurred_at=self.now)
        response=self.client.post(self.url(f'records/{first.pk}/transfer/'),{'user_id':self.other.pk,'occurred_at':timezone.now().isoformat()},format='json')
        self.assertEqual(response.status_code,400)
        first.refresh_from_db();self.assertEqual(first.status,'active')

    def test_payloads_reject_bad_sales_batch_and_external_records_cannot_be_edited(self):
        with override_settings(SALES_IMPORT_TOKEN='test-only-token'):
            self.client.credentials(HTTP_AUTHORIZATION='Bearer test-only-token')
            sale={'external_id':'1','user_id':self.user.pk,'occurred_at':self.now.isoformat(),'title':'Sale','amount':'50'}
            self.assertEqual(self.client.post('/api/integrations/sales/',{'source':'crm','sales':[sale,sale]},format='json').status_code,400)
            self.assertEqual(Record.objects.count(),0)
            self.assertEqual(self.client.post('/api/integrations/sales/',{'source':'crm','sales':[sale]},format='json').status_code,200)
            r=Record.objects.get()
            self.assertEqual(self.client.patch(self.url(f'records/{r.pk}/'),{'amount':'25'},format='json').status_code,400)

    def test_missing_scope_policy_denies_even_authenticated_admin_api_calls(self):
        self.client.force_authenticate(self.admin)
        for path in ['/api/admin/users/','/api/admin/scripts/','/api/admin/dashboard/',self.url(f'users/{self.user.pk}/records/')]:
            self.assertEqual(self.client.get(path).status_code,403)
        self.client.force_authenticate(self.super)
        self.assertEqual(self.client.get('/api/admin/users/').status_code,200)

    def test_large_currency_values_are_exact_decimal_strings_in_reports(self):
        Record.objects.create(user=self.user,kind='salary',title='Precision',occurred_at=self.now,period='2026-11',amount='9999999999999999.99')
        day=timezone.localdate(self.now).isoformat()
        response=self.client.get(self.url(f'reports/?start={day}&end={day}&user={self.user.pk}'))
        self.assertEqual(response.data['results'][0]['salary_tomans'],'9999999999999999.99')

    def test_editing_attendance_rechecks_overlap_and_keeps_original_on_failure(self):
        first=Record.objects.create(user=self.user,kind='attendance',title='First',occurred_at=self.now-timedelta(hours=3),ended_at=self.now-timedelta(hours=2))
        second=Record.objects.create(user=self.user,kind='attendance',title='Second',occurred_at=self.now-timedelta(hours=1),ended_at=self.now)
        response=self.client.patch(self.url(f'records/{second.pk}/'),{'occurred_at':(first.ended_at-timedelta(minutes=10)).isoformat()},format='json')
        self.assertEqual(response.status_code,400)
        second.refresh_from_db();self.assertEqual(second.occurred_at,self.now-timedelta(hours=1))

    def test_managers_edit_and_remove_automatic_offenses_with_consistent_totals(self):
        from .models import Script, ScriptAssignment, ScriptPenalty
        from .views import _script_penalty
        from .penalty_records import effective_penalty_amount
        assignment=ScriptAssignment.objects.create(script=Script.objects.create(title='Correction test'),user=self.user)
        penalty=ScriptPenalty.objects.create(assignment=assignment,amount_tomans=500000)
        row=Record.objects.get(source='learning_penalty',external_id=str(penalty.pk))
        AdminAccess.objects.create(user=self.admin,grants={'personnel':'write'})
        self.client.force_login(self.admin)
        endpoint=self.url(f'records/{row.pk}/')
        result=self.client.patch(endpoint,{'amount':'125000.25','details':'Manager correction'},format='json')
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(str(effective_penalty_amount(penalty)),'125000.25')
        self.assertEqual(str(_script_penalty(assignment)['amount_tomans']),'125000.25')
        self.assertEqual(self.client.delete(endpoint).status_code,204)
        self.assertEqual(self.client.delete(endpoint).status_code,204)
        self.assertIsNone(_script_penalty(assignment));self.assertEqual(effective_penalty_amount(penalty),0)
        self.assertEqual(self.client.get(self.url(f'users/{self.user.pk}/records/?category=penalties')).data['count'],0)
        self.assertEqual(self.client.get(self.url(f'users/{self.user.pk}/records/?category=penalties&archived=1')).data['count'],1)
        day=timezone.localdate().isoformat()
        self.assertEqual(self.client.get(self.url(f'reports/?start={day}&end={day}&user={self.user.pk}')).data['results'][0]['penalty_tomans'],'0')
        penalty.save();self.assertEqual(Record.objects.filter(source='learning_penalty',external_id=str(penalty.pk)).count(),1)
        self.assertEqual(self.client.patch(endpoint,{'amount':'1'},format='json').status_code,400)
        self.assertTrue(AuditLog.objects.filter(actor=self.admin,object_id=str(row.pk),action='personnel_record_updated').exists())
        self.assertEqual(AuditLog.objects.filter(actor=self.admin,object_id=str(row.pk),action='personnel_record_archived').count(),1)

    def test_offense_write_permissions_and_imported_sales_protection(self):
        offense=Record.objects.create(user=self.user,kind='penalty',title='Automatic fine',occurred_at=self.now,amount=250000,source='profile_completion',external_id='cycle-test')
        AdminAccess.objects.create(user=self.admin,grants={'personnel':'read','sales':'write'})
        self.client.force_login(self.admin)
        for method in ['patch','delete']:
            result=getattr(self.client,method)(self.url(f'records/{offense.pk}/'),{'amount':'1'},format='json')
            self.assertEqual(result.status_code,403)
        sale=Record.objects.create(user=self.user,kind='sale',title='Imported sale',occurred_at=self.now,amount=500,source='crm',external_id='sale-test')
        self.assertEqual(self.client.patch(self.url(f'records/{sale.pk}/'),{'amount':'1'},format='json').status_code,400)
        self.assertEqual(self.client.delete(self.url(f'records/{sale.pk}/')).status_code,400)
        self.client.force_login(self.user)
        self.assertEqual(self.client.delete(self.url(f'records/{offense.pk}/')).status_code,403)

    def test_automatic_tardiness_can_be_corrected_with_attendance_permission(self):
        row=Record.objects.create(user=self.user,kind='tardiness',title='Late arrival',occurred_at=self.now,minutes=30,source='attendance_system',external_id='late-test')
        AdminAccess.objects.create(user=self.admin,grants={'attendance':'write'})
        self.client.force_login(self.admin)
        endpoint=self.url(f'records/{row.pk}/')
        self.assertEqual(self.client.patch(endpoint,{'minutes':15},format='json').status_code,200)
        self.assertEqual(self.client.patch(endpoint,{'minutes':0},format='json').status_code,400)
        row.refresh_from_db();self.assertEqual(row.minutes,15)
        self.assertEqual(self.client.delete(endpoint).status_code,204)

    def test_employment_contract_upload_and_private_view_are_atomic(self):
        upload=SimpleUploadedFile('employment.pdf',b'%PDF-1.4\nTest employment contract',content_type='application/pdf')
        response=self.client.post(self.url(f'users/{self.user.pk}/records/'),{'kind':'contract','title':'قرارداد استخدام','occurred_at':self.now.isoformat(),'attachment':upload},format='multipart')
        self.assertEqual(response.status_code,201,response.data)
        self.assertEqual(len(response.data['attachments']),1)
        attachment=PersonnelAttachment.objects.get(record_id=response.data['id'])
        preview=self.client.get(self.url(f'attachments/{attachment.pk}/'));self.assertEqual(preview.status_code,200)
        self.assertIn('inline',preview['Content-Disposition']);self.assertIn('no-store',preview['Cache-Control']);self.assertEqual(preview['X-Content-Type-Options'],'nosniff');preview.close()
        self.client.force_login(self.user);self.assertEqual(self.client.get(self.url(f'attachments/{attachment.pk}/')).status_code,403)
        self.client.force_login(self.admin);AdminAccess.objects.create(user=self.admin,grants={'personnel':'read','accounts':'read'})
        document=self.client.get(self.url(f'attachments/{attachment.pk}/'));self.assertEqual(document.status_code,200);document.close()
        self.assertEqual(self.client.post(self.url(f'users/{self.user.pk}/records/'),{'kind':'contract','title':'No write','occurred_at':self.now.isoformat()},format='json').status_code,403)

    def test_invalid_contract_upload_creates_no_partial_record(self):
        response=self.client.post(self.url(f'users/{self.user.pk}/records/'),{'kind':'contract','title':'Bad file','occurred_at':self.now.isoformat(),'attachment':SimpleUploadedFile('fake.pdf',b'not pdf',content_type='application/pdf')},format='multipart')
        self.assertEqual(response.status_code,400);self.assertFalse(Record.objects.filter(kind='contract').exists())

    def test_equipment_handover_records_numbers_serial_and_date_together(self):
        endpoint=self.url(f'users/{self.user.pk}/equipment/')
        values={'desk_number':'D-01','chair_number':'C-01','phone_serial':'SN-001234','handed_over_at':self.now.isoformat()}
        response=self.client.post(endpoint,values,format='json');self.assertEqual(response.status_code,201,response.data)
        rows=Record.objects.filter(user=self.user,kind__in=['desk','chair','phone'])
        self.assertEqual(rows.count(),3);self.assertEqual({r.kind:r.reference for r in rows},{'desk':'D-01','chair':'C-01','phone':'SN-001234'})
        self.assertTrue(all(r.occurred_at==self.now for r in rows))
        duplicate=self.client.post(self.url(f'users/{self.other.pk}/equipment/'),{'desk_number':'D-NEW','chair_number':'C-01','handed_over_at':self.now.isoformat()},format='json')
        self.assertEqual(duplicate.status_code,400);self.assertFalse(Record.objects.filter(reference='D-NEW').exists())
        self.assertEqual(self.client.post(endpoint,{'handed_over_at':self.now.isoformat()},format='json').status_code,400)
        self.assertEqual(self.client.post(endpoint,{'desk_number':'D-NEW'},format='json').status_code,400)

    def test_equipment_requires_assets_write_and_can_transfer_desk(self):
        AdminAccess.objects.create(user=self.admin,grants={'accounts':'write','assets':'read'})
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(self.url(f'users/{self.user.pk}/equipment/'),{'desk_number':'D-2','handed_over_at':self.now.isoformat()},format='json').status_code,403)
        self.client.force_login(self.super)
        self.client.post(self.url(f'users/{self.user.pk}/equipment/'),{'desk_number':'D-2','handed_over_at':self.now.isoformat()},format='json')
        row=Record.objects.get(kind='desk',reference='D-2')
        response=self.client.post(self.url(f'records/{row.pk}/transfer/'),{'user_id':self.other.pk,'occurred_at':timezone.now().isoformat()},format='json')
        self.assertEqual(response.status_code,201,response.data);row.refresh_from_db();self.assertEqual(row.status,'closed')
        self.assertEqual(Record.objects.get(kind='desk',reference='D-2',status='active').user,self.other)

    def test_contract_rollback_removes_new_file(self):
        from django.conf import settings
        from pathlib import Path
        with patch('learning.personnel.audit',side_effect=RuntimeError('Simulated audit failure')):
            with self.assertRaises(RuntimeError):
                self.client.post(self.url(f'users/{self.user.pk}/records/'),{'kind':'contract','title':'Rollback contract','occurred_at':self.now.isoformat(),'attachment':SimpleUploadedFile('employment.pdf',b'%PDF-1.4\nRollback sample',content_type='application/pdf')},format='multipart')
        self.assertFalse(Record.objects.filter(kind='contract').exists())
        self.assertFalse(list(Path(settings.VIDEO_ROOT).rglob('*.pdf')))

    def test_word_contract_download_and_nullable_end_date_with_upload(self):
        row=Record.objects.create(user=self.user,kind='contract',title='Employment',occurred_at=self.now,ended_at=self.now+timedelta(days=30))
        response=self.client.patch(self.url(f'records/{row.pk}/'),{'ended_at':'','attachment':SimpleUploadedFile('employment.docx',b'PK\x03\x04Word test',content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document')},format='multipart')
        self.assertEqual(response.status_code,200,response.data);row.refresh_from_db();self.assertIsNone(row.ended_at)
        attachment=PersonnelAttachment.objects.get(record=row)
        response=self.client.get(self.url(f'attachments/{attachment.pk}/'));self.assertEqual(response.status_code,200);self.assertIn('attachment',response['Content-Disposition']);response.close()

    def test_images_upload_in_each_payroll_and_guarantee_section_with_the_record(self):
        from .test_personal_profiles import PNG
        for kind in ['salary','payment','payslip','receipt','agreement','promissory','check']:
            with self.subTest(kind=kind):
                response=self.client.post(self.url(f'users/{self.user.pk}/records/'),{'kind':kind,'title':'Sample '+kind,'occurred_at':self.now.isoformat(),'period':'2026-11','amount':'100','reference':'SAMPLE-'+kind,'attachment':SimpleUploadedFile(kind+'.png',PNG,content_type='image/png')},format='multipart')
                self.assertEqual(response.status_code,201,response.data);self.assertEqual(len(response.data['attachments']),1)
                attachment=response.data['attachments'][0];self.assertEqual(attachment['mime_type'],'image/png')
                image=self.client.get(attachment['url']);self.assertEqual(image.status_code,200);self.assertIn('inline',image['Content-Disposition']);image.close()
