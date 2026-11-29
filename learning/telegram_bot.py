"""Private-chat management for Telegram script requirements.

A Telegram account must prove ownership of a logged-in LMS account using a
single-use link. Authorization is rechecked on every command and callback.
"""
import hashlib
import secrets
import uuid
from datetime import timedelta
from django.db import transaction, IntegrityError
from django.core.cache import cache
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from .access import allowed
from .models import (TelegramIdentity, TelegramBotSession, TelegramBotUpdate, TelegramStepCheck,
    Script, ScriptResource, ScriptResourceProgress, AuditLog, TelegramManagedChat)
from .telegram_steps import bot_call, check_membership, fingerprint, TelegramInput, TargetInput

PAGE=6
LABELS={'joined':'✅ عضو است','missing':'❌ عضو نیست','unknown':'⚠️ بررسی نامشخص؛ دسترسی یا اتصال ربات را بررسی کنید','unverifiable':'ℹ️ پیوند راهنما؛ قابل تأیید نیست'}


def button(text,data):
    return {'text':text[:55],'callback_data':data}


def message(chat_id,text,rows=None):
    result={'method':'sendMessage','chat_id':chat_id,'text':text[:4000], 'link_preview_options':{'is_disabled':True}}
    if rows:result['reply_markup']={'inline_keyboard':rows}
    return result


def manager(user,write=False):
    return bool(user and user.is_active and user.is_staff and allowed(user,'training',write))


def home(chat_id,user):
    rows=[[button('📚 اسکریپت‌های من','mine:0')]]
    if manager(user):rows.append([button('⚙️ مدیریت عضویت اسکریپت‌ها','scripts:0')])
    rows.append([{'text':'🌐 ورود به سامانه / اتصال حساب','url':'https://l.mrmahmudi.ir/#telegram-link'}])
    greeting=f'سلام {user.get_full_name() or "همکار گرامی"} 👋' if user else 'به ربات بررسی عضویت آکادمی خوش آمدید 👋'
    return message(chat_id,greeting+'\n\nبرای اتصال اولیه، در سامانه وارد «ویرایش پروفایل ← اتصال تلگرام» شوید و پیوند اتصال را در همین حساب تلگرام باز کنید. پس از اتصال، بررسی و مدیریت عضویت از همین ربات انجام می‌شود.\n\n/help راهنما · /cancel لغو عملیات',rows)


def link_account(chat_id,uid,nonce):
    digest=hashlib.sha256(nonce.encode()).hexdigest()
    try:
        with transaction.atomic():
            identity=TelegramIdentity.objects.select_for_update().select_related('user').filter(nonce_hash=digest,nonce_expires_at__gt=timezone.now()).first()
            if not identity or not identity.user.is_active or identity.requested_id not in (None,uid):
                return message(chat_id,'پیوند منقضی شده یا متعلق به این حساب نیست. از پروفایل سامانه پیوند تازه بگیرید.\nشناسه شما: '+str(uid))
            identity.telegram_id=uid;identity.verified_at=timezone.now();identity.nonce_hash='';identity.nonce_expires_at=None
            identity.save();TelegramStepCheck.objects.filter(user=identity.user).delete()
            TelegramBotSession.objects.filter(telegram_id=uid).delete()
            AuditLog.objects.create(actor=identity.user,action='telegram_account_linked',object_type='auth.User',object_id=str(identity.user_id))
            result=home(chat_id,identity.user);result['text']='✅ حساب تلگرام شما تأیید شد.\n\n'+result['text'];return result
    except IntegrityError:
        return message(chat_id,'این حساب تلگرام قبلاً به حساب دیگری متصل شده است. با مدیر تماس بگیرید.')


def get_resource(resource_id):
    return ScriptResource.objects.select_related('script').get(pk=uuid.UUID(resource_id),script__archived_at__isnull=True)


def remember(uid,state):
    TelegramBotSession.objects.update_or_create(telegram_id=uid,defaults={'state':state})


def stage_menu(chat_id,user,resource):
    config=resource.telegram_config
    targets=config.get('targets',[])
    text=f'⚙️ {resource.script.title}\nمرحله: {resource.title}\n\nوضعیت: {"فعال" if config.get("enabled") else "غیرفعال"}\nنوع: {"الزامی" if not config.get("allow_unverified") else "اختیاری"}\n'
    for i,target in enumerate(targets):text+=f'\n{i+1}. {target["title"]} · {target.get("chat_id") or "پیوند"}'
    if not targets:text+='\nهنوز مقصدی ثبت نشده است.'
    key=resource.pk.hex
    rows=[[button('👥 وضعیت اعضای اسکریپت',f'people:{key}:all:0'),button('🔎 جست‌وجوی عضو',f'find:{key}')]]
    if manager(user,True):
        rows += [[button('➕ افزودن گروه / کانال',f'add:{key}')],
                 [button('⏻ '+('غیرفعال‌کردن' if config.get('enabled') else 'فعال‌کردن'),f'toggle:{key}'),button('↔️ '+('اختیاری‌کردن' if not config.get('allow_unverified') else 'الزامی‌کردن'),f'optional:{key}')]]
        for i,target in enumerate(targets):rows.append([button('✏️ '+target['title'],f'edit:{key}:{i}:{fingerprint(resource)[:8]}'),button('حذف',f'del:{key}:{i}:{fingerprint(resource)[:8]}')])
    rows += [[button('↩️ مراحل اسکریپت',f'steps:{resource.script_id.hex}:0'),button('خانه','home')]]
    return message(chat_id,text+'\n\nتغییر مقصدها، تأییدهای قبلی عضویت را منقضی می‌کند؛ نتایج آموزشی حذف نمی‌شوند.',rows)


def prepare_change(chat_id,uid,resource,config):
    form=TelegramInput(data=config);form.is_valid(raise_exception=True)
    nonce=secrets.token_hex(8)
    remember(uid,{'mode':'confirm','resource':str(resource.pk),'fingerprint':fingerprint(resource),'config':form.validated_data,'nonce':nonce})
    text=f'🔎 بررسی تغییرات\nاسکریپت: {resource.script.title}\nمرحله: {resource.title}\nوضعیت جدید: {"فعال" if config.get("enabled") else "غیرفعال"}\nنوع جدید: {"اختیاری" if config.get("allow_unverified") else "الزامی"}\n\nمقصدهای جدید:'
    for target in config['targets']:text+='\n• '+target['title']+' · '+(target.get('chat_id') or target['url'])
    return message(chat_id,text+'\n\nبرای ثبت، تأیید کنید. پیشرفت و نتایج موجود حفظ می‌شوند.',[[button('✅ تأیید و ذخیره','save:'+nonce)],[button('انصراف',f'stage:{resource.pk.hex}')]])


def validate_bot_target(target):
    """Do not enable unverifiable targets when the bot lacks admin status."""
    me=cache.get('telegram-manager-bot-id')
    if not me:
        me=bot_call('getMe',{})['id'];cache.set('telegram-manager-bot-id',me,300)
    chat=bot_call('getChat',{'chat_id':target['chat_id']})
    if chat.get('type') not in ('group','supergroup','channel'):raise ValidationError('مقصد باید گروه یا کانال باشد.')
    member=bot_call('getChatMember',{'chat_id':chat['id'],'user_id':me})
    if member.get('status') not in ('creator','administrator'):
        raise ValidationError('ابتدا ربات را در این گروه یا کانال مدیر کنید؛ سپس دوباره تلاش کنید.')
    return target


def personnel(chat_id,user,resource,kind,page,search=''):
    from .models import ScriptAssignment
    from .telegram_steps import fingerprint
    assignments=list(ScriptAssignment.objects.filter(script=resource.script,user__is_active=True).select_related('user','user__telegramidentity').order_by('user__first_name','user_id'))
    checks={c.user_id:c for c in TelegramStepCheck.objects.filter(resource=resource)}
    rows=[];items=[]
    for assignment in assignments:
        identity=getattr(assignment.user,'telegramidentity',None)
        check=checks.get(assignment.user_id)
        linked=bool(identity and identity.verified_at)
        valid=bool(linked and check and check.config_hash==fingerprint(resource) and check.verified_id==identity.telegram_id and check.expires_at>timezone.now())
        state='unlinked' if not linked else 'passed' if valid and check.passed else 'missing' if valid and any(r['status']=='missing' for r in check.results) else 'unknown'
        if (kind=='all' or kind==state) and (not search or search.casefold() in assignment.user.get_full_name().casefold()):items.append((assignment,state))
    captions={'passed':'✅ تأییدشده','unlinked':'🔗 متصل نشده','missing':'❌ عضویت ناقص','unknown':'⏳ نیاز به بررسی'}
    for assignment,state in items[page*PAGE:(page+1)*PAGE]:
        progress=ScriptResourceProgress.objects.filter(assignment=assignment,resource=resource).first()
        if progress:rows.append([button(f'{assignment.user.get_full_name() or "عضو"} · {captions[state]}',f'who:{progress.pk}')])
    rows.insert(0,[button('همه',f'people:{resource.pk.hex}:all:0'),button('عضویت ناقص',f'people:{resource.pk.hex}:missing:0')])
    rows.insert(1,[button('تأییدشده',f'people:{resource.pk.hex}:passed:0'),button('متصل نشده',f'people:{resource.pk.hex}:unlinked:0'),button('نیاز به بررسی',f'people:{resource.pk.hex}:unknown:0')])
    nav=[]
    if page:nav.append(button('قبلی',f'people:{resource.pk.hex}:{kind}:{page-1}'))
    if (page+1)*PAGE<len(items):nav.append(button('بعدی',f'people:{resource.pk.hex}:{kind}:{page+1}'))
    if nav:rows.append(nav)
    rows.append([button('↩️ مرحله',f'stage:{resource.pk.hex}')])
    return message(chat_id,f'👥 {resource.title}\n{len(items)} عضو مطابق فیلتر · صفحه {page+1}\nتأیید عضویت دو دقیقه اعتبار دارد؛ وضعیت منقضی‌شده «نیاز به بررسی» است.',rows)


def check_progress(chat_id,user,progress,admin=False):
    if admin:
        if not manager(user):raise ValidationError('دسترسی مدیریت آموزش ندارید.')
    elif progress.assignment.user_id!=user.pk:
        raise ValidationError('دسترسی ندارید.')
    else:
        from .telegram_steps import step_access
        step_access(user,progress.assignment_id,progress.resource_id)
    target_user=progress.assignment.user
    result=check_membership(target_user,progress.resource)
    text=f'نتیجه عضویت · {target_user.get_full_name() or "عضو"}\n{progress.resource.title}\n\n'
    for item in result['results']:text+=item['title']+'\n'+LABELS[item['status']]+'\n\n'
    text+='✅ همه عضویت‌ها تأیید شد.' if result['passed'] else 'تأیید کامل نشده است. نتیجه نامشخص، به‌معنی عضو نبودن نیست.'
    AuditLog.objects.create(actor=user,action='telegram_membership_checked',object_type='script_resource',object_id=str(progress.resource_id),metadata={'user_id':target_user.pk,'passed':result['passed'],'source':'telegram_bot'})
    rows=[[{'text':item['title'][:50],'url':item['url']}] for item in result['results']]
    rows.append([button('بررسی مجدد',f'{"who" if admin else "check"}:{progress.pk}'),button('خانه','home')])
    return message(chat_id,text,rows)


def dispatch(chat_id,uid,user,text,callback):
    if text.startswith('/help'):
        return message(chat_id,'راهنما\n\n۱. اتصال حساب از ویرایش پروفایل سامانه\n۲. افزودن ربات به گروه/کانال به‌عنوان مدیر\n۳. مدیریت ← اسکریپت ← مرحله ← افزودن مقصد\n۴. تأیید تغییرات\n۵. بررسی اعضا و وضعیت عضویت\n\nاعضا از «اسکریپت‌های من» عضویت خود را بررسی می‌کنند. خطای اتصال یا مجوز، هرگز موفقیت یا عدم عضویت تلقی نمی‌شود.\n\n/start خانه · /manage مدیریت · /cancel لغو',[[button('خانه','home')]])
    if text.startswith('/cancel'):
        TelegramBotSession.objects.filter(telegram_id=uid).delete();return home(chat_id,user)
    if not user:return home(chat_id,None)
    session=TelegramBotSession.objects.filter(telegram_id=uid,updated_at__gt=timezone.now()-timedelta(minutes=20)).first()
    if text and not text.startswith('/') and session and session.state.get('mode')=='search':
        if not manager(user):raise ValidationError('دسترسی مدیریت آموزش ندارید.')
        query=text[:100].strip();remember(uid,{**session.state,'query':query})
        return personnel(chat_id,user,get_resource(session.state['resource']),'all',0,query)
    if text.startswith('/target '):
        if not manager(user,True):raise ValidationError('مجوز ویرایش آموزش ندارید.')
        session=TelegramBotSession.objects.filter(telegram_id=uid,updated_at__gt=timezone.now()-timedelta(minutes=20)).first()
        if not session or session.state.get('mode')!='target':raise ValidationError('ابتدا یک مرحله و سپس افزودن/ویرایش مقصد را انتخاب کنید.')
        state=session.state;resource=get_resource(state['resource'])
        if fingerprint(resource)!=state['fingerprint']:raise ValidationError('تنظیمات مرحله تغییر کرده است؛ مرحله را دوباره باز کنید.')
        parts=[part.strip() for part in text[len('/target '):].split('|')]
        if len(parts)!=3:raise ValidationError('قالب صحیح: /target عنوان | @username یا -100شناسه | https://t.me/پیوند')
        form=TargetInput(data={'title':parts[0],'kind':'chat','chat_id':parts[1],'url':parts[2]});form.is_valid(raise_exception=True)
        target=validate_bot_target(form.validated_data)
        config={**resource.telegram_config};targets=list(config.get('targets',[]))
        if state.get('index') is None:targets.append(target)
        else:targets[state['index']]=target
        config.update(targets=targets,enabled=config.get('enabled',False),allow_unverified=config.get('allow_unverified',False))
        return prepare_change(chat_id,uid,resource,config)
    data=callback or ('scripts:0' if text.startswith('/manage') else 'mine:0' if text.startswith('/scripts') else 'home')
    if data=='home':return home(chat_id,user)
    parts=data.split(':');action=parts[0]
    if action in ('mine','ownsteps'):
        from .models import ScriptAssignment
        if action=='mine':
            page=max(0,int(parts[1]));items=list(ScriptAssignment.objects.filter(user=user,script__is_published=True).select_related('script').order_by('-assigned_at'));rows=[[button(a.script.title,'ownsteps:'+a.pk.hex+':0')] for a in items[page*PAGE:(page+1)*PAGE]]
            if page:rows.append([button('قبلی',f'mine:{page-1}')])
            if (page+1)*PAGE<len(items):rows.append([button('بعدی',f'mine:{page+1}')])
            rows.append([button('خانه','home')]);return message(chat_id,'📚 اسکریپت‌های من' if items else 'اسکریپتی به شما تخصیص داده نشده است.',rows)
        assignment=ScriptAssignment.objects.get(pk=uuid.UUID(parts[1]),user=user,script__is_published=True)
        from .script_visibility import visible_resource_ids
        visible=visible_resource_ids(assignment)
        items=[p for p in assignment.progress.select_related('resource').exclude(state='locked').filter(resource__archived_at__isnull=True) if p.resource.telegram_config.get('enabled') and (visible is None or p.resource_id in visible)]
        page=max(0,int(parts[2])) if len(parts)>2 else 0
        rows=[[button(p.resource.title,f'check:{p.pk}')] for p in items[page*PAGE:(page+1)*PAGE]]
        if page:rows.append([button('قبلی',f'ownsteps:{assignment.pk.hex}:{page-1}')])
        if (page+1)*PAGE<len(items):rows.append([button('بعدی',f'ownsteps:{assignment.pk.hex}:{page+1}')])
        rows.append([button('خانه','home')]);return message(chat_id,'مرحله عضویت را انتخاب کنید.' if items else 'مرحله عضویت بازی در این مسیر ندارید.',rows)
    if action=='check':
        progress=ScriptResourceProgress.objects.select_related('assignment__user','resource__script').get(pk=int(parts[1]),assignment__user=user)
        return check_progress(chat_id,user,progress)
    if not manager(user):raise ValidationError('دسترسی مدیریت آموزش ندارید.')
    if action=='scripts':
        page=max(0,int(parts[1]));items=list(Script.objects.order_by('title'));rows=[[button(s.title,'steps:'+s.pk.hex+':0')] for s in items[page*PAGE:(page+1)*PAGE]]
        nav=[]
        if page:nav.append(button('قبلی',f'scripts:{page-1}'))
        if (page+1)*PAGE<len(items):nav.append(button('بعدی',f'scripts:{page+1}'))
        if nav:rows.append(nav)
        rows.append([button('خانه','home')]);return message(chat_id,'⚙️ مدیریت عضویت · اسکریپت را انتخاب کنید.',rows)
    if action=='steps':
        script=Script.objects.get(pk=uuid.UUID(parts[1]));page=max(0,int(parts[2]));items=list(script.resources.filter(parent__isnull=True).exclude(kind='test').order_by('ordering','pk'))
        rows=[[button(('✅ ' if r.telegram_config.get('enabled') else '◻️ ')+r.title,'stage:'+r.pk.hex)] for r in items[page*PAGE:(page+1)*PAGE]]
        nav=[]
        if page:nav.append(button('قبلی',f'steps:{script.pk.hex}:{page-1}'))
        if (page+1)*PAGE<len(items):nav.append(button('بعدی',f'steps:{script.pk.hex}:{page+1}'))
        if nav:rows.append(nav)
        rows.append([button('اسکریپت‌ها','scripts:0')]);return message(chat_id,'📂 '+script.title+'\nمرحله را انتخاب کنید.',rows)
    if action=='who':
        progress=ScriptResourceProgress.objects.select_related('assignment__user','resource__script').get(pk=int(parts[1]),resource__archived_at__isnull=True)
        return check_progress(chat_id,user,progress,True)
    if action=='find':
        resource=get_resource(parts[1]);remember(uid,{'mode':'search','resource':str(resource.pk)})
        return message(chat_id,'نام یا نام خانوادگی عضو را ارسال کنید. /cancel لغو',[[button('بازگشت',f'stage:{resource.pk.hex}')]])
    if action=='people':
        resource=get_resource(parts[1]);query=session.state.get('query','') if session and session.state.get('mode')=='search' and session.state.get('resource')==str(resource.pk) else ''
        return personnel(chat_id,user,resource,parts[2],max(0,int(parts[3])),query)
    if action=='stage':return stage_menu(chat_id,user,get_resource(parts[1]))
    if not manager(user,True):raise ValidationError('مجوز ویرایش آموزش ندارید.')
    if action=='save':
        session=TelegramBotSession.objects.select_for_update().filter(telegram_id=uid,updated_at__gt=timezone.now()-timedelta(minutes=20)).first()
        if not session or session.state.get('mode')!='confirm' or not secrets.compare_digest(session.state.get('nonce',''),parts[1]):raise ValidationError('تأیید منقضی شده است. مرحله را دوباره باز کنید.')
        state=session.state
        resource=get_resource(state['resource'])
        Script.objects.select_for_update().get(pk=resource.script_id)
        resource=ScriptResource.objects.select_for_update().select_related('script').get(pk=resource.pk)
        if fingerprint(resource)!=state['fingerprint']:raise ValidationError('مدیر دیگری تنظیمات را تغییر داده است؛ دوباره بررسی کنید.')
        form=TelegramInput(data=state['config']);form.is_valid(raise_exception=True)
        before=resource.telegram_config;resource.telegram_config=form.validated_data;resource.save(update_fields=['telegram_config'])
        AuditLog.objects.create(actor=user,action='telegram_step_configured',object_type='script_resource',object_id=str(resource.pk),metadata={'source':'telegram_bot','before':before,'after':resource.telegram_config})
        session.delete();result=stage_menu(chat_id,user,resource);result['text']='✅ تنظیمات ثبت شد.\n\n'+result['text'];return result
    resource=get_resource(parts[1])
    if resource.kind=='test':raise ValidationError('الزام عضویت را روی مرحله آموزشی تنظیم کنید.')
    if action=='choose':
        target_chat=TelegramManagedChat.objects.get(pk=int(parts[2]),bot_admin=True)
        if target_chat.username:
            form=TargetInput(data={'title':target_chat.title[:100],'kind':'chat','chat_id':str(target_chat.chat_id),'url':'https://t.me/'+target_chat.username});form.is_valid(raise_exception=True)
            target=validate_bot_target(form.validated_data)
            config={**resource.telegram_config,'targets':[*resource.telegram_config.get('targets',[]),target]}
            config.setdefault('enabled',False);config.setdefault('allow_unverified',False)
            return prepare_change(chat_id,uid,resource,config)
        remember(uid,{'mode':'target','resource':str(resource.pk),'fingerprint':fingerprint(resource),'index':None})
        return message(chat_id,'این مقصد خصوصی است. پیوند دعوت را در دستور زیر جایگزین و ارسال کنید:\n\n/target '+target_chat.title[:100]+' | '+str(target_chat.chat_id)+' | https://t.me/+INVITE\n\n/cancel لغو')
    if action in ('edit','del') and (len(parts)<4 or parts[3]!=fingerprint(resource)[:8]):
        raise ValidationError('فهرست مقصدها تغییر کرده است؛ مرحله را دوباره باز کنید.')
    if action in ('add','edit'):
        index=int(parts[2]) if action=='edit' else None
        if index is not None and not 0<=index<len(resource.telegram_config.get('targets',[])):raise ValidationError('مقصد تغییر کرده است؛ مرحله را دوباره باز کنید.')
        remember(uid,{'mode':'target','resource':str(resource.pk),'fingerprint':fingerprint(resource),'index':index})
        known=[[button('➕ '+chat.title,f'choose:{resource.pk.hex}:{chat.pk}')] for chat in TelegramManagedChat.objects.filter(bot_admin=True).order_by('-updated_at')[:10]] if action=='add' else []
        return message(chat_id,'عنوان، شناسه و پیوند را به این شکل ارسال کنید:\n\n/target کانال آموزش | @channelname | https://t.me/channelname\n\nبرای مقصد خصوصی، شناسه عددی -100… و پیوند دعوت معتبر را وارد کنید. ربات باید در مقصد مدیر باشد.\n/cancel لغو',known+[[button('انصراف','stage:'+resource.pk.hex)]])
    config={**resource.telegram_config,'targets':list(resource.telegram_config.get('targets',[]))}
    config.setdefault('enabled',False);config.setdefault('allow_unverified',False)
    if action=='toggle':
        config['enabled']=not config['enabled']
        if config['enabled']:
            for target in config['targets']:
                if target['kind']=='chat':validate_bot_target(target)
    elif action=='optional':config['allow_unverified']=not config['allow_unverified']
    elif action=='del':
        if len(parts)<4 or parts[3]!=fingerprint(resource)[:8]:raise ValidationError('فهرست مقصدها تغییر کرده است؛ مرحله را دوباره باز کنید.')
        index=int(parts[2]);config['targets'].pop(index)
        if not config['targets']:config['enabled']=False
    else:raise ValidationError('درخواست معتبر نیست.')
    return prepare_change(chat_id,uid,resource,config)


def handle_update(update):
    if not isinstance(update,dict):return {}
    membership=update.get('my_chat_member')
    if isinstance(membership,dict):
        chat=membership.get('chat') or {};member=membership.get('new_chat_member') or {}
        if not isinstance(chat,dict) or not isinstance(member,dict):return {}
        if chat.get('type') in ('group','supergroup','channel') and type(chat.get('id')) is int:
            TelegramManagedChat.objects.update_or_create(chat_id=chat['id'],defaults={'title':str(chat.get('title','گروه'))[:200],'username':str(chat.get('username',''))[:80],'bot_admin':member.get('status') in ('administrator','creator')})
        return {}
    callback=update.get('callback_query') or {}
    if not isinstance(callback,dict):return {}
    msg=callback.get('message') or update.get('message') or {}
    if not isinstance(msg,dict):return {}
    sender=callback.get('from') or msg.get('from') or {};chat=msg.get('chat') or {}
    if not isinstance(sender,dict) or not isinstance(chat,dict):return {}
    uid=sender.get('id');chat_id=chat.get('id');text=msg.get('text','') if not callback else '';data=callback.get('data','')
    if chat.get('type')!='private' or type(uid) is not int or chat_id!=uid or sender.get('is_bot') or not isinstance(text,str) or not isinstance(data,str):return {}
    if callback.get('id'):
        try:bot_call('answerCallbackQuery',{'callback_query_id':callback['id']})
        except Exception:pass
    update_id=update.get('update_id')
    with transaction.atomic():
        if type(update_id) is int:
            receipt,created=TelegramBotUpdate.objects.get_or_create(update_id=update_id)
            if not created:return receipt.response
        else:receipt=None
        rate_key='telegram-bot-rate:'+str(uid)
        cache.add(rate_key,0,60)
        if cache.incr(rate_key)>30:
            result=message(chat_id,'درخواست‌ها زیاد است؛ یک دقیقه صبر کنید.')
            if receipt:receipt.response=result;receipt.save(update_fields=['response'])
            return result
        identity=TelegramIdentity.objects.select_related('user').filter(telegram_id=uid,verified_at__isnull=False,user__is_active=True).first()
        user=identity.user if identity else None
        try:
            if text and text.split()[0].split('@')[0]=='/start' and len(text.split())==2:
                result=link_account(chat_id,uid,text.split()[1])
            else:result=dispatch(chat_id,uid,user,text,data)
        except ValidationError as exc:
            def flatten(value):
                if isinstance(value,dict):return ' · '.join(flatten(v) for v in value.values())
                if isinstance(value,list):return ' · '.join(flatten(v) for v in value)
                return str(value)
            result=message(chat_id,'⚠️ '+flatten(exc.detail),[[button('خانه','home')]])
        except (ValueError,IndexError,KeyError,Script.DoesNotExist,ScriptResource.DoesNotExist,ScriptResourceProgress.DoesNotExist,TelegramManagedChat.DoesNotExist):
            result=message(chat_id,'این گزینه دیگر در دسترس نیست. از منوی اصلی دوباره انتخاب کنید.',[[button('خانه','home')]])
        except Exception:
            result=message(chat_id,'ارتباط با تلگرام یا سامانه موقتاً برقرار نشد. دوباره تلاش کنید؛ عضویت شما تأیید یا رد نشده است.',[[button('خانه','home')]])
        if receipt:
            receipt.response=result;receipt.save(update_fields=['response'])
        return result
