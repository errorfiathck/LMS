import hashlib
from datetime import timedelta
from unittest.mock import patch
from django.test import TestCase,override_settings
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Script,ScriptResource,ScriptAssignment,ScriptResourceProgress,TelegramIdentity,TelegramStepCheck
from .telegram_steps import TelegramInput,require_verified,fingerprint
from rest_framework.exceptions import ValidationError

@override_settings(TELEGRAM_VERIFICATION_READY=True,TELEGRAM_BOT_TOKEN='test-only',TELEGRAM_BOT_USERNAME='TrainingVerifierBot',TELEGRAM_WEBHOOK_SECRET='test-secret')
class TelegramTests(TestCase):
 def setUp(self):
  self.user=get_user_model().objects.create_user(username='telegram-student')
  self.script=Script.objects.create(title='Telegram',is_published=True)
  self.config={'enabled':True,'allow_unverified':False,'targets':[{'title':'Learning','kind':'chat','url':'https://t.me/learning','chat_id':'@learning'}]}
  self.resource=ScriptResource.objects.create(script=self.script,title='Read',kind='text',text_content='Lesson',telegram_config=self.config)
  self.assignment=ScriptAssignment.objects.create(user=self.user,script=self.script,acknowledged_at=timezone.now())
  self.progress=ScriptResourceProgress.objects.create(assignment=self.assignment,resource=self.resource,state='available')
  self.client=APIClient();self.client.force_authenticate(self.user)
  self.url=f'/api/scripts/{self.assignment.pk}/resources/{self.resource.pk}/telegram/'
  self.activity=f'/api/scripts/{self.assignment.pk}/resources/{self.resource.pk}/activity/'
 def linked(self):return TelegramIdentity.objects.create(user=self.user,telegram_id=123456789,verified_at=timezone.now())
 def webhook(self,nonce,uid=123456789,secret='test-secret'):
  return APIClient().post('/api/telegram/webhook/',{'message':{'text':'/start '+nonce,'chat':{'id':uid,'type':'private'},'from':{'id':uid}}},format='json',HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=secret)
 def test_identity_proof_and_unique_ownership(self):
  r=self.client.post(self.url,{'action':'link','telegram_id':'123456789'},format='json');self.assertEqual(r.status_code,200,r.data)
  nonce=r.data['url'].split('=')[1]
  self.assertEqual(self.webhook(nonce,secret='wrong').status_code,403)
  self.webhook(nonce,uid=22222222)
  identity=TelegramIdentity.objects.get(user=self.user);self.assertIsNone(identity.telegram_id)
  self.webhook(nonce);identity.refresh_from_db();self.assertEqual(identity.telegram_id,123456789);self.assertEqual(identity.nonce_hash,'')
  self.webhook(nonce,uid=22222222);identity.refresh_from_db();self.assertEqual(identity.telegram_id,123456789)
  other=get_user_model().objects.create_user(username='other')
  TelegramIdentity.objects.create(user=other,requested_id=123456789,nonce_hash=hashlib.sha256(b'another').hexdigest(),nonce_expires_at=timezone.now()+timedelta(minutes=1))
  self.webhook('another');self.assertIsNone(TelegramIdentity.objects.get(user=other).telegram_id)
 def test_membership_fail_closed_statuses_and_server_skip_guard(self):
  self.assertEqual(self.client.post(self.activity,{'action':'skip','confirmed':True},format='json').status_code,400)
  self.linked()
  for status,extra,expected in [('left',{},False),('restricted',{'is_member':False},False),('restricted',{'is_member':True},True),('member',{},True),('administrator',{},True)]:
   TelegramStepCheck.objects.all().delete()
   with patch('learning.telegram_steps.bot_call',return_value={'status':status,**extra}):r=self.client.post(self.url,{'action':'check'},format='json')
   self.assertEqual(r.status_code,200,r.data);self.assertEqual(r.data['passed'],expected)
  require_verified(self.user,self.resource)
  self.resource.telegram_config={**self.config,'targets':[self.config['targets'][0]|{'chat_id':'@changed'}]};self.resource.save()
  with self.assertRaises(ValidationError):require_verified(self.user,self.resource)
  self.resource.telegram_config=self.config;self.resource.save()
  TelegramStepCheck.objects.update(expires_at=timezone.now()-timedelta(seconds=1))
  with self.assertRaises(ValidationError):require_verified(self.user,self.resource)
  TelegramStepCheck.objects.all().delete()
  with patch('learning.telegram_steps.bot_call',side_effect=TimeoutError):r=self.client.post(self.url,{'action':'check'},format='json')
  self.assertFalse(r.data['passed']);self.assertEqual(r.data['results'][0]['status'],'unknown')
  with self.assertRaises(ValidationError):require_verified(self.user,self.resource)
 def test_success_allows_completion_optional_and_parent_gate(self):
  self.linked()
  with patch('learning.telegram_steps.bot_call',return_value={'status':'member'}):self.client.post(self.url,{'action':'check'},format='json')
  self.assertEqual(self.client.post(self.activity,{'action':'skip','confirmed':True},format='json').status_code,200)
  self.resource.telegram_config={**self.config,'allow_unverified':True};self.resource.save();TelegramStepCheck.objects.all().delete()
  require_verified(self.user,self.resource)
  self.assignment.ended_at=None;self.assignment.outcome='active';self.assignment.result_snapshot={};self.assignment.save()
  self.progress.state='available';self.progress.save()
  self.resource.kind='collection';self.resource.telegram_config=self.config;self.resource.save()
  child=ScriptResource.objects.create(script=self.script,parent=self.resource,title='Child',kind='text')
  ScriptResourceProgress.objects.create(assignment=self.assignment,resource=child,state='available')
  r=self.client.post(f'/api/scripts/{self.assignment.pk}/resources/{child.pk}/activity/',{'action':'skip','confirmed':True},format='json')
  self.assertEqual(r.status_code,400)
 def test_permissions_validation_and_multipart_settings(self):
  other=get_user_model().objects.create_user(username='unauthorized');self.client.force_authenticate(other)
  self.assertEqual(self.client.get(self.url).status_code,404)
  for config in [self.config|{'targets':[]},self.config|{'targets':[self.config['targets'][0]|{'url':'https://evil.test/'}]},self.config|{'targets':[self.config['targets'][0]|{'kind':'bot','url':'https://t.me/AnotherBot'}]},self.config|{'targets':[self.config['targets'][0]|{'kind':'link'}]}]:
   form=TelegramInput(data=config);self.assertFalse(form.is_valid())
  from .script_management import ResourceInput
  import json
  from django.http import QueryDict
  data=QueryDict('',mutable=True);data['title']='Updated';data['telegram_config']=json.dumps(self.config)
  form=ResourceInput(self.resource,data=data,partial=True);self.assertTrue(form.is_valid(),form.errors)
  form.save_resource(self.script);self.resource.refresh_from_db();self.assertEqual(self.resource.telegram_config,self.config)
 def test_expired_link_and_private_only(self):
  TelegramIdentity.objects.create(user=self.user,requested_id=123456789,nonce_hash=hashlib.sha256(b'expired').hexdigest(),nonce_expires_at=timezone.now()-timedelta(seconds=1))
  self.webhook('expired');self.assertIsNone(TelegramIdentity.objects.get(user=self.user).telegram_id)
  self.assertFalse(TelegramStepCheck.objects.exists())

 def test_unconfigured_cannot_enable_and_admin_config_contains_no_secret(self):
  with override_settings(TELEGRAM_VERIFICATION_READY=False):
   form=TelegramInput(data=self.config);self.assertFalse(form.is_valid())
  self.client.force_authenticate(get_user_model().objects.create_superuser(username='tg-admin',password='test'))
  r=self.client.get('/api/admin/telegram/configuration/');self.assertEqual(r.status_code,200)
  self.assertEqual(set(r.data),{'username','configured'});self.assertTrue(r.data['configured'])
