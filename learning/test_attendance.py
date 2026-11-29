from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo
from django.test import TestCase, override_settings
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .models import ClockEvent, ClockIdentity

@override_settings(ATTENDANCE_IMPORT_TOKEN='test-clock-token')
class ClockIntakeTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION='Bearer test-clock-token')
        self.row = dict(external_id='1', serial_number='ZPET08119937', enrollid=12, time='2026-11-10T15:00:00+03:30', mode=1, inout=0, event=0)
    def post(self, rows=None):
        return self.client.post('/api/integrations/attendance/', {'source':'zamanpardaz','records':rows or [self.row]}, format='json')
    def test_intake_retry_and_mapping(self):
        user = get_user_model().objects.create_user(username='clock-user')
        ClockIdentity.objects.create(source='zamanpardaz',serial_number=self.row['serial_number'],enrollid=12,user=user)
        self.assertEqual(self.post().data, {'created':1,'duplicates':0,'unmapped':0})
        self.assertEqual(self.post().data['duplicates'], 1)
        self.assertEqual(ClockEvent.objects.get().user, user)
    def test_live_scan_uses_server_time_and_retry_keeps_original_time(self):
        server_time = datetime(2026, 11, 11, 0, 1, tzinfo=ZoneInfo('Asia/Tehran'))
        with patch('learning.attendance.timezone.now', return_value=server_time):
            self.assertEqual(self.post().data['created'], 1)
        with patch('learning.attendance.timezone.now', return_value=server_time + timedelta(minutes=20)):
            self.assertEqual(self.post().data['duplicates'], 1)
        obj = ClockEvent.objects.get()
        self.assertEqual(obj.attendance_at, server_time)
        self.assertNotEqual(obj.time, obj.attendance_at)

    def test_conflicting_retry_rolls_back_entire_batch(self):
        self.post()
        result = self.post([{**self.row,'external_id':'2'}, {**self.row,'mode':9}])
        self.assertEqual(result.status_code,400)
        self.assertEqual(ClockEvent.objects.count(),1)
    def test_requires_token_and_explicit_timezone(self):
        self.client.credentials()
        self.assertEqual(self.post().status_code,403)
        self.client.credentials(HTTP_AUTHORIZATION='Bearer test-clock-token')
        self.assertEqual(self.post([{**self.row,'time':'2026-11-10T15:00:00'}]).status_code,400)
        self.assertEqual(ClockEvent.objects.count(),0)
    @override_settings(ATTENDANCE_IMPORT_TOKEN='')
    def test_disabled_without_token(self):
        self.assertEqual(self.post().status_code,403)
    def test_unmapped_events_are_preserved(self):
        self.assertEqual(self.post().data['unmapped'],1)
        self.assertIsNone(ClockEvent.objects.get().user_id)
    def test_duplicate_batch_ids_rejected(self):
        self.assertEqual(self.post([self.row,self.row]).status_code,400)
        self.assertFalse(ClockEvent.objects.exists())
    def test_invalid_date_and_batch_limit(self):
        self.assertEqual(self.post([{**self.row,'time':'2026-02-30T15:00:00+03:30'}]).status_code,400)
        self.assertEqual(self.post([{**self.row,'external_id':str(i)} for i in range(501)]).status_code,400)
        self.assertFalse(ClockEvent.objects.exists())
    def test_equivalent_timezone_retry(self):
        self.post()
        self.assertEqual(self.post([{**self.row,'time':'2026-11-10T11:30:00Z'}]).data['duplicates'],1)
    def test_invalid_row_rolls_back_batch(self):
        self.assertEqual(self.post([self.row,{**self.row,'external_id':'2','enrollid':-1}]).status_code,400)
        self.assertFalse(ClockEvent.objects.exists())
    @override_settings(ATTENDANCE_RECOVERY_EARLIEST_DAY="2026-11-11")
    def test_vendor_sendlog_and_retry(self):
        payload = {'cmd':'sendlog','sn':'ZPET08119937','count':1,'logindex':0,'record':[{'enrollid':2,'name':'test','time':'2026-11-11 08:57:44','mode':8,'inout':0,'event':0}]}
        url='/api/integrations/attendance/'
        self.assertEqual(self.client.post(url,payload,format='json').data['created'],1)
        payload['record'][0]['name']='changed encoding'
        self.assertEqual(self.client.post(url,payload,format='json').data['duplicates'],1)
        obj=ClockEvent.objects.get()
        self.assertEqual(obj.time.isoformat(),'2026-11-11T05:27:44+00:00')
        self.assertEqual(obj.serial_number,'ZPET08119937')
        payload['count']=2
        self.assertEqual(self.client.post(url,payload,format='json').status_code,400)

class AttendanceReportTests(TestCase):
    def setUp(self):
        self.admin=get_user_model().objects.create_superuser(username='report-admin',password='x')
        self.user=get_user_model().objects.create_user(username='employee')
        self.client=APIClient();self.client.force_login(self.admin)
        ClockIdentity.objects.create(source='zamanpardaz',serial_number='clock',enrollid=2,user=self.user)
    def event(self, hour, key):
        return ClockEvent.objects.create(source='zamanpardaz',serial_number='clock',external_id=key,enrollid=2,name='',time=datetime(2026,11,11,hour,tzinfo=ZoneInfo('Asia/Tehran')),mode=8,inout=0,event=0)
    def report(self,extra=''):
        return self.client.get('/api/admin/attendance/?start=2026-11-11&end=2026-11-11'+extra)
    def test_chronological_pairs_exclude_breaks_and_ignore_reentry_after_closing(self):
        self.event(17, 'second-exit')
        self.event(8, 'first-entry')
        self.event(12, 'first-exit')
        self.event(13, 'second-entry')
        self.event(19, 'third-entry')
        response = self.report()
        self.assertEqual(response.status_code, 200)
        row = response.data['results'][0]
        self.assertEqual(row['minutes'], 480)
        self.assertEqual(row['scans'], 5)
        self.assertEqual([event['kind'] for event in row['events']], ['entry', 'exit', 'entry', 'exit', 'after_hours'])
        self.assertEqual(row['entry'], '2026-11-11T08:00:00+03:30')
        self.assertEqual(row['exit'], '2026-11-11T17:00:00+03:30')
        self.assertEqual(row['user_id'], self.user.pk)
        self.assertEqual(self.report('&status=open').data['count'], 0)

    def test_closing_time_entry_is_fined_and_can_exit_after_closing(self):
        self.event(18, 'last-allowed-entry')
        self.event(19, 'late-exit')
        self.event(20, 'after-hours-entry')
        row = self.report().data['results'][0]
        self.assertEqual([event['kind'] for event in row['events']], ['entry', 'exit', 'after_hours'])
        self.assertEqual(row['exit'], '2026-11-11T19:00:00+03:30')
        self.assertEqual(row['minutes'], 60)
        self.assertEqual(row['late_minutes'], 480)
        self.assertEqual(row['penalty_tomans'], 2208000)

    def test_first_scan_after_closing_does_not_open_attendance(self):
        event = self.event(18, 'too-late')
        ClockEvent.objects.filter(pk=event.pk).update(time=event.time + timedelta(seconds=1))
        self.assertEqual(self.report().data['count'], 0)

    def test_checkout_requires_ten_minutes_but_reentry_can_be_immediate(self):
        start = self.event(8, 'entry').time
        for key, offset in [('too-early', 599), ('exit', 600), ('reentry', 601), ('second-exit', 1201)]:
            item = self.event(8, key)
            ClockEvent.objects.filter(pk=item.pk).update(time=start + timedelta(seconds=offset))
        row = self.report().data['results'][0]
        self.assertEqual(row['minutes'], 20)
        self.assertEqual([event['kind'] for event in row['events']], ['entry', 'too_early', 'exit', 'entry', 'exit'])

    def test_penalty_threshold_and_whole_additional_minutes(self):
        entry = self.event(10, 'entry')
        for seconds, amount in [(419, 0), (420, 32200), (479, 32200), (480, 36800), (600, 46000), (640, 46000)]:
            with self.subTest(seconds=seconds):
                ClockEvent.objects.filter(pk=entry.pk).update(time=entry.time + timedelta(seconds=seconds))
                self.assertEqual(self.report().data['results'][0]['penalty_tomans'], amount)

    def test_policy_changes_are_audited_and_require_write_access(self):
        from .models import AuditLog
        from .personnel_models import AdminAccess
        self.event(11, 'entry')
        url = '/api/admin/attendance/policy/'
        values = {'start_time':'10:51','late_threshold_minutes':7,'base_penalty_tomans':100,'extra_penalty_tomans':25}
        self.assertEqual(self.client.put(url, values, format='json').status_code, 200)
        self.assertEqual(self.report('&penalty=1').data['results'][0]['penalty_tomans'], 225)
        self.assertEqual(AuditLog.objects.get(action='attendance_policy_updated').metadata['before']['base_penalty_tomans'], 32000)
        staff = get_user_model().objects.create_user(username='policy-reader', is_staff=True)
        AdminAccess.objects.create(user=staff, grants={'attendance':'read'})
        self.client.force_login(staff)
        self.assertEqual({key:self.client.get(url).data[key] for key in values}, values)
        self.assertEqual(self.client.put(url, values, format='json').status_code, 403)

    def test_tardiness_exemption_preserves_lateness_and_can_be_revoked(self):
        from .models import AuditLog
        from .personnel_models import AdminAccess
        self.user.username = '+989121234567'
        self.user.first_name, self.user.last_name = 'کارمند', 'نمونه'
        self.user.save()
        self.event(11, 'late')
        url = '/api/admin/attendance/policy/exemptions/'
        self.assertEqual(self.client.get(url, {'search':'۰۹۱۲۱۲۳۴۵۶۷'}).data[0]['id'], self.user.pk)
        self.assertEqual(self.client.get(url, {'search':'کارمند نمونه'}).data[0]['id'], self.user.pk)
        for _ in range(2):
            self.assertEqual(self.client.put(url, {'user_id':self.user.pk}, format='json').status_code, 200)
        self.assertEqual(AuditLog.objects.filter(action='attendance_exemption_added').count(), 1)
        self.assertEqual(len(self.client.get(url).data), 1)
        self.assertEqual(self.client.get(url, {'search':'نمونه'}).data, [])
        report = self.report('&penalty=0').data
        self.assertEqual(report['results'][0]['late_minutes'], 60)
        self.assertTrue(report['results'][0]['penalty_exempt'])
        self.assertEqual(report['summary']['penalty_tomans'], 0)
        self.assertEqual(self.report('&penalty=1').data['count'], 0)
        self.assertEqual(self.client.delete(url, {'user_id':self.user.pk}, format='json').status_code, 200)
        self.assertGreater(self.report().data['results'][0]['penalty_tomans'], 0)
        reader = get_user_model().objects.create_user(username='attendance-exemption-reader', is_staff=True)
        AdminAccess.objects.create(user=reader, grants={'attendance':'read'})
        self.client.force_login(reader)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.put(url, {'user_id':self.user.pk}, format='json').status_code, 403)
        self.assertEqual(self.client.delete(url, {'user_id':self.user.pk}, format='json').status_code, 403)

    def test_single_scan_open_and_simultaneous_scan_not_exit(self):
        self.event(8,'one');self.event(8,'two')
        row=self.report().data['results'][0]
        self.assertIsNone(row['exit']);self.assertEqual(row['status'],'open')
    def test_server_time_controls_local_day_and_display(self):
        event = self.event(23, 'drifting-clock')
        ClockEvent.objects.filter(pk=event.pk).update(attendance_at=event.time + timedelta(hours=2))
        self.assertEqual(self.report().data['count'], 0)
        row = self.client.get('/api/admin/attendance/?start=2026-11-12&end=2026-11-12').data['results'][0]
        self.assertEqual(row['entry'], '2026-11-12T01:00:00+03:30')
        self.assertEqual(row['events'][0]['timestamp_source'], 'server')

    def test_permissions_and_invalid_range(self):
        self.client.force_authenticate(self.user)
        self.assertEqual(self.report().status_code,403)
        from .personnel_models import AdminAccess
        staff=get_user_model().objects.create_user(username='attendance-reader',is_staff=True)
        AdminAccess.objects.create(user=staff,grants={'attendance':'read'})
        self.client.force_login(staff);self.client.force_authenticate(staff)
        self.assertEqual(self.report().status_code,200)
        self.assertEqual(self.client.get('/api/admin/attendance/?start=2026-11-12&end=2026-11-11').status_code,400)
    def test_csv_and_unmapped(self):
        self.event(8,'one');ClockIdentity.objects.all().delete()
        self.assertEqual(self.report('&status=unmapped').data['count'],1)
        r=self.report('&export=csv');self.assertEqual(r.status_code,200)
        self.assertIn('text/csv',r['Content-Type'])
    def test_mapping_historical_unmapped_and_conflict(self):
        self.event(8,'one');ClockIdentity.objects.all().delete()
        url='/api/admin/attendance/mappings/'
        payload={'source':'zamanpardaz','serial':'clock','enrollid':2,'user_id':self.user.pk}
        self.assertEqual(self.client.post(url,payload,format='json').status_code,200)
        self.assertEqual(self.report().data['results'][0]['user_id'],self.user.pk)
        self.assertEqual(self.client.post(url,{**payload,'user_id':self.admin.pk},format='json').status_code,400)
    def test_next_tehran_day_starts_new_entry(self):
        self.event(18,'late')
        ClockEvent.objects.create(source='zamanpardaz',serial_number='clock',external_id='next',enrollid=2,name='',time=datetime(2026,11,12,0,1,tzinfo=ZoneInfo('Asia/Tehran')),mode=8,inout=0,event=0)
        response=self.client.get('/api/admin/attendance/?start=2026-11-11&end=2026-11-12')
        self.assertEqual(response.data['count'],2)
        self.assertTrue(all(r['status']=='open' for r in response.data['results']))
    def test_team_filter_and_mapping_read_only_permission(self):
        from .personnel_models import Team,TeamMembership,AdminAccess
        from django.utils import timezone
        self.event(8,'one')
        team=Team.objects.create(name='Attendance team')
        self.assertEqual(self.report('&team='+str(team.pk)).data['count'],0)
        TeamMembership.objects.create(team=team,user=self.user,started_at=timezone.now())
        self.assertEqual(self.report('&team='+str(team.pk)).data['count'],1)
        staff=get_user_model().objects.create_user(username='reader',is_staff=True)
        AdminAccess.objects.create(user=staff,grants={'attendance':'read'})
        self.client.force_login(staff)
        self.assertEqual(self.client.get('/api/admin/attendance/mappings/').status_code,200)
        self.assertEqual(self.client.post('/api/admin/attendance/mappings/',{},format='json').status_code,403)
    def test_employee_file_isolation_and_export(self):
        self.event(8,'own')
        other=get_user_model().objects.create_user(username='another-employee')
        self.assertEqual(self.report('&user_id='+str(self.user.pk)).data['count'],1)
        self.assertEqual(self.report('&user_id='+str(other.pk)).data['count'],0)
        csv=self.report('&user_id='+str(other.pk)+'&export=csv').content.decode('utf-8-sig')
        self.assertEqual(len(csv.splitlines()),1)
    def test_mapping_metadata_filtered_to_employee_and_observed_serial(self):
        self.event(8,'one')
        other=get_user_model().objects.create_user(username='unrelated')
        response=self.client.get('/api/admin/attendance/mappings/?user_id='+str(other.pk))
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.data['mappings'],[])
        self.assertEqual(response.data['devices'][0]['serial_number'],'clock')
        self.assertEqual(response.data['declared_device_serial'],'54C9E409')
        self.assertNotIn('employees',response.data)

@override_settings(ATTENDANCE_IMPORT_TOKEN='test-clock-token')
class AttendanceFineTests(TestCase):
    def test_first_live_scan_creates_one_personnel_fine_and_sms(self):
        from django.core.management import call_command
        from .models import AttendancePolicy
        from .personnel_models import PersonnelRecord, SMSOutbox
        user = get_user_model().objects.create_user(username='+989121234567')
        ClockIdentity.objects.create(source='clock', serial_number='device', enrollid=8, user=user)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION='Bearer test-clock-token')
        entry = datetime(2026, 11, 14, 10, 9, tzinfo=ZoneInfo('Asia/Tehran'))

        def scan(key, at, device_time=None):
            with patch('learning.attendance.timezone.now', return_value=at):
                response = client.post('/api/integrations/attendance/', {
                    'source': 'clock',
                    'records': [{'external_id': key, 'serial_number': 'device', 'enrollid': 8,
                        'time': (device_time or at).isoformat(), 'mode': 8, 'inout': 0, 'event': 0}],
                }, format='json')
            self.assertEqual(response.status_code, 200)

        scan('entry', entry)
        scan('entry', entry)
        scan('exit', entry + timedelta(minutes=20))
        fine = PersonnelRecord.objects.get(source='attendance_tardiness')
        self.assertEqual((fine.user_id, fine.minutes, fine.amount), (user.pk, 9, 41400))
        body = SMSOutbox.objects.get().broadcast.body
        self.assertIn('۹ دقیقه', body)
        self.assertIn('۴۱٬۴۰۰ تومان', body)
        sender = 'learning.management.commands.process_personnel_sms.import_string'
        with override_settings(PERSONNEL_SMS_SENDER='mock.sender'), patch(sender) as lookup:
            call_command('process_personnel_sms', limit=5)
            call_command('process_personnel_sms', limit=5)
            lookup.return_value.assert_called_once_with(user.username, body)
        tomorrow = entry + timedelta(days=1)
        policy, _ = AttendancePolicy.objects.get_or_create(pk=1)
        policy.tardiness_exempt_users.add(user)
        scan('exempt', tomorrow)
        policy.tardiness_exempt_users.remove(user)
        scan('backlog', tomorrow + timedelta(days=1), device_time=tomorrow)
        self.assertEqual(PersonnelRecord.objects.filter(source='attendance_tardiness').count(), 1)
        self.assertEqual(SMSOutbox.objects.count(), 1)
        closing = tomorrow.replace(hour=18, minute=0) + timedelta(days=2)
        scan('at-closing', closing)
        scan('after-closing', closing + timedelta(hours=1))
        scan('after-closing-next-day', closing + timedelta(days=1, seconds=1))
        fine = PersonnelRecord.objects.get(source='attendance_tardiness', occurred_at=closing)
        self.assertEqual((fine.minutes, fine.amount), (480, 2208000))
        self.assertEqual(PersonnelRecord.objects.filter(source='attendance_tardiness').count(), 2)
        self.assertEqual(SMSOutbox.objects.count(), 2)

    def test_recovered_historical_timestamp_does_not_become_a_verified_live_receipt(self):
        from django.core.management import call_command
        from .personnel_models import PersonnelRecord, SMSOutbox
        user = get_user_model().objects.create_user(username='+989121234573')
        actual = datetime(2026, 11, 16, 14, tzinfo=ZoneInfo('Asia/Tehran'))
        event = ClockEvent.objects.create(source='clock', serial_number='offline',
            external_id='historical', enrollid=1, user=user, time=actual,
            attendance_at=actual, mode=8, inout=0, event=0)
        event.received_at = actual + timedelta(hours=2)
        event.save(update_fields=['received_at'])
        call_command('reconcile_attendance_fines', '2026-11-16', '--apply')
        self.assertFalse(PersonnelRecord.objects.filter(source='attendance_tardiness').exists())
        self.assertFalse(SMSOutbox.objects.exists())

    def test_automation_reconciles_recent_dates(self):
        from django.core.management import call_command
        from io import StringIO
        now = datetime(2026, 11, 16, 12, tzinfo=ZoneInfo('Asia/Tehran'))
        with patch('learning.profile_data.process_due_profiles', return_value=0), \
                patch('learning.management.commands.run_automation_rules.run_automation_rules', return_value=0), \
                patch('django.core.management.call_command') as commands, \
                patch('django.utils.timezone.now', return_value=now):
            from learning.management.commands.run_automation_rules import Command
            Command(stdout=StringIO()).handle(interval=300, once=True)
        self.assertEqual([call.args for call in commands.call_args_list], [
            ('reconcile_attendance_fines', '2026-11-15', '--apply'),
            ('reconcile_attendance_fines', '2026-11-16', '--apply'),
            ('process_absence_penalties',)])

    def test_installed_native_clock_default_and_recovery_of_missing_fine_alert(self):
        from django.conf import settings
        from django.core.management import call_command
        from .personnel_models import PersonnelRecord, SMSOutbox
        from .models import Notification
        from .attendance_penalties import timely_receipt
        user = get_user_model().objects.create_user(username='+989121234569')
        ClockIdentity.objects.create(source='zamanpardaz', serial_number='ZPET08119937', enrollid=18, user=user)
        received = datetime(2026, 11, 16, 10, 17, 31, tzinfo=ZoneInfo('Asia/Tehran'))
        event = ClockEvent.objects.create(source='zamanpardaz', serial_number='ZPET08119937',
            external_id='sendlog:regression', enrollid=18, user=user,
            time=datetime(2026, 11, 16, 6, 47, 20, tzinfo=ZoneInfo('Asia/Tehran')),
            attendance_at=received, mode=8, inout=0, event=0)
        event.received_at = received
        event.save(update_fields=['received_at'])
        self.assertIn('ZPET08119937', settings.ATTENDANCE_NATIVE_UTC_SERIALS)
        self.assertTrue(timely_receipt(event, received))
        call_command('reconcile_attendance_fines', '2026-11-16', '--apply')
        fine = PersonnelRecord.objects.get(source='attendance_tardiness')
        self.assertEqual((fine.minutes, fine.amount), (17, 78200))
        self.assertIn('۱۷ دقیقه و ۳۱ ثانیه', SMSOutbox.objects.get().broadcast.body)
        # Legacy/missed alert is repaired by the scheduled reconciliation.
        SMSOutbox.objects.all().delete()
        Notification.objects.filter(dedupe_key=f'personnel-fine:{fine.pk}').delete()
        call_command('reconcile_attendance_fines', '2026-11-16', '--apply')
        row = SMSOutbox.objects.get()
        row.status = 'sent'
        row.attempts = 1
        row.save()
        call_command('reconcile_attendance_fines', '2026-11-16', '--apply')
        row.refresh_from_db()
        self.assertEqual((row.status, row.attempts), ('sent', 1))
        self.assertEqual(PersonnelRecord.objects.filter(source='attendance_tardiness').count(), 1)
        self.assertEqual(SMSOutbox.objects.count(), 1)
        # Old queued punches still cannot cause receipt-time fines.
        self.assertFalse(timely_receipt(event, received + timedelta(hours=1)))

    @override_settings(ATTENDANCE_NATIVE_UTC_SERIALS={'utc-clock'})
    def test_native_utc_clock_and_reconciliation_share_fine_identity(self):
        from django.core.management import call_command
        from .personnel_models import PersonnelRecord, SMSOutbox, Team, TeamMembership

        user = get_user_model().objects.create_user(username='+989121234568')
        ClockIdentity.objects.create(source='zamanpardaz', serial_number='utc-clock', enrollid=8, user=user)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION='Bearer test-clock-token')
        received = datetime(2026, 11, 15, 10, 9, 28, tzinfo=ZoneInfo('Asia/Tehran'))
        with patch('learning.attendance.timezone.now', return_value=received):
            response = client.post('/api/integrations/attendance/', {
                'cmd': 'sendlog', 'sn': 'utc-clock', 'count': 1,
                'record': [{'enrollid': 8, 'time': '2026-11-15 06:39:10', 'mode': 8, 'inout': 0, 'event': 0}],
            }, format='json')
        self.assertEqual(response.status_code, 200)
        record = PersonnelRecord.objects.get(source='attendance_tardiness')
        self.assertEqual(record.amount, 41400)
        self.assertIn('۹ دقیقه و ۲۸ ثانیه', SMSOutbox.objects.get().broadcast.body)

        call_command('reconcile_attendance_fines', '2026-11-15', '--apply')
        self.assertEqual(PersonnelRecord.objects.count(), 1)
        self.assertEqual(SMSOutbox.objects.count(), 1)
        team = Team.objects.create(name='Fine verification')
        TeamMembership.objects.create(user=user, team=team, started_at=received - timedelta(days=1))
        admin = get_user_model().objects.create_superuser(username='team-fine-admin', password='x')
        client.force_login(admin)
        report = client.get('/api/admin/personnel/reports/', {
            'start': '2026-11-15', 'end': '2026-11-15', 'team': team.pk,
        })
        self.assertEqual(report.status_code, 200)
        self.assertEqual(report.data['results'][0]['penalty_tomans'], '41400.00')


class AttendanceRosterTests(TestCase):
    def test_daily_roster_distinguishes_attendance_absence_leave_and_mapping(self):
        from .personnel_models import PersonnelRecord, Team, TeamMembership

        tz = ZoneInfo('Asia/Tehran')
        start = datetime(2026, 11, 11, tzinfo=tz)
        users = get_user_model().objects
        admin = users.create_superuser(username='roster-admin', password='x')
        team = Team.objects.create(name='Roster Team')

        def employee(name, code=None):
            user = users.create_user(username=name, date_joined=start - timedelta(days=1))
            TeamMembership.objects.create(user=user, team=team, started_at=start - timedelta(days=1))
            if code:
                ClockIdentity.objects.create(source='clock', serial_number='device', enrollid=code, user=user)
            return user

        def punch(code, minute):
            ClockEvent.objects.create(source='clock', serial_number='device', external_id=str(code), enrollid=code,
                time=start.replace(hour=10, minute=minute), mode=8, inout=0, event=0)

        present = employee('present', 11)
        late = employee('late', 22)
        absent = employee('absent', 33)
        on_leave = employee('on-leave', 44)
        unlinked = employee('unlinked')
        punch(11, 1)
        punch(22, 7)
        PersonnelRecord.objects.create(user=on_leave, kind='leave', title='Leave',
            status='approved', occurred_at=start, ended_at=start + timedelta(days=1))
        client = APIClient()
        client.force_authenticate(admin)
        url = '/api/admin/attendance/roster/'
        query = {'day':'2026-11-11', 'team':team.pk}
        data = client.get(url, query).data
        self.assertEqual(data['totals'], {'all':5, 'present':2, 'late':1, 'absent':1, 'leave':1, 'leave_pending':0, 'unmapped':1, 'suspended':0, 'exempt':0, 'holiday':0})
        self.assertEqual({r['id']:r['status'] for r in data['results']}, {
            present.pk:'present', late.pk:'late', absent.pk:'absent', on_leave.pk:'leave', unlinked.pk:'unmapped',
        })
        row = client.get(url, {**query, 'status':'late', 'search':'۲۲', 'checkout':'open'}).data['results'][0]
        self.assertEqual(row['id'], late.pk)
        self.assertIsNone(row['recorded_penalty'])
        self.assertEqual(row['events'][0]['kind'], 'entry')
        self.assertEqual(client.get(url, {**query, 'status':'absent'}).data['results'][0]['id'], absent.pk)
        pending_leave = PersonnelRecord.objects.create(user=absent,kind='leave',title='Pending leave',
            status='pending',occurred_at=start,ended_at=start+timedelta(hours=2),minutes=120)
        self.assertEqual(client.get(url, {**query, 'status':'absent'}).data['count'], 0)
        pending = client.get(url, {**query, 'status':'leave_pending'}).data['results'][0]
        self.assertEqual(pending['id'], absent.pk)
        self.assertEqual(pending['leave'][0]['status'], 'pending')
        pending_leave.status='rejected'
        pending_leave.save()
        PersonnelRecord.objects.create(user=absent,kind='penalty',source='attendance_absence',
            external_id=f'{absent.pk}:2026-11-11',title='Absence fine',amount_minor=220800000,
            occurred_at=start.replace(hour=18))
        absent_row=client.get(url, {**query,'status':'absent','penalty':'recorded'}).data['results'][0]
        self.assertEqual(absent_row['recorded_penalty'], 2208000)
        ClockIdentity.objects.filter(user=on_leave).delete()
        disconnected = client.get(url, {**query, 'device_link':'unlinked'}).data['results']
        self.assertEqual({r['id']:r['status'] for r in disconnected}, {
            on_leave.pk:'leave', unlinked.pk:'unmapped',
        })
        self.assertTrue(all(not r['device_linked'] for r in disconnected))
        linked = client.get(url, {**query, 'device_link':'linked', 'status':'present'}).data['results']
        self.assertEqual({r['id'] for r in linked}, {present.pk, late.pk})
        client.force_authenticate(present)
        self.assertEqual(client.get(url, query).status_code, 403)

    def test_leave_filter_includes_arrivals_and_overlapping_requests(self):
        from .personnel_models import PersonnelRecord
        tz = ZoneInfo('Asia/Tehran')
        start = datetime(2026, 11, 11, tzinfo=tz)
        users = get_user_model().objects
        admin = users.create_superuser(username='leave-roster-admin', password='x')
        person = users.create_user(username='leave-and-arrival', date_joined=start-timedelta(days=1))
        ClockIdentity.objects.create(source='clock', serial_number='device', enrollid=81, user=person)
        ClockEvent.objects.create(source='clock',serial_number='device',external_id='leave-arrival',enrollid=81,
            time=start.replace(hour=10),mode=8,inout=0,event=0)
        def leave(status, begin, end, **kwargs):
            return PersonnelRecord.objects.create(user=person,kind='leave',title='Approved morning leave',
                status=status,occurred_at=begin,ended_at=end,**kwargs)
        approved=leave('approved',start-timedelta(hours=1),start+timedelta(hours=1),details='Medical appointment',minutes=120)
        leave('pending',start+timedelta(hours=2),start+timedelta(hours=3))
        leave('approved',start-timedelta(hours=2),start)  # Ends exactly at midnight: excluded.
        leave('rejected',start,start+timedelta(hours=4))
        leave('approved',start,start+timedelta(hours=4),archived_at=start)
        client=APIClient(); client.force_authenticate(admin)
        url='/api/admin/attendance/roster/'
        result=client.get(url,{'day':start.date(),'status':'leave'}).data
        self.assertEqual(result['count'],1)
        row=result['results'][0]
        self.assertEqual(row['status'],'present')
        self.assertEqual(result['totals']['leave'],1)
        self.assertEqual(result['totals']['leave_pending'],1)
        self.assertEqual(len(row['leave']),2)
        item=next(item for item in row['leave'] if item['id']==str(approved.pk))
        self.assertEqual(item['day_minutes'],60)
        self.assertEqual(item['details'],'Medical appointment')
        self.assertEqual(client.get(url,{'day':start.date(),'status':'leave_pending'}).data['count'],1)
        self.assertEqual(client.get(url,{'day':start.date(),'status':'leave','search':'not-found'}).data['count'],0)
