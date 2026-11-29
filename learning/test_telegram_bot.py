import hashlib
from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase,override_settings
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Script,ScriptResource,ScriptAssignment,ScriptResourceProgress,TelegramIdentity,TelegramStepCheck,AuditLog
from .personnel_models import AdminAccess
from .telegram_bot import handle_update

@override_settings(TELEGRAM_VERIFICATION_READY=True,TELEGRAM_BOT_TOKEN='test-token',TELEGRAM_BOT_USERNAME='TestManagerBot',TELEGRAM_WEBHOOK_SECRET='test-secret')
class TelegramBotTests(TestCase):
    def setUp(self):
        cache.clear();self.addCleanup(cache.clear)
        User=get_user_model();self.admin=User.objects.create_superuser(username='tg-manager',password=None)
        self.user=User.objects.create_user(username='tg-user',first_name='عضو')
        self.uid=123456789;self.student=222222222
        TelegramIdentity.objects.create(user=self.admin,telegram_id=self.uid,verified_at=timezone.now())
        TelegramIdentity.objects.create(user=self.user,telegram_id=self.student,verified_at=timezone.now())
        self.script=Script.objects.create(title='Sales')
        self.resource=ScriptResource.objects.create(script=self.script,title='Join',kind='text',text_content='Read')
        self.a=ScriptAssignment.objects.create(user=self.user,script=self.script,acknowledged_at=timezone.now())
        self.p=ScriptResourceProgress.objects.create(assignment=self.a,resource=self.resource,state='available')
        self.counter=0
    def send(self,text='',data='',uid=None,update_id=None):
        uid=uid or self.uid;self.counter+=1
        message={'chat':{'id':uid,'type':'private'},'from':{'id':uid},'text':text}
        update={'update_id':update_id if update_id is not None else self.counter}
        if data:update['callback_query']={'id':'cb-'+str(self.counter),'from':{'id':uid},'message':message,'data':data}
        else:update['message']=message
        with patch('learning.telegram_bot.bot_call',side_effect=self.api):return handle_update(update)
    @staticmethod
    def api(method,body):
        if method=='getMe':return {'id':999}
        if method=='getChat':return {'id':-1001234567,'type':'channel'}
        if method=='getChatMember':return {'status':'administrator' if body['user_id']==999 else 'member'}
        return True
    def add_target(self):
        result=self.send(data='add:'+self.resource.pk.hex)
        self.assertIn('/target',result['text'])
        result=self.send('/target Training | @training | https://t.me/training')
        self.assertIn('بررسی تغییرات',result['text'])
        return result['reply_markup']['inline_keyboard'][0][0]['callback_data']
    def test_add_confirm_enable_and_idempotent_webhook(self):
        save=self.add_target();self.resource.refresh_from_db();self.assertEqual(self.resource.telegram_config,{})
        result=self.send(data=save,update_id=999)
        self.assertIn('تنظیمات ثبت شد',result['text'])
        self.assertEqual(self.send(data=save,update_id=999),result)
        self.assertEqual(AuditLog.objects.filter(action='telegram_step_configured').count(),1)
        result=self.send(data='toggle:'+self.resource.pk.hex)
        save=result['reply_markup']['inline_keyboard'][0][0]['callback_data'];self.send(data=save)
        self.resource.refresh_from_db();self.assertTrue(self.resource.telegram_config['enabled'])
        self.assertEqual(self.resource.telegram_config['targets'][0]['chat_id'],'@training')
        self.p.refresh_from_db();self.assertEqual(self.p.state,'available')
    def test_permission_and_confirmation_expiry_and_conflict(self):
        self.assertIn('دسترسی',self.send(data='scripts:0',uid=self.student)['text'])
        save=self.add_target()
        self.resource.telegram_config={'enabled':False};self.resource.save()
        result=self.send(data=save);self.assertIn('تغییر داده',result['text'])
        self.resource.refresh_from_db();self.assertEqual(self.resource.telegram_config,{'enabled':False})
        reader=get_user_model().objects.create_user(username='tg-reader',is_staff=True)
        TelegramIdentity.objects.create(user=reader,telegram_id=333333333,verified_at=timezone.now())
        policy=AdminAccess.objects.create(user=reader,grants={'training':'read'})
        self.assertIn('ویرایش',self.send(data='add:'+self.resource.pk.hex,uid=333333333)['text'])
        self.assertIn('Join',self.send(data='stage:'+self.resource.pk.hex,uid=333333333)['text'])
        policy.grants={};policy.save()
        self.assertIn('دسترسی',self.send(data='stage:'+self.resource.pk.hex,uid=333333333)['text'])
    def test_account_link_works_without_assigned_script_and_is_single_use(self):
        unlinked=get_user_model().objects.create_user(username='tg-unlinked',is_staff=True)
        client=APIClient();client.force_authenticate(unlinked)
        result=client.post('/api/profile/telegram/',{},format='json');self.assertEqual(result.status_code,200,result.data)
        nonce=result.data['url'].split('=')[1]
        self.assertIn('تأیید شد',self.send('/start '+nonce,uid=444444444)['text'])
        identity=TelegramIdentity.objects.get(user=unlinked);self.assertEqual(identity.telegram_id,444444444)
        self.assertIn('منقضی',self.send('/start '+nonce,uid=555555555)['text'])
        identity.refresh_from_db();self.assertEqual(identity.telegram_id,444444444)
    def test_student_and_manager_use_same_membership_results(self):
        self.resource.telegram_config={'enabled':True,'allow_unverified':False,'targets':[{'title':'Training','kind':'chat','chat_id':'@training','url':'https://t.me/training'}]};self.resource.save()
        with patch('learning.telegram_steps.bot_call',return_value={'status':'member'}):
            result=self.send(data=f'check:{self.p.pk}',uid=self.student)
        self.assertIn('همه عضویت',result['text']);self.assertTrue(TelegramStepCheck.objects.get().passed)
        self.assertIn('اسکریپت',self.send(data='mine:0',uid=self.student)['text'])
        TelegramStepCheck.objects.all().delete()
        with patch('learning.telegram_steps.bot_call',side_effect=TimeoutError):
            result=self.send(data=f'who:{self.p.pk}')
        self.assertIn('نامشخص',result['text']);self.assertFalse(TelegramStepCheck.objects.get().passed)
        self.p.state='locked';self.p.save()
        self.assertIn('دسترس',self.send(data=f'check:{self.p.pk}',uid=self.student)['text'])
    def test_bot_requires_admin_status_and_rejects_unauthenticated_webhooks(self):
        client=APIClient()
        result=client.post('/api/telegram/webhook/',{},format='json');self.assertEqual(result.status_code,403)
        self.send(data='add:'+self.resource.pk.hex)
        def api(method,body):
            if method=='getChatMember':return {'status':'member'}
            return self.api(method,body)
        with patch('learning.telegram_bot.bot_call',side_effect=api):
            result=handle_update({'message':{'chat':{'id':self.uid,'type':'private'},'from':{'id':self.uid},'text':'/target Training | @training | https://t.me/training'}})
        self.assertIn('مدیر کنید',result['text']);self.resource.refresh_from_db();self.assertEqual(self.resource.telegram_config,{})
    def test_callbacks_fit_telegram_limits(self):
        for data in ['scripts:0','steps:'+self.script.pk.hex+':0','stage:'+self.resource.pk.hex,'people:'+self.resource.pk.hex+':unknown:0']:
            result=self.send(data=data)
            for row in result.get('reply_markup',{}).get('inline_keyboard',[]):
                for item in row:
                    if 'callback_data' in item:self.assertLessEqual(len(item['callback_data'].encode()),64)
    def test_registry_discovers_groups_and_removes_unavailable_bot_chats(self):
        from .models import TelegramManagedChat
        for status,expected in [('administrator',True),('left',False)]:
            result=handle_update({'my_chat_member':{'chat':{'id':-1001234567,'type':'channel','title':'Training','username':'training'},'new_chat_member':{'status':status}}})
            self.assertEqual(result,{})
            self.assertEqual(TelegramManagedChat.objects.get().bot_admin,expected)
    def test_malformed_updates_are_ignored(self):
        for body in [None,[],{'message':[]},{'callback_query':'invalid'},{'my_chat_member':{'chat':[]}}]:
            self.assertEqual(handle_update(body),{})
    def test_stale_delete_cannot_remove_a_different_destination(self):
        self.send(data=self.add_target())
        menu=self.send(data='stage:'+self.resource.pk.hex)
        remove=next(item['callback_data'] for row in menu['reply_markup']['inline_keyboard'] for item in row if item['text']=='حذف')
        self.resource.refresh_from_db();self.resource.telegram_config['targets'][0]['title']='Changed';self.resource.save()
        result=self.send(data=remove)
        self.assertIn('تغییر کرده',result['text'])
        self.resource.refresh_from_db();self.assertEqual(self.resource.telegram_config['targets'][0]['title'],'Changed')
