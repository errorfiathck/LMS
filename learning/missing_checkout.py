"""Idempotent missing-checkout fines and audited withdrawal on a valid late exit."""
import uuid
from datetime import date,datetime,timedelta
from django.db import transaction
from django.utils import timezone
from django.contrib.auth import get_user_model
from .attendance_penalties import TZ,day_events
from .attendance_report import daily_row
from .models import ClockIdentity,AuditLog,Notification
from .personnel_models import PersonnelRecord,PersonnelBroadcast,SMSOutbox
from .fine_notifications import price,PANEL_URL
from .phones import normalize_phone_number
from .iranian_dates import jalali_string

SOURCE='attendance_missing_checkout'


def withdraw(record,reason,stamp=None):
    if record.status=='rejected' or record.archived_at:return False
    record.status='rejected';record.details+='\nلغو خودکار: '+reason;record.save(update_fields=['status','details','updated_at'])
    key=f'missing-checkout-withdrawn:{record.pk}'
    body=f'جریمه عدم ثبت خروج به مبلغ {price(record.amount)} مربوط به {jalali_string(record.occurred_at)} لغو شد. علت: {reason}\n{PANEL_URL}'
    Notification.objects.get_or_create(dedupe_key=key,defaults={'user':record.user,'kind':'fine_recorded','title':'لغو جریمه عدم ثبت خروج','body':body})
    broadcast,_=PersonnelBroadcast.objects.get_or_create(request_key=uuid.uuid5(uuid.NAMESPACE_URL,key),defaults={
        'title':'لغو جریمه عدم ثبت خروج','body':body,'channel':'message','sms':True,
        'audience':{'purpose':'missing_checkout_withdrawn','fine_id':str(record.pk),'type':'users','ids':[record.user_id],'recipients':[record.user_id]}})
    phone=normalize_phone_number(record.user.username)
    SMSOutbox.objects.get_or_create(broadcast=broadcast,user=record.user,defaults={'phone':phone or '', 'status':'pending' if phone else 'failed','error':'' if phone else 'invalid_phone'})
    AuditLog.objects.create(action='missing_checkout_fine_withdrawn',object_type='PersonnelRecord',object_id=str(record.pk),metadata={'reason':reason,'exit':stamp.isoformat() if stamp else None})
    return True


def reconcile(now=None, *, withdrawals_only=False, user_id=None):
    now=(now or timezone.now()).astimezone(TZ)
    issued=cancelled=0
    with transaction.atomic():
        from .leave_requests import locked_policy
        from .attendance_holidays import is_holiday
        from .attendance_suspension import suspended_user_ids
        policy=locked_policy()
        exempt=set(policy.tardiness_exempt_users.values_list('pk',flat=True))|set(policy.absence_exempt_users.values_list('pk',flat=True))|set(policy.checkout_exempt_users.values_list('pk',flat=True))
        # Keep checking all outstanding fines, even after policy changes or midnight.
        active_query=PersonnelRecord.objects.select_for_update().filter(source=SOURCE,status='active',archived_at__isnull=True)
        if user_id is not None:active_query=active_query.filter(user_id=user_id)
        active=list(active_query.select_related('user'))
        start=policy.checkout_effective_date
        days={r.occurred_at.astimezone(TZ).date() for r in active}
        if not withdrawals_only and policy.checkout_enabled and start and now.date()>=start:
            # Current day and yesterday recover from service restarts; never mass-fine old history.
            days.update(d for d in [now.date()-timedelta(days=1),now.date()] if d>=start)
        mappings={(m.source,m.serial_number,m.enrollid):m.user_id for m in ClockIdentity.objects.all()}
        for day in sorted(days):
            deadline=datetime.combine(day,policy.checkout_deadline,TZ)
            if now<deadline and not any(r.occurred_at.astimezone(TZ).date()==day for r in active):continue
            groups={}
            for event in day_events(day).filter(effective_at__lte=now):
                uid=event.user_id or mappings.get((event.source,event.serial_number,event.enrollid))
                if uid:groups.setdefault(uid,[]).append((event,event.effective_at.astimezone(TZ)))
            suspended=suspended_user_ids(day);holiday=is_holiday(day)
            users={u.pk:u for u in get_user_model().objects.filter(pk__in=set(groups)|{r.user_id for r in active if r.occurred_at.astimezone(TZ).date()==day})}
            for uid,user in users.items():
                row=daily_row(groups.get(uid,[]),user,policy)
                existing=next((r for r in active if r.user_id==uid and r.occurred_at.astimezone(TZ).date()==day),None)
                excluded=uid in exempt or uid in suspended or holiday
                if existing:
                    if row and row['status']=='closed' and row['exit']:
                        stamp=datetime.fromisoformat(row['exit'])
                        cancelled+=withdraw(existing,'خروج معتبر شما در ساعت '+stamp.strftime('%H:%M:%S')+' ثبت شد.',stamp)
                    elif excluded:cancelled+=withdraw(existing,'معافیت از جریمه حضور و غیاب برای این روز اعمال شد.')
                    continue
                if (withdrawals_only or now<deadline or not policy.checkout_enabled or not start or day<start or excluded or not user.is_active
                        or not policy.checkout_penalty_tomans or not row or row['status']!='open'):continue
                # A session opened after the cutoff cannot prove a missed checkout at the cutoff.
                last_entry=next((datetime.fromisoformat(e['time']) for e in reversed(row['events']) if e['kind']=='entry'),None)
                if not last_entry or last_entry>deadline:continue
                record,new=PersonnelRecord.objects.get_or_create(source=SOURCE,external_id=f'{uid}:{day}',defaults={
                    'user':user,'kind':'penalty','title':'جریمه عدم ثبت خروج', 'occurred_at':deadline,
                    'amount_minor':policy.checkout_penalty_tomans*100,'reference':'checkout_deadline:'+policy.checkout_deadline.strftime('%H:%M'),
                    'details':'تا ساعت '+policy.checkout_deadline.strftime('%H:%M')+' خروج معتبر برای حضور این روز ثبت نشده است.'})
                if new:
                    issued+=1
                    AuditLog.objects.create(action='missing_checkout_fine_issued',object_type='PersonnelRecord',object_id=str(record.pk),metadata={'day':str(day),'deadline':deadline.isoformat(),'amount_tomans':policy.checkout_penalty_tomans})
    return issued,cancelled
