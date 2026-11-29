from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.test import APIClient
from .models import AttendancePolicy, ClockEvent, ClockIdentity
from .personnel_models import PersonnelRecord
from .attendance_penalties import tardiness

TZ=ZoneInfo('Asia/Tehran')


class LeaveTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_user(username='leave-user',date_joined=datetime(2026,1,1,tzinfo=TZ))
        self.admin=get_user_model().objects.create_superuser(username='leave-admin',password='x')
        self.client=APIClient()
        self.client.force_authenticate(self.user)
        self.now=datetime(2026,11,16,10,tzinfo=TZ)

    def test_exact_minutes_and_quota_are_preserved(self):
        with patch('learning.leave_requests.timezone.now',return_value=self.now):
            total=0
            for offset,minutes in enumerate([15,20,1,79,480]):
                day=(self.now+timedelta(days=offset)).date().isoformat()
                response=self.client.post('/api/leave/requests/',{'day':day,'minutes':minutes},format='json')
                self.assertEqual(response.status_code,201,response.data)
                row=PersonnelRecord.objects.get(pk=response.data['id'])
                self.assertEqual(row.minutes,minutes)
                self.assertEqual(row.ended_at-row.occurred_at,timedelta(minutes=minutes))
                total+=minutes
            balance=self.client.get('/api/leave/requests/').data['allowance']
            self.assertEqual(balance['pending_minutes'],total)
            self.assertEqual(balance['remaining_minutes'],1200-total)

    def test_rejects_ambiguous_fractional_or_out_of_range_duration(self):
        with patch('learning.leave_requests.timezone.now',return_value=self.now):
            for duration in [{},{'minutes':0},{'minutes':481},{'minutes':-1},{'minutes':20.5},{'minutes':'bad'},{'minutes':20,'hours':1}]:
                with self.subTest(duration=duration):
                    r=self.client.post('/api/leave/requests/',{'day':'2026-11-16',**duration},format='json')
                    self.assertEqual(r.status_code,400,r.data)
            self.assertEqual(PersonnelRecord.objects.filter(kind='leave').count(),0)

    def test_allowance_pending_rejection_and_owner_access(self):
        with patch('learning.leave_requests.timezone.now',return_value=self.now):
            ids=[]
            for day,hours in [('2026-11-16',8),('2026-11-17',8),('2026-11-18',4)]:
                response=self.client.post('/api/leave/requests/',{'day':day,'hours':hours},format='json')
                self.assertEqual(response.status_code,201,response.data)
                ids.append(response.data['id'])
            self.assertEqual(self.client.post('/api/leave/requests/',{'day':'2026-11-19','hours':.25},format='json').status_code,400)
            self.assertEqual(self.client.get('/api/leave/requests/').data['allowance']['remaining_minutes'],0)
            self.assertEqual(self.client.put('/api/admin/attendance/leave/',{'id':ids[0],'status':'approved'},format='json').status_code,403)
            self.client.force_authenticate(self.admin)
            self.assertEqual(self.client.put('/api/admin/attendance/leave/',{'id':ids[0],'status':'rejected'},format='json').status_code,200)
            self.client.force_authenticate(self.user)
            self.assertEqual(self.client.get('/api/leave/requests/').data['allowance']['remaining_minutes'],480)

    def test_approved_leave_shifts_lateness_and_absence_is_deduplicated(self):
        policy,_=AttendancePolicy.objects.get_or_create(pk=1)
        policy.absence_effective_date=self.now.date()
        policy.save()
        row=PersonnelRecord.objects.create(user=self.user,kind='leave',source='employee_leave',title='Leave',
            occurred_at=self.now,ended_at=self.now+timedelta(hours=2),minutes=120,status='approved')
        self.assertEqual(tardiness(self.now+timedelta(hours=2,minutes=6),policy,user_id=self.user.pk),(6,0))
        self.assertEqual(tardiness(self.now+timedelta(hours=2,minutes=7),policy,user_id=self.user.pk),(7,32200))
        other=get_user_model().objects.create_user(username='other',date_joined=self.now-timedelta(days=1))
        for code,user in [(1,self.user),(2,other)]:
            ClockIdentity.objects.create(source='clock',serial_number='d',enrollid=code,user=user)
        ClockEvent.objects.create(source='clock',serial_number='d',external_id='one',enrollid=9,
            time=self.now,attendance_at=self.now,mode=8,inout=0,event=0)
        with patch('learning.management.commands.process_absence_penalties.timezone.now',return_value=self.now.replace(hour=19)):
            call_command('process_absence_penalties')
            call_command('process_absence_penalties')
        self.assertFalse(PersonnelRecord.objects.filter(user=self.user,source='attendance_absence').exists())
        fine=PersonnelRecord.objects.get(user=other,source='attendance_absence')
        self.assertEqual(fine.amount,2208000)

    def request_as(self, user, day='2026-11-16', hours=2):
        self.client.force_authenticate(user)
        with patch('learning.leave_requests.timezone.now',return_value=self.now):
            return self.client.post('/api/leave/requests/',{'day':day,'hours':hours},format='json')

    def test_auto_limit_three_people_and_daily_reset(self):
        from .personnel_models import SMSOutbox
        policy=AttendancePolicy.objects.create(leave_auto_approve=True)
        users=[get_user_model().objects.create_user(username=f'+98912123456{i}') for i in range(4)]
        responses=[self.request_as(user) for user in users]
        self.assertTrue(all(r.status_code==201 for r in responses))
        self.assertEqual([r.data['status'] for r in responses],['approved']*3+['pending'])
        self.assertEqual(SMSOutbox.objects.count(),3)
        self.assertTrue(all(row.status=='pending' for row in SMSOutbox.objects.all()))
        self.assertEqual(self.request_as(users[3], '2026-11-17').data['status'],'approved')
        # Raising the limit affects new submissions, not existing pending records.
        policy.leave_auto_daily_limit=5;policy.save()
        newcomer=get_user_model().objects.create_user(username='+989121234570')
        self.assertEqual(self.request_as(newcomer).data['status'],'approved')
        self.assertEqual(PersonnelRecord.objects.get(pk=responses[3].data['id']).status,'pending')
        self.assertEqual(self.request_as(newcomer).status_code,400)
        self.assertEqual(SMSOutbox.objects.count(),5)

    def test_disabled_auto_and_manual_decisions_sms_are_idempotent(self):
        from .personnel_models import SMSOutbox
        from .models import Notification
        from .leave_notifications import notify_leave_decision
        self.user.username='+989121234571';self.user.save()
        row=self.request_as(self.user)
        self.assertEqual(row.data['status'],'pending')
        self.assertFalse(SMSOutbox.objects.exists())
        self.client.force_authenticate(self.admin)
        decision={'id':row.data['id'],'status':'rejected','note':'No coverage'}
        self.assertEqual(self.client.put('/api/admin/attendance/leave/',decision,format='json').status_code,200)
        sms=SMSOutbox.objects.get()
        self.assertIn('رد شد',sms.broadcast.body)
        self.assertIn('۱۴۰۵/۰۸/۲۵',sms.broadcast.body)
        self.assertIn('۲ ساعت',sms.broadcast.body)
        self.assertIn('No coverage',sms.broadcast.body)
        self.assertEqual(Notification.objects.filter(kind='leave_decision').count(),1)
        self.client.put('/api/admin/attendance/leave/',decision,format='json')
        self.assertEqual(SMSOutbox.objects.count(),1)
        decision['status']='approved'
        self.assertEqual(self.client.put('/api/admin/attendance/leave/',decision,format='json').status_code,400)
        another=self.request_as(self.user,'2026-11-17')
        self.client.force_authenticate(self.admin)
        result=self.client.put('/api/admin/attendance/leave/',{'id':another.data['id'],'status':'approved'},format='json')
        self.assertEqual(result.status_code,200)
        self.assertIn('تأیید شد',SMSOutbox.objects.order_by('-pk').first().broadcast.body)
        with patch('learning.management.commands.process_personnel_sms.import_string') as sender:
            call_command('process_personnel_sms',limit=100)
            call_command('process_personnel_sms',limit=100)
            self.assertEqual(sender.return_value.call_count,2)
        self.assertEqual(SMSOutbox.objects.filter(status='sent',attempts=1).count(),2)

    def test_manual_approvals_do_not_use_auto_capacity(self):
        policy=AttendancePolicy.objects.create(leave_auto_approve=True,leave_auto_daily_limit=1)
        other=get_user_model().objects.create_user(username='manual-leave')
        PersonnelRecord.objects.create(user=other,kind='leave',source='employee_leave',title='Manual',status='approved',
            occurred_at=self.now,ended_at=self.now+timedelta(hours=1),minutes=60)
        self.assertEqual(self.request_as(self.user).data['status'],'approved')
        newcomer=get_user_model().objects.create_user(username='new-leave')
        self.assertEqual(self.request_as(newcomer).data['status'],'pending')
        policy.leave_auto_approve=False;policy.save()
        self.assertEqual(self.request_as(newcomer,'2026-11-17').data['status'],'pending')

    def test_auto_monthly_allowance_and_approval_adjusts_existing_penalty(self):
        from .personnel_models import SMSOutbox
        AttendancePolicy.objects.create(leave_auto_approve=True)
        self.user.username='+989121234572';self.user.save()
        entry=self.now+timedelta(hours=1)
        ClockEvent.objects.create(source='clock',serial_number='d',external_id='late',enrollid=1,
            user=self.user,time=entry,attendance_at=entry,mode=8,inout=0,event=0)
        fine=PersonnelRecord.objects.create(user=self.user,kind='penalty',source='attendance_tardiness',
            external_id=f'{self.user.pk}:2026-11-16',title='Fine',occurred_at=entry,amount_minor=10000)
        row=self.request_as(self.user,hours=2)
        self.assertEqual(row.data['status'],'approved')
        fine.refresh_from_db();self.assertEqual(fine.amount,0)
        self.assertEqual(SMSOutbox.objects.filter(status='cancelled').count(),1)
        # The arrival must actually have occurred before it can restore quota.
        self.now=entry
        self.assertEqual(self.request_as(self.user,'2026-11-17',8).data['status'],'approved')
        self.assertEqual(self.request_as(self.user,'2026-11-18',8).data['status'],'approved')
        self.assertEqual(self.request_as(self.user,'2026-11-19',2).data['status'],'approved')
        self.assertEqual(self.request_as(self.user,'2026-11-20',.25).status_code,201)

    def test_policy_partial_updates_preserve_unrelated_settings_and_validate_limits(self):
        policy=AttendancePolicy.objects.create(base_penalty_tomans=55000)
        self.client.force_authenticate(self.admin)
        url='/api/admin/attendance/policy/'
        self.assertEqual(self.client.put(url,{'leave_auto_approve':True,'leave_auto_daily_limit':5},format='json').status_code,200)
        policy.refresh_from_db()
        self.assertTrue(policy.leave_auto_approve)
        self.assertEqual(policy.base_penalty_tomans,55000)
        self.assertEqual(policy.leave_auto_daily_limit,5)
        for invalid in (0,-1,1001,1.5):
            self.assertEqual(self.client.put(url,{'leave_auto_daily_limit':invalid},format='json').status_code,400)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.put(url,{'leave_auto_approve':False},format='json').status_code,403)

    def test_decision_and_sms_roll_back_together(self):
        AttendancePolicy.objects.create(leave_auto_approve=True)
        with patch('learning.leave_notifications.notify_leave_decision',side_effect=RuntimeError('test rollback')):
            with self.assertRaises(RuntimeError):self.request_as(self.user)
        self.assertFalse(PersonnelRecord.objects.filter(kind='leave').exists())

    def test_custom_range_and_restricted_manual_approval(self):
        AttendancePolicy.objects.create(leave_auto_approve=True, leave_auto_daily_limit=3)
        users = [self.user] + [get_user_model().objects.create_user(username=f'capacity-{i}') for i in range(3)]
        rows = []
        with patch('learning.leave_requests.timezone.now', return_value=self.now):
            for user in users:
                self.client.force_authenticate(user)
                response = self.client.post('/api/leave/requests/', {
                    'day':self.now.date(), 'start_time':'12:00', 'end_time':'14:00',
                }, format='json')
                self.assertEqual(response.status_code, 201, response.data)
                self.assertEqual(response.data['minutes'], 120)
                row = PersonnelRecord.objects.get(pk=response.data['id'])
                self.assertEqual(row.occurred_at.astimezone(TZ).hour, 12)
                self.assertEqual(row.ended_at.astimezone(TZ).hour, 14)
                rows.append(row)
            self.assertEqual([row.status for row in rows], ['approved']*3 + ['pending'])
            invalid = self.client.post('/api/leave/requests/', {
                'day':self.now.date(), 'start_time':'17:00', 'end_time':'19:00',
            }, format='json')
            self.assertEqual(invalid.status_code, 400)
        self.client.force_authenticate(self.admin)
        payload = {'id':str(rows[-1].pk), 'status':'approved'}
        policy = AttendancePolicy.objects.get()
        policy.leave_blocked_users.add(users[-1])
        self.assertEqual(self.client.put('/api/admin/attendance/leave/', payload, format='json').status_code, 403)
        rows[-1].refresh_from_db()
        self.assertEqual(rows[-1].status, 'pending')

    def test_lateness_counts_only_uncovered_time_before_arrival(self):
        from .attendance_penalties import delay_seconds
        policy = AttendancePolicy.objects.create()
        for offset, end, status in [(0, 30, 'approved'), (45, 120, 'approved'),
                                    (60, 90, 'approved'), (30, 45, 'pending')]:
            PersonnelRecord.objects.create(
                user=self.user, kind='leave', title='Leave', status=status,
                occurred_at=self.now+timedelta(minutes=offset),
                ended_at=self.now+timedelta(minutes=end), minutes=end-offset,
            )
        noon = self.now+timedelta(hours=2)
        self.assertEqual(delay_seconds(noon, policy, self.user.pk), 15*60)
        self.assertEqual(tardiness(noon, policy, user_id=self.user.pk), (15, 69000))
        PersonnelRecord.objects.filter(user=self.user, status='pending').update(status='approved')
        self.assertEqual(tardiness(noon, policy, user_id=self.user.pk), (0, 0))
        later = noon+timedelta(minutes=7, seconds=31)
        self.assertEqual(delay_seconds(later, policy, self.user.pk), 451)
        self.assertEqual(tardiness(later, policy, user_id=self.user.pk), (7, 32200))

    def test_verified_leave_return_fine_and_end_of_day_exception(self):
        from .attendance_penalties import RETURN_SOURCE, issue_fines
        from .personnel_models import SMSOutbox

        self.user.username = '+989121234572'
        self.user.save(update_fields=['username'])
        for day, start, end, returned, expected in [
            (18, 14, 16, (16, 1), 4600),
            (19, 14, 16, (16, 0), 0),
            (20, 15, 18, (18, 0), 0),
        ]:
            with self.subTest(day=day):
                at = lambda hour, minute=0: datetime(2026, 11, day, hour, minute, tzinfo=TZ)
                PersonnelRecord.objects.create(
                    user=self.user, kind='leave', status='approved', title='Leave',
                    occurred_at=at(start), ended_at=at(end), minutes=(end-start)*60,
                )
                scans = [ClockEvent.objects.create(
                    user=self.user, source='clock', serial_number='device', enrollid=1,
                    external_id=f'{day}:{step}', time=stamp, attendance_at=stamp, mode=8, inout=0, event=0,
                ) for step, stamp in enumerate([at(10), at(start), at(*returned)])]
                self.assertEqual(issue_fines(at(10).date(), scans[:2]), (0, 0))
                self.assertEqual(issue_fines(at(10).date(), scans), (int(bool(expected)), int(bool(expected))))
                self.assertEqual(issue_fines(at(10).date(), scans), (int(bool(expected)), 0))
        fine = PersonnelRecord.objects.get(source=RETURN_SOURCE)
        self.assertEqual((fine.minutes, fine.amount), (1, 4600))
        sms = SMSOutbox.objects.get(broadcast__audience__fine_id=str(fine.pk))
        self.assertEqual(sms.status, 'pending')
        self.assertIn('۱ دقیقه', sms.broadcast.body)
        self.assertIn('۴٬۶۰۰ تومان', sms.broadcast.body)
        self.assertIn('بازگشت از مرخصی', sms.broadcast.body)

    def test_leave_return_rate_is_independent_and_validated(self):
        from .attendance_penalties import issue_return_fines
        from .personnel_models import SMSOutbox
        self.client.force_authenticate(self.admin)
        url = '/api/admin/attendance/policy/'
        policy = AttendancePolicy.objects.create()
        for invalid in [-1, '1.5', 2147483648]:
            self.assertEqual(self.client.put(url, {'leave_return_penalty_tomans':invalid}, format='json').status_code, 400)
        response = self.client.put(url, {'leave_return_penalty_tomans':7200}, format='json')
        self.assertEqual(response.status_code, 200)
        policy.refresh_from_db()
        self.assertEqual(policy.leave_return_penalty_tomans, 7200)
        self.assertEqual(policy.extra_penalty_tomans, 4600)
        self.client.put(url, {'base_penalty_tomans':55000}, format='json')
        policy.refresh_from_db()
        self.assertEqual(policy.leave_return_penalty_tomans, 7200)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.put(url, {'leave_return_penalty_tomans':1}, format='json').status_code, 403)
        day = datetime(2026,11,18,10,tzinfo=TZ)
        PersonnelRecord.objects.create(user=self.user, kind='leave', title='Leave', status='approved',
            occurred_at=day.replace(hour=14), ended_at=day.replace(hour=16), minutes=120)
        scans = [ClockEvent.objects.create(user=self.user,source='clock',serial_number='d',enrollid=1,
            external_id=f'rate-{i}',time=stamp,attendance_at=stamp,mode=8,inout=0,event=0)
            for i,stamp in enumerate([day,day.replace(hour=14),day.replace(hour=16,minute=1)])]
        from .attendance_penalties import day_events
        events=list(day_events(day.date()))
        ids={event.pk for event in events}
        self.assertEqual(issue_return_fines(day.date(),self.user,events,ids,policy,apply=True),(1,1))
        fine=PersonnelRecord.objects.get(source='attendance_leave_return')
        self.assertEqual(fine.amount,7200)
        policy.leave_return_penalty_tomans=0
        self.assertEqual(issue_return_fines(day.date(),self.user,events,ids,policy,apply=True),(0,0))

    def test_early_return_refunds_minutes_and_solar_month_resets(self):
        from .leave_requests import allowance, month_bounds
        from .iranian_dates import parse_jalali
        start=parse_jalali('1405/8/30').replace(hour=14,minute=0)
        row=PersonnelRecord.objects.create(user=self.user,kind='leave',status='approved',title='Hourly',
            occurred_at=start,ended_at=start+timedelta(hours=2),minutes=120)
        for index,stamp in enumerate([start.replace(hour=10),start,start+timedelta(minutes=90)]):
            ClockEvent.objects.create(user=self.user,source='clock',serial_number='d',enrollid=1,
                external_id='refund-'+str(index),time=stamp,attendance_at=stamp,mode=8,inout=0,event=0)
        for _ in range(2):
            balance=allowance(self.user,start.date())
            self.assertEqual(balance['used_minutes'],90)
            self.assertEqual(balance['credited_minutes'],30)
            self.assertEqual(balance['remaining_minutes'],1110)
        row.refresh_from_db()
        self.assertEqual(row.minutes,120)
        next_month=month_bounds(start.date())[1]
        self.assertEqual(allowance(self.user,next_month.date())['remaining_minutes'],1200)
        year_end=parse_jalali('1405/12/29')
        self.assertEqual(month_bounds(year_end.date())[1],parse_jalali('1406/1/1').replace(hour=0))
