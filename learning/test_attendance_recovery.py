import json
import uuid
from datetime import datetime,timedelta,date
from unittest.mock import patch
from zoneinfo import ZoneInfo
from django.test import TestCase,override_settings
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .attendance import normalize_vendor,BatchSerializer
from .attendance_recovery import process_next,prepare_records,fetch_history,RecoveryError
from .models import AttendanceRecovery,ClockEvent,ClockIdentity,AuditLog
from .personnel_models import PersonnelRecord,SMSOutbox

TZ=ZoneInfo('Asia/Tehran')

@override_settings(ATTENDANCE_RECOVERY_URL='http://vendor.test',ATTENDANCE_NATIVE_UTC_SERIALS={'device'},ATTENDANCE_RECOVERY_EARLIEST_DAY='2026-11-16')
class RecoveryTests(TestCase):
    def setUp(self):
        self.admin=get_user_model().objects.create_superuser(username='recovery-admin',password='x')
        self.user=get_user_model().objects.create_user(username='+989121234574')
        ClockIdentity.objects.create(user=self.user,source='zamanpardaz',serial_number='device',enrollid=1)
        self.client=APIClient();self.client.force_authenticate(self.admin)
        self.now=datetime(2026,11,16,17,tzinfo=TZ)
        self.clock=patch('django.utils.timezone.now',return_value=self.now);self.clock.start();self.addCleanup(self.clock.stop)
        self.row={'enrollid':1,'time':'2026-11-16 06:47:00','mode':8,'inout':0,'event':0}
        self.url='/api/admin/attendance/recovery/'

    def submit(self,**changes):
        payload={'id':str(uuid.uuid4()),'day':'2026-11-16','serial':'device'}|changes
        return self.client.post(self.url,payload,format='json')

    def stored(self,row=None,**extra):
        row=row or self.row
        f=BatchSerializer(data=normalize_vendor({'cmd':'sendlog','sn':'device','count':1,'record':[row]}));f.is_valid(raise_exception=True)
        return ClockEvent.objects.create(source='zamanpardaz',**(f.validated_data['records'][0]|extra))

    def test_permissions_date_bounds_and_idempotent_single_job(self):
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get(self.url).status_code,403)
        self.assertEqual(self.submit().status_code,403)
        from .personnel_models import AdminAccess
        reader=get_user_model().objects.create_user(username='recovery-reader',is_staff=True)
        AdminAccess.objects.create(user=reader,grants={'attendance':'read'})
        self.client.force_authenticate(reader)
        self.assertEqual(self.client.get(self.url).status_code,200)
        self.assertEqual(self.submit().status_code,403)
        self.client.force_authenticate(self.admin)
        for changes in ({'day':'2026-11-17'},{'day':'2026-11-15'},{'serial':'unknown'}):
            self.assertEqual(self.submit(**changes).status_code,400)
        first=self.submit();self.assertEqual(first.status_code,202)
        self.assertEqual(self.submit(id=str(first.data['id'])).status_code,200)
        self.assertEqual(self.submit(id=str(first.data['id']),day='2026-11-16',serial='device').status_code,200)
        self.assertEqual(self.submit().status_code,409)
        self.assertEqual(AttendanceRecovery.objects.count(),1)
        self.assertEqual(self.client.get(self.url).data['devices'],['device'])
        with override_settings(ATTENDANCE_RECOVERY_URL=''):
            self.assertEqual(self.submit().status_code,400)

    def test_import_deduplication_timezone_and_no_financial_side_effects(self):
        self.submit()
        with patch('learning.attendance_recovery.fetch_history',return_value=[self.row,self.row]),patch('learning.attendance_recovery.backup_database') as backup:
            self.assertTrue(process_next());backup.assert_called_once()
        job=AttendanceRecovery.objects.get()
        self.assertEqual((job.state,job.scanned,job.restored,job.existing),('succeeded',1,1,0))
        event=ClockEvent.objects.get()
        self.assertEqual(event.attendance_at.astimezone(TZ).strftime('%H:%M'),'10:17')
        self.assertEqual(event.user_id,self.user.pk)
        self.assertEqual(event.time.astimezone(TZ).strftime('%H:%M'),'06:47')
        self.assertFalse(PersonnelRecord.objects.exists());self.assertFalse(SMSOutbox.objects.exists())
        self.assertEqual(AuditLog.objects.filter(action='attendance_history_restored').count(),1)
        self.submit()
        with patch('learning.attendance_recovery.fetch_history',return_value=[self.row]),patch('learning.attendance_recovery.backup_database') as duplicate_backup:
            process_next()
            duplicate_backup.assert_not_called()
        self.assertEqual(ClockEvent.objects.count(),1)
        self.assertEqual(sum(j.restored for j in AttendanceRecovery.objects.all()),1)
        self.assertEqual(sum(j.existing for j in AttendanceRecovery.objects.all()),1)

    def test_preserves_live_timestamp_and_corrects_proven_queued_upload(self):
        actual=datetime(2026,11,16,10,17,tzinfo=TZ)
        live=self.stored(attendance_at=actual+timedelta(seconds=20),user=self.user)
        live.received_at=live.attendance_at;live.save(update_fields=['received_at'])
        row2=self.row|{'enrollid':2,'time':'2026-11-16 07:00:00'}
        queued=self.stored(row2,attendance_at=self.now)
        original=live.attendance_at
        self.submit()
        with patch('learning.attendance_recovery.fetch_history',return_value=[self.row,row2]),patch('learning.attendance_recovery.backup_database'):
            process_next()
        live.refresh_from_db();queued.refresh_from_db()
        self.assertEqual(live.attendance_at,original)
        self.assertEqual(queued.attendance_at.astimezone(TZ).strftime('%H:%M'),'10:30')
        job=AttendanceRecovery.objects.get()
        self.assertEqual((job.scanned,job.restored,job.corrected,job.existing,job.unmapped),(2,0,1,1,1))

    def test_reviewed_timestamp_is_never_rewritten(self):
        event=self.stored(attendance_at=self.now,user=self.user)
        AuditLog.objects.create(action='attendance_fine_receipt_reviewed',object_type='ClockEvent',object_id=str(event.pk))
        self.submit()
        with patch('learning.attendance_recovery.fetch_history',return_value=[self.row]),patch('learning.attendance_recovery.backup_database'):
            process_next()
        event.refresh_from_db()
        self.assertEqual(event.attendance_at,self.now)
        self.assertEqual(AttendanceRecovery.objects.get().corrected,0)

    def test_conflict_rolls_back_whole_import(self):
        bad=self.stored();bad.mode=99;bad.save(update_fields=['mode'])
        self.submit()
        with patch('learning.attendance_recovery.fetch_history',return_value=[self.row|{'enrollid':2},self.row]),patch('learning.attendance_recovery.backup_database'):
            process_next()
        self.assertEqual(AttendanceRecovery.objects.get().state,'failed')
        self.assertEqual(ClockEvent.objects.count(),1)
        self.assertFalse(AuditLog.objects.filter(action='attendance_history_restored').exists())

    def test_failure_releases_slot_and_stale_job_can_retry(self):
        self.submit()
        with patch('learning.attendance_recovery.fetch_history',side_effect=TimeoutError):process_next()
        job=AttendanceRecovery.objects.get();self.assertEqual(job.state,'failed');self.assertIsNone(job.active_slot)
        self.assertEqual(self.submit().status_code,202)
        AttendanceRecovery.objects.filter(active_slot=True).update(created_at=self.now-timedelta(minutes=11))
        self.assertFalse(process_next())
        self.assertEqual(self.submit().status_code,202)

    def test_validation_filtering_and_failed_backup_make_no_changes(self):
        response=self.submit();job=AttendanceRecovery.objects.get(pk=response.data['id'])
        outside=self.row|{'time':'2026-11-15 23:59:00'} # UTC previous day is still today's Tehran date.
        self.assertEqual(len(prepare_records(job,[outside])),1)
        self.assertEqual(prepare_records(job,[self.row|{'time':'2026-11-15 10:00:00'}]),[])
        with self.assertRaises(RecoveryError):prepare_records(job,[self.row|{'time':'bad'}])
        with self.assertRaises(RecoveryError):prepare_records(job,[self.row|{'time':'2026-11-16 23:00:00'}])
        with patch('learning.attendance_recovery.fetch_history',return_value=[self.row]),patch('learning.attendance_recovery.backup_database',side_effect=RecoveryError('Disk space')):
            process_next()
        self.assertFalse(ClockEvent.objects.exists());job.refresh_from_db();self.assertEqual(job.state,'failed')

    def test_changed_plan_without_backup_rolls_back_and_requests_retry(self):
        self.submit()
        with patch('learning.attendance_recovery.fetch_history',return_value=[self.row]), \
                patch('learning.attendance_recovery.needs_backup',return_value=False), \
                patch('learning.attendance_recovery.backup_database') as backup:
            process_next();backup.assert_not_called()
        self.assertFalse(ClockEvent.objects.exists())
        self.assertEqual(AttendanceRecovery.objects.get().state,'failed')

    def test_signalr_pagination_is_complete_and_biometric_fields_are_discarded(self):
        class Reply:
            def __init__(self,data):self.data=data
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,*args):return self.data
            def close(self):pass
        batch={'sn':'device','ret':'getalllog','result':True,'count':2,'from':0,'to':1,'record':json.dumps([self.row|{'pic':'ignored'}])}
        page=lambda b:(json.dumps({'type':1,'target':'ReceiveGetAllLogVm','arguments':[[b]]})+'\x1e').encode()
        replies=[Reply(b'{"connectionToken":"test"}'),Reply(b''),Reply(b''),Reply(b'{}\x1e'),Reply(b'OK'),Reply(page(batch)),Reply(page(batch|{'from':1,'to':2,'record':json.dumps([self.row|{'enrollid':2}])})),Reply(b'')]
        with patch('learning.attendance_recovery.build_opener') as factory:
            factory.return_value.open.side_effect=replies
            rows=fetch_history(date(2026,11,16),'device')
        self.assertEqual(len(rows),2);self.assertNotIn('pic',rows[0])
        self.assertEqual([r['enrollid'] for r in rows],[1,2])

@override_settings(ATTENDANCE_IMPORT_TOKEN='test-clock', ATTENDANCE_NATIVE_UTC_SERIALS={'device'}, ATTENDANCE_RECOVERY_EARLIEST_DAY='2026-11-16')
class QueuedUploadTests(TestCase):
    def test_previous_day_upload_cannot_create_false_exit_and_replay_is_stable(self):
        from learning.attendance_report import daily_row
        from learning.models import AttendancePolicy
        from learning.attendance_penalties import day_events
        user=get_user_model().objects.create_user(username='queued-person')
        ClockIdentity.objects.create(user=user,source='zamanpardaz',serial_number='device',enrollid=1)
        received=datetime(2026,11,22,10,8,tzinfo=TZ)
        # Previous day's exit and today's arrival uploaded together after outage.
        rows=[{'enrollid':1,'time':t,'mode':8,'inout':0,'event':0} for t in
              ['2026-11-21 14:30:00','2026-11-22 06:00:00']]
        payload={'cmd':'sendlog','sn':'device','count':2,'record':rows}
        client=APIClient();client.credentials(HTTP_AUTHORIZATION='Bearer test-clock')
        with patch('learning.attendance.timezone.now',return_value=received):
            self.assertEqual(client.post('/api/integrations/attendance/',payload,format='json').status_code,200)
        scans=list(day_events(date(2026,11,22)))
        self.assertEqual(len(scans),1)
        row=daily_row([(e,e.effective_at.astimezone(TZ)) for e in scans],user,AttendancePolicy())
        self.assertEqual(row['status'],'open');self.assertIsNone(row['exit'])
        self.assertEqual(row['entry'],datetime(2026,11,22,9,30,tzinfo=TZ).isoformat())
        with patch('learning.attendance.timezone.now',return_value=received+timedelta(hours=1)):
            response=client.post('/api/integrations/attendance/',payload,format='json')
        self.assertEqual(response.data['duplicates'],2)
        self.assertEqual(ClockEvent.objects.count(),2)
        self.assertEqual(AuditLog.objects.filter(action='attendance_queued_upload_timestamp').count(),2)
        self.assertFalse(PersonnelRecord.objects.exists());self.assertFalse(SMSOutbox.objects.exists())

    def test_unknown_clock_preserves_server_time_and_future_verified_clock_rejected(self):
        from learning.attendance import occurrence_time
        from rest_framework.exceptions import ValidationError
        received=datetime(2026,11,22,10,8,tzinfo=TZ)
        raw={'enrollid':1,'time':'2026-11-22 08:00:00','mode':8,'inout':0,'event':0}
        f=BatchSerializer(data=normalize_vendor({'cmd':'sendlog','sn':'device','count':1,'record':[raw]}))
        f.is_valid(raise_exception=True);row=f.validated_data['records'][0]
        with self.assertRaises(ValidationError):occurrence_time('zamanpardaz',row,received)
        self.assertEqual(occurrence_time('other',row,received),received)
