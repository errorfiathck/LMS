"""Transactional, deduplicated fine alerts shared by every personnel fine source."""
import uuid
from zoneinfo import ZoneInfo
from .models import Notification
from .personnel_models import PersonnelBroadcast,SMSOutbox
from .phones import normalize_phone_number
from .iranian_dates import jalali_string

PANEL_URL='https://l.mrmahmudi.ir/#notifications'
def price(amount):
    value=f'{amount:,.2f}'.rstrip('0').rstrip('.')
    return value.translate(str.maketrans('0123456789,.','۰۱۲۳۴۵۶۷۸۹٬٫'))+' تومان'
def sms_text(amount):
    return f'جریمه‌ای به مبلغ {price(amount)} برای حساب کاربری شما ثبت شده است. جهت مشاهده جزئیات و بررسی موضوع، از طریق لینک زیر وارد بخش «اعلان‌ها» شوید.\n{PANEL_URL}'

def fine_sms(record):
    if record.source=='attendance_early_leave_departure':
        seconds=int(record.reference.removeprefix('early_seconds:'))
        return f'به دلیل خروج {record.minutes} دقیقه و {seconds%60} ثانیه پیش از شروع مرخصی تأییدشده، جریمه‌ای به مبلغ {price(record.amount)} برای شما ثبت شد.\n{PANEL_URL}'
    if record.source=='attendance_missing_checkout':
        return f'به دلیل ثبت نشدن خروج معتبر تا ساعت {record.occurred_at.astimezone(ZoneInfo("Asia/Tehran")).strftime("%H:%M")} در تاریخ {jalali_string(record.occurred_at)}، جریمه‌ای به مبلغ {price(record.amount)} برای شما ثبت شد. در صورت ثبت خروج معتبر، جریمه به‌صورت خودکار لغو می‌شود.\n{PANEL_URL}'
    if record.source in ('attendance_tardiness', 'attendance_leave_return'):
        digits = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')
        seconds = record.reference.removeprefix('delay_seconds:')
        duration = f'{record.minutes} دقیقه'
        if record.reference.startswith('delay_seconds:') and seconds.isascii() and seconds.isdecimal():
            duration += f' و {int(seconds) % 60} ثانیه'
        reason = 'بازگشت از مرخصی' if record.source == 'attendance_leave_return' else 'ورود'
        return f'به دلیل {duration.translate(digits)} تأخیر در {reason}، جریمه‌ای به مبلغ {price(record.amount)} برای شما ثبت شد.\n{PANEL_URL}'
    return sms_text(record.amount)

def sync_fine_alert(record,allow_issue=False,*,update_existing_only=False):
    if record.kind!='penalty':return
    if record.source=='payroll_manual':
        Notification.objects.filter(dedupe_key=f'personnel-fine:{record.pk}').delete()
        SMSOutbox.objects.filter(broadcast__request_key=uuid.uuid5(uuid.NAMESPACE_URL,f'personnel-fine:{record.pk}'),status='pending').update(status='cancelled',error='payroll_panel_only')
        return
    key=f'personnel-fine:{record.pk}'
    notice=Notification.objects.filter(dedupe_key=key).first()
    active=not record.archived_at and record.status not in ('pending','rejected') and (record.amount or 0)>0
    request_key=uuid.uuid5(uuid.NAMESPACE_URL,key)
    broadcast=PersonnelBroadcast.objects.filter(request_key=request_key).first()
    if not notice and (not active or not allow_issue):return
    state='این جریمه لغو یا بایگانی شده است.' if record.archived_at or record.status=='rejected' else 'این جریمه در حال بررسی است و فعلاً قطعی نیست.' if record.status=='pending' else 'مبلغ این جریمه صفر شده است.' if not active else 'جریمه‌ای برای حساب شما ثبت شده است.'
    reason=record.details.strip() or record.title.strip() or 'جریمه ثبت‌شده توسط مدیریت'
    body=f'{state}\nمبلغ: {price(record.amount or 0)}\nعنوان: {record.title}\nعلت و جزئیات: {reason}\nتاریخ جریمه: {jalali_string(record.occurred_at)} {record.occurred_at.astimezone(ZoneInfo('Asia/Tehran')).strftime('%H:%M')}\nشناسه پیگیری: {record.pk}'
    title='جریمه ثبت‌شده' if active else 'به‌روزرسانی وضعیت جریمه'
    if notice:
        if notice.body!=body or notice.title!=title:
            notice.body=body;notice.title=title;notice.read_at=None;notice.save(update_fields=['body','title','read_at'])
    else:
        Notification.objects.create(user=record.user,kind='fine_recorded',title=title,body=body,dedupe_key=key)
    # Payroll worksheet additions remain visible in the panel, without SMS.
    if record.source=='payroll_manual':
        if broadcast:
            SMSOutbox.objects.filter(broadcast=broadcast,status='pending').update(status='cancelled',error='payroll_panel_only')
        return
    if active:
        if update_existing_only:
            if broadcast and SMSOutbox.objects.select_for_update().filter(
                broadcast=broadcast,user=record.user,status='pending',attempts=0
            ).first():
                broadcast.body=fine_sms(record)
                broadcast.save(update_fields=['body'])
            return
        if not broadcast:
            broadcast,_=PersonnelBroadcast.objects.get_or_create(request_key=request_key,defaults={'title':'ثبت جریمه','body':fine_sms(record),'channel':'message','audience':{'purpose':'fine_recorded','fine_id':str(record.pk),'type':'users','ids':[record.user_id],'recipients':[record.user_id]},'sms':True,'created_by':record.created_by})
        phone=normalize_phone_number(record.user.username)
        row,_=SMSOutbox.objects.select_for_update(of=('self',)).get_or_create(broadcast=broadcast,user=record.user,defaults={'phone':phone or '', 'status':'pending' if phone else 'failed','error':'' if phone else 'invalid_phone'})
        if row.status=='pending' or row.status=='cancelled' and row.error=='fine_withdrawn' and not row.attempts or row.status=='failed' and row.error=='invalid_phone' and not row.attempts and phone:
            if broadcast.body!=fine_sms(record):broadcast.body=fine_sms(record);broadcast.save(update_fields=['body'])
            row.phone=phone or '';row.status='pending' if phone else 'failed';row.error='' if phone else 'invalid_phone';row.save(update_fields=['phone','status','error'])
    elif broadcast:
        SMSOutbox.objects.filter(broadcast=broadcast,status='pending').update(status='cancelled',error='fine_withdrawn')
