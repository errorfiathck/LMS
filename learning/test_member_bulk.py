import uuid
from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core import signing
from django.test import TestCase
from django.utils import timezone
from . import test_dashboard as base
from .models import MemberBulkAction,Notification,ScriptAssignment
from .personnel_models import PersonnelRecord,SMSOutbox,AdminAccess

ROOT='/api/admin/personnel/member-bulk/'
class MemberBulkTests(TestCase):
 setUp=base.OverviewTests.setUp
 def test_tags_and_specific_people_preserve_title_and_idempotency(self):
  response=self.client.post('/api/admin/personnel/penalty-tags/',{'name':'تأخیر'},format='json')
  self.assertEqual(response.status_code,201,response.data)
  tag=response.data['id']
  self.assertEqual(self.client.post('/api/admin/personnel/penalty-tags/',{'name':'تأخیر'},format='json').status_code,400)
  p=self.preview('penalty',filters={},tag_id=tag,user_ids=[self.member.pk])
  self.assertEqual(p.status_code,200,p.data);self.assertEqual(p.data['count'],1)
  self.assertEqual(self.commit(p).status_code,201)
  record=PersonnelRecord.objects.get(kind='penalty');self.assertEqual(record.title,'تأخیر');self.assertEqual(record.user_id,self.member.pk)
  self.assertEqual(self.commit(p).status_code,200);self.assertEqual(PersonnelRecord.objects.filter(kind='penalty').count(),1)
  self.assertEqual(self.preview('penalty',tag_id=999999).status_code,400)

 def preview(self,kind='sms',**extra):
  data={'kind':kind,'scope':'all','filters':{'script_status':'assigned'},'request_key':str(uuid.uuid4()),**({'body':'متن دلخواه بدون عنوان'} if kind=='sms' else {'amount':'250000','date_jalali':'1405/08/19','description':'علت آزمایشی'}),**extra}
  return self.client.post(ROOT+'preview/',data,format='json')
 def commit(self,p):return self.client.post(ROOT+'commit/',{'token':p.data['token']},format='json')
 def test_preview_is_read_only_and_filters_targets(self):
  p=self.preview();self.assertEqual(p.status_code,200,p.data);self.assertEqual(p.data['count'],1);self.assertEqual(p.data['recipients'][0]['id'],self.member.pk)
  self.assertFalse(MemberBulkAction.objects.exists());self.assertFalse(SMSOutbox.objects.exists());self.assertFalse(PersonnelRecord.objects.exists())
 def test_sms_queue_exact_body_and_retries_do_not_duplicate(self):
  p=self.preview();r=self.commit(p);self.assertEqual(r.status_code,201,r.data);self.assertEqual(r.data['count'],1)
  row=SMSOutbox.objects.get();self.assertEqual(row.broadcast.body,'متن دلخواه بدون عنوان');self.assertEqual(row.broadcast.audience['purpose'],'member_bulk_sms');self.assertEqual(row.user_id,self.member.pk)
  r=self.commit(p);self.assertEqual(r.status_code,200);self.assertTrue(r.data['duplicate']);self.assertEqual(SMSOutbox.objects.count(),1);self.assertEqual(MemberBulkAction.objects.count(),1)
 def test_penalties_are_dated_exact_and_alerted_once(self):
  p=self.preview('penalty');self.assertEqual(p.data['total_amount'],'250000.00');r=self.commit(p);self.assertEqual(r.status_code,201,r.data)
  fine=PersonnelRecord.objects.get(kind='penalty');self.assertEqual(fine.user,self.member);self.assertEqual(fine.amount,Decimal('250000'));self.assertEqual(fine.details,'علت آزمایشی')
  from .iranian_dates import jalali_string
  self.assertEqual(jalali_string(fine.occurred_at),'1405/08/19');self.assertEqual(Notification.objects.filter(kind='fine_recorded').count(),1);self.assertEqual(SMSOutbox.objects.count(),1)
  self.commit(p);self.assertEqual(PersonnelRecord.objects.filter(kind='penalty').count(),1);self.assertEqual(SMSOutbox.objects.count(),1)
 def test_page_scope_and_all_scope(self):
  U=get_user_model()
  for i in range(14):ScriptAssignment.objects.create(script=self.script,user=U.objects.create_user(username=f'+98912003{1000+i}',first_name='عضو'))
  p=self.preview(scope='page',page=2);self.assertEqual(p.status_code,200);self.assertEqual(p.data['count'],3)
  self.assertEqual(self.preview().data['count'],15)
 def test_sms_skips_inactive_invalid_and_duplicate_phones(self):
  U=get_user_model()
  for phone,active in [('09121234567',True),('invalid',True),('+989120004444',False)]:ScriptAssignment.objects.create(script=self.script,user=U.objects.create_user(username=phone,is_active=active))
  p=self.preview(filters={'script_status':'assigned','active':''});self.assertEqual(p.status_code,200,p.data);self.assertEqual(p.data['count'],4);self.assertEqual(p.data['eligible'],1);self.assertEqual(p.data['skipped'],3)
  r=self.commit(p);self.assertEqual(r.status_code,201);self.assertEqual(SMSOutbox.objects.count(),1)
 def test_permissions_actor_binding_and_revocation(self):
  p=self.preview();u=get_user_model().objects.create_user(username='limited-bulk',is_staff=True);policy=AdminAccess.objects.create(user=u,grants={'accounts':'read'})
  self.client.force_authenticate(u);self.assertEqual(self.preview().status_code,403);self.assertEqual(self.commit(p).status_code,403)
  policy.grants={'accounts':'read','broadcasts':'write'};policy.save();own=self.preview();self.assertEqual(own.status_code,200)
  self.assertEqual(self.preview('penalty').status_code,403);policy.grants={'accounts':'read'};policy.save();self.assertEqual(self.commit(own).status_code,403)
 def test_tampered_expired_or_changed_contact_rejected(self):
  p=self.preview();self.assertEqual(self.client.post(ROOT+'commit/',{'token':p.data['token']+'tamper'},format='json').status_code,400)
  with patch('django.core.signing.time.time',return_value=timezone.now().timestamp()+700):self.assertEqual(self.commit(p).status_code,409)
  self.member.username='+989120009999';self.member.save();self.assertEqual(self.commit(p).status_code,409);self.assertFalse(MemberBulkAction.objects.exists())
 def test_existing_receipt_can_be_replayed_after_expiry(self):
  p=self.preview();self.commit(p)
  with patch('django.core.signing.time.time',return_value=timezone.now().timestamp()+700):r=self.commit(p)
  self.assertEqual(r.status_code,200);self.assertTrue(r.data['duplicate']);self.assertEqual(SMSOutbox.objects.count(),1)
 def test_financial_failure_rolls_back_whole_batch_and_alerts(self):
  u=get_user_model().objects.create_user(username='+989120006666');ScriptAssignment.objects.create(script=self.script,user=u)
  p=self.preview('penalty');original=PersonnelRecord.save;calls=[]
  def fail(record,*args,**kwargs):
   calls.append(record)
   if len(calls)==2:raise RuntimeError('synthetic storage failure')
   return original(record,*args,**kwargs)
  with patch.object(PersonnelRecord,'save',fail):
   with self.assertRaises(RuntimeError):self.commit(p)
  self.assertFalse(MemberBulkAction.objects.exists());self.assertFalse(PersonnelRecord.objects.exists());self.assertFalse(Notification.objects.filter(kind='fine_recorded').exists());self.assertFalse(SMSOutbox.objects.exists())
 def test_validation_and_same_key_changed_payload(self):
  for extra in [{'amount':'0'},{'amount':'-1'},{'date_jalali':'1405/13/99'},{'description':' '}]:self.assertEqual(self.preview('penalty',**extra).status_code,400)
  self.assertEqual(self.preview(filters={'unknown':'1'}).status_code,400)
  p=self.preview();self.commit(p);ticket=signing.loads(p.data['token'],salt='learning.member-bulk.v1');ticket['payload']['body']='different';token=signing.dumps(ticket,salt='learning.member-bulk.v1')
  self.assertEqual(self.client.post(ROOT+'commit/',{'token':token},format='json').status_code,400);self.assertEqual(SMSOutbox.objects.count(),1)
 def test_delivery_worker_sends_exact_custom_body_once(self):
  from django.core.management import call_command
  from unittest.mock import Mock
  import io
  p=self.preview();self.commit(p);sender=Mock()
  with patch('learning.management.commands.process_personnel_sms.import_string',return_value=sender):
   call_command('process_personnel_sms',stdout=io.StringIO());call_command('process_personnel_sms',stdout=io.StringIO())
  sender.assert_called_once_with(self.member.username,'متن دلخواه بدون عنوان');self.assertEqual(SMSOutbox.objects.get().status,'sent')
 def test_oversized_scope_is_rejected_without_truncation(self):
  u=get_user_model().objects.create_user(username='+989120007777');ScriptAssignment.objects.create(script=self.script,user=u)
  with patch('learning.member_bulk.LIMIT',1):p=self.preview()
  self.assertEqual(p.status_code,400);self.assertFalse(MemberBulkAction.objects.exists());self.assertFalse(SMSOutbox.objects.exists())

 def test_changed_filter_membership_never_silently_changes_confirmed_recipients(self):
  p=self.preview();ScriptAssignment.objects.filter(user=self.member).delete()
  self.assertEqual(self.commit(p).status_code,409);self.assertFalse(MemberBulkAction.objects.exists())
  ScriptAssignment.objects.create(user=self.member,script=self.script);p=self.preview()
  u=get_user_model().objects.create_user(username='+989120008888');ScriptAssignment.objects.create(user=u,script=self.script)
  self.assertEqual(self.commit(p).status_code,409);self.assertFalse(MemberBulkAction.objects.exists());self.assertFalse(SMSOutbox.objects.exists())

 def test_deactivated_actor_cannot_commit_with_stale_authentication_object(self):
  p=self.preview();get_user_model().objects.filter(pk=self.admin.pk).update(is_active=False)
  self.assertEqual(self.commit(p).status_code,403);self.assertFalse(MemberBulkAction.objects.exists());self.assertFalse(SMSOutbox.objects.exists())
