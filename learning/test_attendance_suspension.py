from datetime import datetime, timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from .attendance_penalties import TZ, day_events, issue_fines, tardiness
from .attendance_suspension import suspended_user_ids
from .models import AttendancePolicy, AttendanceSuspension, ClockEvent, ClockIdentity
from .personnel_models import AdminAccess, PersonnelRecord, SMSOutbox, Team, TeamMembership


class SuspensionTests(TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 19, 12, tzinfo=TZ)
        self.user = get_user_model().objects.create_user(username='+989121234511',date_joined=self.now-timedelta(days=30))
        self.admin = get_user_model().objects.create_superuser(username='suspension-admin', password='x')
        self.reader = get_user_model().objects.create_user(username='suspension-reader', is_staff=True)
        AdminAccess.objects.create(user=self.reader, grants={'attendance':'read'})
        self.policy = AttendancePolicy.objects.create(absence_effective_date=self.now.date())
        self.client = APIClient()
        self.client.force_authenticate(self.admin)
        self.url = '/api/admin/attendance/leave/suspensions/'

    def test_payroll_suspension_union_and_month_boundaries(self):
        from .attendance_suspension import suspension_days
        from datetime import date
        AttendanceSuspension.objects.create(user=self.user,start_date=date(2026,11,1),end_date=date(2026,11,5))
        AttendanceSuspension.objects.create(user=self.user,start_date=date(2026,11,4),end_date=date(2026,11,8))
        self.assertEqual(suspension_days(self.user,date(2026,11,3),date(2026,11,7)),4)
        self.assertEqual(suspension_days(self.user,date(2026,12,1),date(2027,1,1)),0)

    def suspend(self):
        with patch('learning.attendance_suspension.timezone.now', return_value=self.now):
            return self.client.post(self.url, {'user_id':self.user.pk,'note':'Unpaid leave'},format='json')

    def punch(self, user, stamp, key):
        return ClockEvent.objects.create(user=user,source='clock',serial_number='d',enrollid=user.pk,
            external_id=key,time=stamp,attendance_at=stamp,mode=8,inout=0,event=0)

    def test_status_is_dated_idempotent_and_preserves_employment(self):
        team = Team.objects.create(name='Team')
        membership = TeamMembership.objects.create(team=team,user=self.user,started_at=self.now-timedelta(days=1))
        self.assertEqual(self.suspend().status_code,201)
        self.assertEqual(self.suspend().status_code,200)
        self.assertEqual(AttendanceSuspension.objects.count(),1)
        self.user.refresh_from_db()
        membership.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertIsNone(membership.ended_at)
        self.assertIn(self.user.pk,suspended_user_ids(self.now.date()))
        self.assertNotIn(self.user.pk,suspended_user_ids(self.now.date()-timedelta(days=1)))
        with patch('learning.attendance_suspension.timezone.now',return_value=self.now):
            self.assertEqual(self.client.delete(self.url,{'user_id':self.user.pk},format='json').status_code,204)
            self.assertEqual(self.client.delete(self.url,{'user_id':self.user.pk},format='json').status_code,204)
        self.assertIn(self.user.pk,suspended_user_ids(self.now.date()))
        self.assertNotIn(self.user.pk,suspended_user_ids(self.now.date()+timedelta(days=1)))
        self.assertEqual(self.client.get(self.url).data['results'],[])

    def test_all_attendance_fines_and_sms_are_suppressed(self):
        self.suspend()
        day=self.now.date()
        late=self.now.replace(hour=10,minute=30)
        scans=[self.punch(self.user,stamp,str(i)) for i,stamp in enumerate([
            late,self.now.replace(hour=14),self.now.replace(hour=16,minute=1)])]
        PersonnelRecord.objects.create(user=self.user,kind='leave',title='Leave',status='approved',
            occurred_at=self.now.replace(hour=14),ended_at=self.now.replace(hour=16),minutes=120)
        self.assertEqual(issue_fines(day,list(day_events(day))),(0,0))
        self.assertEqual(tardiness(late,self.policy,user_id=self.user.pk)[1],0)
        self.assertFalse(PersonnelRecord.objects.filter(kind='penalty').exists())
        self.assertFalse(SMSOutbox.objects.exists())
        with patch('learning.attendance_suspension.timezone.now',return_value=self.now):
            self.client.delete(self.url,{'user_id':self.user.pk},format='json')
        tomorrow=late+timedelta(days=2)  # Saturday is the next working day after Thursday.
        event=self.punch(self.user,tomorrow,'tomorrow')
        self.assertEqual(issue_fines(tomorrow.date(),list(day_events(tomorrow.date()))),(1,1))

    def test_absence_and_roster_use_historical_suspension(self):
        self.suspend()
        ClockIdentity.objects.create(user=self.user,source='clock',serial_number='d',enrollid=self.user.pk)
        self.punch(self.admin,self.now,'present-admin')
        with patch('learning.management.commands.process_absence_penalties.timezone.now',return_value=self.now.replace(hour=19)):
            call_command('process_absence_penalties')
        self.assertFalse(PersonnelRecord.objects.filter(user=self.user,source='attendance_absence').exists())
        with patch('learning.attendance_roster.timezone.now',return_value=self.now):
            result=self.client.get('/api/admin/attendance/roster/',{'day':self.now.date(),'status':'suspended'})
        self.assertEqual(result.status_code,200)
        row=next(row for row in result.data['results'] if row['id']==self.user.pk)
        self.assertEqual(row['status'],'suspended')
        self.assertEqual(row['penalty_state'],'exempt')
        self.assertEqual(result.data['totals']['absent'],0)

    def test_permissions_and_invalid_users(self):
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.get(self.url).status_code,200)
        self.assertEqual(self.suspend().status_code,403)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get(self.url).status_code,403)
        self.client.force_authenticate(self.admin)
        self.user.is_active=False
        self.user.save()
        self.assertEqual(self.suspend().status_code,400)
        self.assertEqual(self.client.post(self.url,{'user_id':999999},format='json').status_code,404)

    def test_exempt_absentees_are_classified_separately(self):
        other=get_user_model().objects.create_user(username='absence-exempt',date_joined=self.now-timedelta(days=30))
        for user in [self.user,other]:
            ClockIdentity.objects.create(user=user,source='clock',serial_number='d',enrollid=user.pk)
        self.policy.tardiness_exempt_users.add(self.user)
        self.policy.absence_exempt_users.add(other)
        query={'day':self.now.date(),'status':'absent'}
        with patch('learning.attendance_roster.timezone.now',return_value=self.now):
            response=self.client.get('/api/admin/attendance/roster/',query)
            self.assertEqual(response.data['count'],0)
            self.assertEqual(response.data['totals']['absent'],0)
            self.assertEqual(response.data['totals']['exempt'],2)
            response=self.client.get('/api/admin/attendance/roster/',{**query,'status':'exempt','penalty':'exempt'})
            self.assertEqual({row['id'] for row in response.data['results']},{self.user.pk,other.pk})
            self.policy.tardiness_exempt_users.remove(self.user)
            response=self.client.get('/api/admin/attendance/roster/',query)
            self.assertEqual(response.data['results'][0]['id'],self.user.pk)
