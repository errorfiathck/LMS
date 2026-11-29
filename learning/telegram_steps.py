"""Owned Telegram identity and short-lived, server-enforced step membership checks."""
import hashlib
import json
import re
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from urllib.request import Request, build_opener, ProxyHandler
from django.conf import settings
from django.db import transaction, IntegrityError
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from .models import TelegramIdentity, TelegramStepCheck, ScriptAssignment, ScriptResourceProgress


class TargetInput(serializers.Serializer):
    title=serializers.CharField(max_length=100)
    kind=serializers.ChoiceField(choices=['chat','bot','link'])
    url=serializers.URLField(max_length=300)
    chat_id=serializers.CharField(max_length=80,required=False,allow_blank=True,default='')
    def validate(self,v):
        from urllib.parse import urlsplit
        p=urlsplit(v['url'])
        if p.scheme!='https' or p.hostname!='t.me' or p.username or p.password or p.port or p.fragment:
            raise serializers.ValidationError('پیوند باید با https://t.me/ شروع شود.')
        if v['kind']=='chat' and not re.fullmatch(r'(@[A-Za-z][A-Za-z0-9_]{4,31}|-[1-9][0-9]{4,18})',v['chat_id']):
            raise serializers.ValidationError('شناسه کانال/گروه را با @ یا شناسه عددی گروه یا کانال را وارد کنید؛ پیوند دعوت شناسه نیست.')
        if v['kind']=='bot':
            if p.path.strip('/').lower()!=getattr(settings,'TELEGRAM_BOT_USERNAME','').lower() or p.query:
                raise serializers.ValidationError('تنها شروع ربات تأیید سامانه قابل بررسی است؛ ربات‌های دیگر را «پیوند راهنما» ثبت کنید.')
        return v


class TelegramInput(serializers.Serializer):
    enabled=serializers.BooleanField(default=False)
    allow_unverified=serializers.BooleanField(default=False)
    targets=TargetInput(many=True,max_length=10,default=list)
    def validate(self,v):
        if v['enabled'] and not getattr(settings,'TELEGRAM_VERIFICATION_READY',False):
            raise serializers.ValidationError('اتصال ربات سامانه هنوز تأیید نشده است؛ پیش از فعال‌سازی، مدیر سرور باید اتصال تلگرام را تکمیل کند.')
        if v['enabled'] and not v['targets']:raise serializers.ValidationError('دست‌کم یک مقصد اضافه کنید.')
        if v['enabled'] and not v['allow_unverified'] and any(t['kind']=='link' for t in v['targets']):
            raise serializers.ValidationError('پیوند راهنما قابل تأیید نیست؛ برای عبور الزامی فقط گروه، کانال یا ربات سامانه را انتخاب کنید.')
        keys=[(t['kind'],t['chat_id'] if t['kind']=='chat' else t['url'].lower()) for t in v['targets']]
        if len(set(keys))!=len(keys):raise serializers.ValidationError('مقصد تکراری است.')
        return v


def fingerprint(resource):
    return hashlib.sha256(json.dumps(resource.telegram_config,sort_keys=True).encode()).hexdigest()


def bot_call(method,data):
    token=getattr(settings,'TELEGRAM_BOT_TOKEN','')
    if not token:raise RuntimeError('unconfigured')
    # Fixed host/methods; never log exception URLs containing the bot token.
    if method not in ('getChatMember','getMe','getChat','getWebhookInfo','setWebhook','setMyCommands','answerCallbackQuery'):raise RuntimeError('invalid_method')
    req=Request('https://api.telegram.org/bot'+token+'/'+method,data=json.dumps(data).encode(),headers={'Content-Type':'application/json'})
    proxy=getattr(settings,'TELEGRAM_PROXY_URL','')
    opener=build_opener(ProxyHandler({'https':proxy} if proxy else {}))
    with opener.open(req,timeout=5) as response:body=json.loads(response.read(100_000))
    if body.get('ok') is not True:raise RuntimeError('telegram_error')
    return body['result']


def require_verified(user,resource):
    config=resource.telegram_config
    if not config.get('enabled') or config.get('allow_unverified'):return
    identity=TelegramIdentity.objects.filter(user=user,verified_at__isnull=False).first()
    check=TelegramStepCheck.objects.filter(user=user,resource=resource,config_hash=fingerprint(resource),
        verified_id=identity.telegram_id if identity else None,passed=True,expires_at__gt=timezone.now()).exists()
    if not identity or not check:
        raise serializers.ValidationError('ابتدا شناسه تلگرام و عضویت در همه مقصدهای این مرحله را تأیید کنید؛ در صورت گذشت زمان، دوباره بررسی کنید.')


def step_access(user,assignment_id,resource_id):
    assignment=get_object_or_404(ScriptAssignment,pk=assignment_id,user=user,script__is_published=True)
    progress=get_object_or_404(ScriptResourceProgress,assignment=assignment,resource_id=resource_id,resource__archived_at__isnull=True)
    from .script_visibility import can_view
    if progress.state=='locked' or not can_view(assignment,progress.resource):raise serializers.ValidationError('این مرحله در دسترس نیست.')
    if not progress.resource.telegram_config.get('enabled'):raise serializers.ValidationError('تأیید تلگرام برای این مرحله فعال نیست.')
    return progress.resource


@api_view(['GET','POST'])
@permission_classes([IsAuthenticated])
def verification(request,assignment_id,resource_id):
    resource=step_access(request.user,assignment_id,resource_id)
    identity=TelegramIdentity.objects.filter(user=request.user).first()
    if request.method=='GET':
        saved=TelegramStepCheck.objects.filter(user=request.user,resource=resource,config_hash=fingerprint(resource),verified_id=identity.telegram_id if identity else None,expires_at__gt=timezone.now()).first()
        return Response({'telegram_id':str(identity.telegram_id) if identity and identity.telegram_id else '',
            'check':{'passed':saved.passed,'results':saved.results,'valid_seconds':max(0,int((saved.expires_at-timezone.now()).total_seconds()))} if saved else None,
            'identity_verified':bool(identity and identity.verified_at),'bot_username':getattr(settings,'TELEGRAM_BOT_USERNAME','')},headers={'Cache-Control':'no-store'})
    action=request.data.get('action')
    if action=='link':
        value=str(request.data.get('telegram_id','')).translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹','0123456789'))
        if not re.fullmatch('[1-9][0-9]{3,15}',value):raise serializers.ValidationError('شناسه عددی مثبت تلگرام را وارد کنید؛ شماره تلفن یا نام کاربری نیست.')
        nonce=secrets.token_urlsafe(24)
        with transaction.atomic():
            identity,_=TelegramIdentity.objects.get_or_create(user=request.user)
            identity=TelegramIdentity.objects.select_for_update().get(pk=identity.pk)
            identity.requested_id=int(value);identity.nonce_hash=hashlib.sha256(nonce.encode()).hexdigest()
            identity.nonce_expires_at=timezone.now()+timedelta(minutes=10)
            identity.save()
        username=getattr(settings,'TELEGRAM_BOT_USERNAME','')
        if not username:raise serializers.ValidationError('ربات سامانه هنوز پیکربندی نشده است.')
        return Response({'url':f'https://t.me/{username}?start={nonce}','expires_minutes':10})
    if action!='check':raise serializers.ValidationError('درخواست معتبر نیست.')
    return Response(check_membership(request.user,resource),headers={'Cache-Control':'no-store'})


def check_membership(user,resource):
    identity=TelegramIdentity.objects.filter(user=user).first()
    if not identity or not identity.verified_at:raise serializers.ValidationError('ابتدا اتصال حساب را در ربات تأیید کنید و سپس دوباره بررسی کنید.')
    previous=TelegramStepCheck.objects.filter(user=user,resource=resource).first()
    now=timezone.now()
    if previous and previous.checked_at>now-timedelta(seconds=10) and previous.config_hash==fingerprint(resource):
        raise serializers.ValidationError('برای بررسی دوباره چند ثانیه صبر کنید.')
    config_hash=fingerprint(resource)
    targets=resource.telegram_config.get('targets',[])
    def check(target):
        result={'title':target['title'],'url':target['url'],'status':'unknown'}
        if target['kind']=='link':return result|{'status':'unverifiable'}
        if target['kind']=='bot':return result|{'status':'joined'}
        try:
            member=bot_call('getChatMember',{'chat_id':target['chat_id'],'user_id':identity.telegram_id})
            joined=member.get('status') in ('creator','administrator','member') or member.get('status')=='restricted' and member.get('is_member') is True
            return result|{'status':'joined' if joined else 'missing'}
        except Exception:return result # Outages/permissions never masquerade as non-membership or success.
    with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(check,targets))
    passed=bool(results) and all(r['status']=='joined' for r in results)
    with transaction.atomic():
        current=TelegramIdentity.objects.select_for_update().get(user=user)
        if current.telegram_id!=identity.telegram_id or not current.verified_at:raise serializers.ValidationError('حساب تلگرام تغییر کرد؛ دوباره بررسی کنید.')
        resource.refresh_from_db(fields=['telegram_config'])
        if fingerprint(resource)!=config_hash:raise serializers.ValidationError('مقصدهای مرحله تغییر کرده‌اند؛ دوباره بررسی کنید.')
        TelegramStepCheck.objects.update_or_create(user=user,resource=resource,defaults={
            'config_hash':config_hash,'verified_id':identity.telegram_id,'passed':passed,
            'expires_at':now+timedelta(minutes=2),'results':results})
    return {'passed':passed,'results':results,'valid_seconds':120}


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def webhook(request):
    expected=getattr(settings,'TELEGRAM_WEBHOOK_SECRET','')
    if not expected or not secrets.compare_digest(request.headers.get('X-Telegram-Bot-Api-Secret-Token',''),expected):
        return Response(status=403)
    from .telegram_bot import handle_update
    return Response(handle_update(request.data))



from .access import ScopedAdmin
@api_view(['GET'])
@permission_classes([ScopedAdmin])
def configuration(request):
    return Response({'username':getattr(settings,'TELEGRAM_BOT_USERNAME',''),
        'configured':bool(getattr(settings,'TELEGRAM_VERIFICATION_READY',False) and getattr(settings,'TELEGRAM_BOT_TOKEN','') and getattr(settings,'TELEGRAM_BOT_USERNAME','') and getattr(settings,'TELEGRAM_WEBHOOK_SECRET',''))},headers={'Cache-Control':'no-store'})


@api_view(['GET','POST'])
@permission_classes([IsAuthenticated])
def account_link(request):
    identity=TelegramIdentity.objects.filter(user=request.user).first()
    username=getattr(settings,'TELEGRAM_BOT_USERNAME','')
    if request.method=='GET':
        return Response({'configured':bool(username and getattr(settings,'TELEGRAM_BOT_TOKEN','') and getattr(settings,'TELEGRAM_VERIFICATION_READY',False)), 'username':username,
            'linked':bool(identity and identity.verified_at),'telegram_id':str(identity.telegram_id) if identity and identity.verified_at else ''},headers={'Cache-Control':'no-store'})
    if not username or not getattr(settings,'TELEGRAM_BOT_TOKEN','') or not getattr(settings,'TELEGRAM_VERIFICATION_READY',False):
        raise serializers.ValidationError('اتصال ربات هنوز پیکربندی نشده است.')
    nonce=secrets.token_urlsafe(24)
    with transaction.atomic():
        identity,_=TelegramIdentity.objects.get_or_create(user=request.user)
        identity=TelegramIdentity.objects.select_for_update().get(pk=identity.pk)
        identity.requested_id=None
        identity.nonce_hash=hashlib.sha256(nonce.encode()).hexdigest()
        identity.nonce_expires_at=timezone.now()+timedelta(minutes=10)
        identity.save()
    return Response({'url':f'https://t.me/{username}?start={nonce}','expires_minutes':10},headers={'Cache-Control':'no-store'})
