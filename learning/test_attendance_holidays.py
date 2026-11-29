from datetime import datetime, timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import transaction
from django.test import TestCase
from rest_framework.test import APIClient

from .attendance_holidays import is_holiday, withdraw_holiday_fines
from .attendance_penalties import TZ, day_events, issue_fines, tardiness
from .models import AttendanceHoliday, AttendancePolicy, ClockEvent, ClockIdentity
from .personnel_models import AdminAccess, PersonnelRecord, SMSOutbox


class HolidayTests(TestCase):
    def setUp(self):
        self.friday=datetime(2026,11,20,19,tzinfo=TZ)
        self.admin=get_user_model().objects.create_superuser(username='holiday-admin',password='x',date_joined=self.friday-timedelta(days=30))
        self.user=get_user_model().objects.create_user(username='+989121234511',date_joined=self.friday-timedelta(days=30))
        self.reader=get_user_model().objects.create_user(username='holiday-reader',is_staff=True)
        AdminAccess.objects.create(user=self.reader,grants={'attendance':'read'})
        self.policy=AttendancePolicy.objects.create(absence_effective_date=self.friday.date())
        ClockIdentity.objects.create(user=self.user,source='clock',serial_number='d',enrollid=self.user.pk)
        self.client=APIClient()
        self.client.force_authenticate(self.admin)
        self.url='/api/admin/attendance/holidays/'

    def punch(self,user,stamp,key):
        return ClockEvent.objects.create(user=user,source='clock',serial_number='d',enrollid=user.pk,
            external_id=key,time=stamp,attendance_at=stamp,mode=8,inout=0,event=0)

    def test_friday_has_no_absence_or_fine_even_with_live_punches(self):
        self.assertTrue(is_holiday(self.friday.date()))
        ClockIdentity.objects.create(user=self.reader,source='clock',serial_number='d',enrollid=self.reader.pk)
        self.punch(self.admin,self.friday.replace(hour=10),'admin')
        self.punch(self.user,self.friday.replace(hour=12),'late')
        self.assertEqual(issue_fines(self.friday.date(),list(day_events(self.friday.date()))),(0,0))
        self.assertEqual(tardiness(self.friday.replace(hour=12),self.policy,user_id=self.user.pk)[1],0)
        with patch('learning.management.commands.process_absence_penalties.timezone.now',return_value=self.friday):
            call_command('process_absence_penalties')
        self.assertFalse(PersonnelRecord.objects.filter(kind='penalty').exists())
        with patch('learning.attendance_roster.timezone.now',return_value=self.friday):
            result=self.client.get('/api/admin/attendance/roster/',{'day':self.friday.date(),'status':'absent'})
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.data['count'],0)
        self.assertEqual(result.data['totals']['late'],0)
        self.assertIsNotNone(result.data['holiday_title'])
        self.assertFalse(SMSOutbox.objects.exists())

    def test_special_holiday_preserves_normal_workdays_and_validates_access(self):
        saturday=self.friday+timedelta(days=1)
        self.punch(self.admin,saturday.replace(hour=10),'admin-saturday')
        result=self.client.post(self.url,{'day':saturday.date(),'title':'Organization holiday'},format='json')
        self.assertEqual(result.status_code,201)
        self.assertEqual(self.client.post(self.url,{'day':saturday.date()},format='json').status_code,200)
        self.assertEqual(AttendanceHoliday.objects.count(),1)
        with patch('learning.management.commands.process_absence_penalties.timezone.now',return_value=saturday):
            call_command('process_absence_penalties')
        self.assertFalse(PersonnelRecord.objects.filter(user=self.user,kind='penalty').exists())
        with patch('learning.attendance_roster.timezone.now',return_value=saturday):
            result=self.client.get('/api/admin/attendance/roster/',{'day':saturday.date(),'status':'holiday'})
        self.assertIn(self.user.pk,[row['id'] for row in result.data['results']])
        self.assertEqual(result.data['totals']['absent'],0)
        self.assertEqual(self.client.delete(self.url,{'day':saturday.date()},format='json').status_code,204)
        self.assertFalse(is_holiday(saturday.date()))
        with patch('learning.management.commands.process_absence_penalties.timezone.now',return_value=saturday):
            call_command('process_absence_penalties')
        self.assertTrue(PersonnelRecord.objects.filter(user=self.user,source='attendance_absence').exists())
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.get(self.url).status_code,200)
        self.assertEqual(self.client.post(self.url,{'day':saturday.date()},format='json').status_code,403)
        self.assertEqual(self.client.delete(self.url,{'day':saturday.date()},format='json').status_code,403)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get(self.url).status_code,403)

    def test_declaring_holiday_withdraws_existing_automatic_fines_once(self):
        from .fine_notifications import sync_fine_alert
        saturday=self.friday+timedelta(days=1)
        fine=PersonnelRecord.objects.create(user=self.user,source='attendance_absence',
            external_id='holiday-old-fine',kind='penalty',status='active',title='Absence',
            occurred_at=saturday.replace(hour=18),amount_minor=220800000)
        sync_fine_alert(fine,allow_issue=True)
        self.assertTrue(SMSOutbox.objects.filter(status='pending').exists())
        response=self.client.post(self.url,{'day':saturday.date()},format='json')
        self.assertEqual(response.status_code,201)
        self.assertEqual(response.data['corrected_fines'],1)
        fine.refresh_from_db()
        self.assertEqual(fine.status,'rejected')
        self.assertFalse(SMSOutbox.objects.filter(status='pending').exists())
        self.assertEqual(self.client.post(self.url,{'day':saturday.date()},format='json').data['corrected_fines'],0)
        self.assertEqual(self.client.post(self.url,{'day':self.friday.date()},format='json').status_code,400)
        self.assertEqual(self.client.post(self.url,{'day':'invalid'},format='json').status_code,400)
