"""A transactional, deduplicated SMS and in-app alert for each leave decision."""
import uuid
from .models import Notification
from .personnel_models import PersonnelBroadcast, SMSOutbox
from .phones import normalize_phone_number
from .iranian_dates import jalali_string


def notify_leave_decision(record):
    cancelled=record.status=='closed' and record.reference.startswith(('cancelled_approved:','cancelled_pending:'))
    if record.kind != 'leave' or record.status not in ('approved', 'rejected') and not cancelled:
        return
    if cancelled:
        SMSOutbox.objects.filter(broadcast__audience__leave_id=str(record.pk),status='pending').exclude(broadcast__audience__status='closed').update(status='cancelled',error='leave_cancelled')
    key = f'leave-decision:{record.pk}:{record.status}'
    digits = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')
    duration = f'{record.minutes // 60} ساعت و {record.minutes % 60} دقیقه'.translate(digits)
    outcome = 'لغو شد و سهمیه آن به مانده مرخصی بازگردانده شد' if cancelled else 'تأیید شد' if record.status == 'approved' else 'رد شد'
    title = 'نتیجه درخواست مرخصی'
    body = f'درخواست مرخصی شما برای تاریخ {jalali_string(record.occurred_at).translate(digits)} به مدت {duration} {outcome}.'
    if record.reference:
        from .leave_state import cancellation_note
        body += '\nتوضیح: '+cancellation_note(record.reference)
    body += '\nhttps://l.mrmahmudi.ir/'
    Notification.objects.get_or_create(dedupe_key=key, defaults={
        'user':record.user, 'kind':'leave_decision', 'title':title, 'body':body})
    broadcast, _ = PersonnelBroadcast.objects.get_or_create(
        request_key=uuid.uuid5(uuid.NAMESPACE_URL,key), defaults={
            'title':title, 'body':body, 'channel':'message', 'sms':True,
            'audience':{'purpose':'leave_decision', 'leave_id':str(record.pk),
                        'status':record.status, 'type':'users', 'ids':[record.user_id], 'recipients':[record.user_id]}})
    phone = normalize_phone_number(record.user.username)
    SMSOutbox.objects.get_or_create(broadcast=broadcast, user=record.user, defaults={
        'phone':phone or '', 'status':'pending' if phone else 'failed', 'error':'' if phone else 'invalid_phone'})


def notify_leave_review(record, policy):
    """Queue one administrative alert per pending request and authorized recipient."""
    if record.kind!='leave' or record.status!='pending':return
    from .leave_access import review_administrators
    admins=review_administrators(policy)
    if not admins:return
    key=f'leave-review:{record.pk}'
    body='درخواست مرخصی جدیدی نیازمند تأیید شماست. لطفاً برای بررسی و تأیید یا رد درخواست، وارد لینک زیر شوید:\nhttps://l.mrmahmudi.ir/#admin-leave'
    broadcast,_=PersonnelBroadcast.objects.get_or_create(request_key=uuid.uuid5(uuid.NAMESPACE_URL,key),defaults={
        'title':'درخواست مرخصی نیازمند بررسی','body':body,'channel':'message','sms':True,
        'audience':{'purpose':'leave_review','leave_id':str(record.pk),'type':'users','ids':[u.pk for u in admins],'recipients':[u.pk for u in admins]}})
    for user in admins:
        Notification.objects.get_or_create(dedupe_key=f'{key}:{user.pk}',defaults={'user':user,'kind':'leave_review','title':'درخواست مرخصی نیازمند بررسی','body':body})
        phone=normalize_phone_number(user.username)
        if phone:SMSOutbox.objects.get_or_create(broadcast=broadcast,user=user,defaults={'phone':phone,'status':'pending'})
