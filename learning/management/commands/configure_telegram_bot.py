"""Verify credentials and register this LMS webhook; never prints tokens."""
from django.conf import settings
from django.core.management.base import BaseCommand,CommandError
from learning.telegram_steps import bot_call

class Command(BaseCommand):
    help='Check Telegram connectivity; use --activate to register LMS webhook and commands.'
    def add_arguments(self,parser):parser.add_argument('--activate',action='store_true')
    def handle(self,*args,**options):
        if not settings.TELEGRAM_BOT_TOKEN or not settings.TELEGRAM_BOT_USERNAME or not settings.TELEGRAM_WEBHOOK_SECRET:
            raise CommandError('Telegram token, username and webhook secret must be configured in the protected server environment.')
        try:
            me=bot_call('getMe',{})
            if me.get('username','').casefold()!=settings.TELEGRAM_BOT_USERNAME.casefold():
                raise CommandError('Configured bot username does not match the token.')
            if options['activate']:
                bot_call('setMyCommands',{'commands':[{'command':'start','description':'خانه و اتصال حساب'},{'command':'manage','description':'مدیریت عضویت اسکریپت‌ها'},{'command':'scripts','description':'اسکریپت‌های من و بررسی عضویت'},{'command':'help','description':'راهنما'},{'command':'cancel','description':'لغو عملیات فعلی'}]})
                bot_call('setWebhook',{'url':'https://l.mrmahmudi.ir/api/telegram/webhook/','secret_token':settings.TELEGRAM_WEBHOOK_SECRET,'allowed_updates':['message','callback_query','my_chat_member'],'drop_pending_updates':False})
            info=bot_call('getWebhookInfo',{})
            self.stdout.write('Bot verified: @'+me['username'])
            self.stdout.write('LMS webhook registered: '+str(info.get('url')=='https://l.mrmahmudi.ir/api/telegram/webhook/'))
            self.stdout.write('Pending Telegram updates: '+str(info.get('pending_update_count',0)))
        except CommandError:raise
        except Exception as exc:raise CommandError('Telegram connection/configuration failed ('+type(exc).__name__+'). Check HTTPS egress or TELEGRAM_PROXY_URL; MTProto proxies are not supported.') from None
