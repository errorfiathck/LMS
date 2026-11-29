import io
from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase,override_settings
from django.db import transaction
from django.utils import timezone
from django.core.cache import cache
from rest_framework.test import APIClient
from .models import Notification,Script,ScriptAssignment,ScriptResource,ScriptPenalty
from .personnel_models import PersonnelRecord,PersonnelBroadcast,SMSOutbox
from .fine_notifications import sms_text
from .profile_models import UserProfile
from .profile_data import issue_due_penalty

class FineNotificationTests(TestCase):
 def setUp(self):
  cache.clear();self.addCleanup(cache.clear)
  U=get_user_model();self.user=U.objects.create_user(username='+989120001111');self.other=U.objects.create_user(username='+989120002222')
  self.admin=U.objects.create_superuser(username='fine-admin',password=None)
 def fine(self,**extra):
  values={'user':self.user,'kind':'penalty','title':'تأخیر در حضور','details':'بیست دقیقه تأخیر در جلسه','occurred_at':timezone.now(),'amount':250000,'created_by':self.admin};values.update(extra);return PersonnelRecord.objects.create(**values)
 def test_payroll_manual_is_panel_only_even_after_updates(self):
  row=self.fine(source='payroll_manual')
  self.assertTrue(PersonnelRecord.objects.filter(pk=row.pk).exists())
  self.assertEqual(Notification.objects.filter(user=self.user,kind='fine_recorded').count(),0)
  self.assertFalse(SMSOutbox.objects.exists())
  row.details='Updated reason';row.save()
  self.assertFalse(Notification.objects.filter(user=self.user).exists())
  self.assertFalse(SMSOutbox.objects.exists())
  self.fine(source='member_bulk_penalty')
  self.assertEqual(SMSOutbox.objects.count(),1)

 def test_manual_fine_one_notification_and_exact_sms_with_amount_and_link(self):
  row=self.fine();self.assertEqual(Notification.objects.filter(user=self.user,kind='fine_recorded').count(),1)
  notice=Notification.objects.get();self.assertIn('بیست دقیقه',notice.body);self.assertIn('۲۵۰٬۰۰۰',notice.body);self.assertIn(str(row.pk),notice.body)
  message=SMSOutbox.objects.get();self.assertEqual(message.phone,self.user.username);self.assertEqual(message.broadcast.body,'جریمه‌ای به مبلغ ۲۵۰٬۰۰۰ تومان برای حساب کاربری شما ثبت شده است. جهت مشاهده جزئیات و بررسی موضوع، از طریق لینک زیر وارد بخش «اعلان‌ها» شوید.\nhttps://l.mrmahmudi.ir/#notifications');self.assertIn('https://l.mrmahmudi.ir/#notifications',message.broadcast.body)
  self.assertNotIn('%Price%',message.broadcast.body);self.assertEqual(message.broadcast.audience['purpose'],'fine_recorded')
 def test_worker_sends_plain_template_once_and_does_not_blindly_retry(self):
  row=self.fine()
  with override_settings(PERSONNEL_SMS_SENDER='learning.ippanel.send_personnel_message'),patch('learning.ippanel.send_personnel_message') as send:
   call_command('process_personnel_sms',stdout=io.StringIO());call_command('process_personnel_sms',stdout=io.StringIO());send.assert_called_once_with(self.user.username,sms_text(row.amount))
  self.fine(user=self.other)
  with override_settings(PERSONNEL_SMS_SENDER='learning.ippanel.send_personnel_message'),patch('learning.ippanel.send_personnel_message',side_effect=TimeoutError) as send:
   call_command('process_personnel_sms',stdout=io.StringIO());call_command('process_personnel_sms',stdout=io.StringIO());self.assertEqual(send.call_count,1)
  self.assertEqual(SMSOutbox.objects.get(user=self.other).status,'uncertain')
 def test_edit_updates_pending_sms_and_details_without_duplicate(self):
  row=self.fine();n=Notification.objects.get();n.read_at=timezone.now();n.save()
  row.amount=150000;row.details='اصلاح علت جریمه';row.save()
  self.assertEqual(Notification.objects.count(),1);n.refresh_from_db();self.assertIsNone(n.read_at);self.assertIn('اصلاح علت',n.body)
  self.assertEqual(SMSOutbox.objects.count(),1);self.assertEqual(SMSOutbox.objects.get().broadcast.body,sms_text(row.amount))
 def test_edit_sent_fine_never_resends_or_rewrites_sms_history(self):
  row=self.fine();out=SMSOutbox.objects.get();original=out.broadcast.body;out.status='sent';out.attempts=1;out.save()
  row.amount=100000;row.save();self.assertEqual(SMSOutbox.objects.count(),1);self.assertEqual(PersonnelBroadcast.objects.get().body,original);self.assertIn('۱۰۰٬۰۰۰',Notification.objects.get().body)
 def test_cancel_suppresses_pending_sms_and_clearly_updates_notification(self):
  row=self.fine();row.archived_at=timezone.now();row.save()
  self.assertEqual(SMSOutbox.objects.get().status,'cancelled');self.assertIn('لغو',Notification.objects.get().body)
  with override_settings(PERSONNEL_SMS_SENDER='learning.ippanel.send_personnel_message'),patch('learning.ippanel.send_personnel_message') as send:call_command('process_personnel_sms',stdout=io.StringIO());send.assert_not_called()
 def test_pending_and_zero_fines_only_alert_when_issued(self):
  row=self.fine(status='pending');zero=self.fine(amount=0);self.assertFalse(Notification.objects.exists());self.assertFalse(SMSOutbox.objects.exists())
  row.status='approved';row.save();zero.amount=500;zero.save();self.assertEqual(SMSOutbox.objects.count(),2)
  row.save();self.assertEqual(SMSOutbox.objects.count(),2)
 def test_transaction_rollback_removes_fine_notification_and_outbox(self):
  try:
   with transaction.atomic():self.fine();raise RuntimeError('rollback')
  except RuntimeError:pass
  self.assertFalse(PersonnelRecord.objects.exists());self.assertFalse(Notification.objects.exists());self.assertFalse(SMSOutbox.objects.exists());self.assertFalse(PersonnelBroadcast.objects.exists())
 def test_legacy_edit_does_not_send_historical_sms(self):
  row=PersonnelRecord(user=self.user,kind='penalty',title='Historical fine',occurred_at=timezone.now(),amount=500)
  PersonnelRecord.objects.bulk_create([row]);row.details='Correction to an old fine';row.save();self.assertFalse(SMSOutbox.objects.exists());self.assertFalse(Notification.objects.exists())
 def test_profile_completion_fine_uses_same_path_and_is_deduplicated(self):
  p=UserProfile.objects.create(user=self.user,completion_due_at=timezone.now()-timedelta(hours=1))
  self.assertTrue(issue_due_penalty(self.user,p));self.assertFalse(issue_due_penalty(self.user,p));self.assertEqual(SMSOutbox.objects.count(),1);self.assertIn('۲۴ ساعت',Notification.objects.get().body)
 def test_quiz_fine_ledger_uses_same_path(self):
  s=Script.objects.create(title='آموزش');r=ScriptResource.objects.create(script=s,title='آزمون',kind='test');a=ScriptAssignment.objects.create(script=s,user=self.user)
  penalty=ScriptPenalty.objects.create(assignment=a,resource=r,amount_tomans=500000)
  self.assertEqual(SMSOutbox.objects.count(),1);self.assertEqual(PersonnelRecord.objects.get().external_id,str(penalty.pk));self.assertIn('آزمون',Notification.objects.get().title+Notification.objects.get().body)
 def test_invalid_phone_keeps_in_app_details_without_blocking_fine(self):
  self.user.username='no-phone';self.user.save();self.fine();self.assertEqual(Notification.objects.count(),1);self.assertEqual(SMSOutbox.objects.get().status,'failed')
 def test_notification_details_are_private_and_read_state_works(self):
  self.fine();n=Notification.objects.get();c=APIClient();c.force_authenticate(self.user)
  response=c.get('/api/notifications/');self.assertEqual(response.status_code,200);rows=response.data.get('results',[]) if isinstance(response.data,dict) else response.data;self.assertEqual(len(rows),1);self.assertIn('بیست دقیقه',rows[0]['body'])
  self.assertEqual(c.post(f'/api/notifications/{n.pk}/read/').status_code,200)
  c.force_authenticate(self.other);self.assertEqual(c.post(f'/api/notifications/{n.pk}/read/').status_code,404)

 def test_fine_edit_does_not_reset_an_inflight_delivery(self):
  row=self.fine();out=SMSOutbox.objects.get();original=out.broadcast.body;out.status='sending';out.attempts=1;out.save()
  row.amount=10000;row.details='اصلاح در حین ارسال';row.save();out.refresh_from_db()
  self.assertEqual(out.status,'sending');self.assertEqual(out.attempts,1);self.assertEqual(out.broadcast.body,original);self.assertEqual(SMSOutbox.objects.count(),1)
