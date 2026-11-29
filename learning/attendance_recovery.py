"""Audited, asynchronous device-history recovery with immutable native identities."""
import json
import logging
import shutil
import sqlite3
import time
from contextlib import closing
from datetime import date, datetime, timedelta, timezone as utc_timezone
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

from django.conf import settings
from django.db import transaction, IntegrityError
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from .attendance import BatchSerializer, normalize_vendor
from .attendance_penalties import TZ, timely_receipt
from .models import AttendanceRecovery, ClockEvent, ClockIdentity, AuditLog
from .personnel import require, audit

ACTIVE = ['queued', 'fetching', 'applying']
MAX_RECORDS = 20000


class RecoveryError(Exception):
    pass


def serialize(job):
    return {key:getattr(job,key) for key in ('id','day','serial','state','scanned','restored',
        'corrected','existing','unmapped','message','created_at','started_at','finished_at')}


def devices():
    serials = settings.ATTENDANCE_NATIVE_UTC_SERIALS
    return sorted(set(ClockIdentity.objects.filter(source='zamanpardaz',serial_number__in=serials)
        .values_list('serial_number',flat=True)))


@api_view(['GET','POST'])
@permission_classes([IsAdminUser])
def recovery(request):
    require(request,'attendance',request.method=='POST')
    supported = devices()
    configured = bool(settings.ATTENDANCE_RECOVERY_URL and supported)
    if request.method=='POST':
        class Input(serializers.Serializer):
            id=serializers.UUIDField()
            day=serializers.DateField()
            serial=serializers.CharField(max_length=80)
        form=Input(data=request.data);form.is_valid(raise_exception=True);v=form.validated_data
        if not configured:raise serializers.ValidationError('اتصال بازیابی دستگاه روی سرور پیکربندی نشده است.')
        if v['serial'] not in supported:raise serializers.ValidationError('این دستگاه برای بازیابی زمان‌های تاریخی تأیید نشده است.')
        if v['day']<date.fromisoformat(settings.ATTENDANCE_RECOVERY_EARLIEST_DAY) or v['day']>timezone.now().astimezone(TZ).date():
            raise serializers.ValidationError('تاریخ را از شروع دوره تأییدشده بازیابی تا امروز انتخاب کنید.')
        with transaction.atomic():
            old=AttendanceRecovery.objects.filter(pk=v['id']).first()
            if old:
                if old.day!=v['day'] or old.serial!=v['serial']:
                    raise serializers.ValidationError('شناسه درخواست با اطلاعات متفاوت استفاده شده است.')
                return Response(serialize(old))
            active=AttendanceRecovery.objects.filter(active_slot=True).first()
            if active:return Response({'detail':'یک بازیابی در حال اجراست.','job':serialize(active)},status=409)
            try:
                with transaction.atomic():
                    job=AttendanceRecovery.objects.create(id=v['id'],day=v['day'],serial=v['serial'],requested_by=request.user)
            except IntegrityError:
                active=AttendanceRecovery.objects.filter(active_slot=True).first()
                if active:return Response({'detail':'یک بازیابی در حال اجراست.','job':serialize(active)},status=409)
                old=AttendanceRecovery.objects.filter(pk=v['id']).first()
                if old and old.day==v['day'] and old.serial==v['serial']:return Response(serialize(old))
                raise
            audit(request,'attendance_recovery_requested',job,{'day':str(job.day),'serial':job.serial})
        return Response(serialize(job),status=202)
    rows=AttendanceRecovery.objects.select_related('requested_by')[:8]
    return Response({'configured':configured,'devices':supported,'earliest_day':settings.ATTENDANCE_RECOVERY_EARLIEST_DAY,'results':[serialize(j) for j in rows]},
        headers={'Cache-Control':'private, no-store'})


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def fetch_history(day,serial):
    base=settings.ATTENDANCE_RECOVERY_URL.rstrip('/')
    parts=urlsplit(base)
    if parts.scheme not in ('http','https') or parts.username or parts.password or parts.query or parts.fragment:
        raise RecoveryError('نشانی سرویس دستگاه روی سرور معتبر نیست.')
    opener=build_opener(NoRedirect())
    deadline=time.monotonic()+120
    def request(path,data=None,method=None,content='application/json'):
        remaining=deadline-time.monotonic()
        if remaining<=0:raise RecoveryError('پاسخ دستگاه کامل دریافت نشد. اتصال را بررسی و دوباره تلاش کنید.')
        if data is not None and not isinstance(data,bytes):data=json.dumps(data).encode()
        with opener.open(Request(base+path,data=data,method=method,headers={'Content-Type':content}),
                timeout=min(30,remaining)) as response:
            body=response.read(8_000_001)
        if len(body)>8_000_000:raise RecoveryError('حجم پاسخ دستگاه بیشتر از حد مجاز است.')
        return body
    token=None
    try:
        negotiation=json.loads(request('/salam/negotiate?negotiateVersion=1',b'',method='POST'))
        token=negotiation['connectionToken'];poll='/salam?'+urlencode({'id':token})
        request(poll)
        request(poll,b'{"protocol":"json","version":1}\x1e',method='POST',content='application/octet-stream')
        handshake=request(poll).decode().split('\x1e')
        if not any(json.loads(part)=={} for part in handshake if part):raise RecoveryError('اتصال به سرویس دستگاه برقرار نشد.')
        # The installed SDK truncates from/to to dates in the device's UTC clock.
        # Include both adjoining UTC dates, then filter exactly by Tehran day.
        request('/Api/V1/Command/SendGetAllLog',{'serialNumber':serial,'methodName':'GetAllLog',
            'data':{'stn':True,'from':str(day-timedelta(days=1))+'T00:00:00',
                    'to':str(day+timedelta(days=1))+'T00:00:00'}},method='POST')
        pages={};expected=None
        while time.monotonic()<deadline:
            raw=request(poll)
            for part in raw.decode().split('\x1e'):
                if not part:continue
                msg=json.loads(part)
                if msg.get('type')!=1 or msg.get('target')!='ReceiveGetAllLogVm':continue
                for arg in msg.get('arguments',[]):
                    if not isinstance(arg,list):continue
                    for batch in arg:
                        if batch.get('sn')!=serial or batch.get('ret')!='getalllog':continue
                        if batch.get('result') is not True:raise RecoveryError('دستگاه درخواست دریافت سوابق را نپذیرفت. دوباره تلاش کنید.')
                        count,first,last=(batch.get(k) for k in ('count','from','to'))
                        if not all(type(v) is int for v in (count,first,last)) or not 0<=first<=last<=count<=MAX_RECORDS:
                            raise RecoveryError('شماره صفحات پاسخ دستگاه معتبر نیست؛ هیچ رکوردی تغییر نکرد.')
                        if expected is not None and expected!=count:raise RecoveryError('سوابق دستگاه حین دریافت تغییر کرد. دوباره تلاش کنید.')
                        expected=count
                        records=batch.get('record') or []
                        if isinstance(records,str):records=json.loads(records)
                        if not isinstance(records,list) or len(records)!=last-first:
                            raise RecoveryError('بخشی از پاسخ دستگاه ناقص است. دوباره تلاش کنید.')
                        clean=[{k:r.get(k) for k in ('enrollid','time','mode','inout','event')} for r in records]
                        if (first,last) in pages and pages[first,last]!=clean:
                            raise RecoveryError('پاسخ تکراری دستگاه با اطلاعات متفاوت دریافت شد.')
                        pages[first,last]=clean
            if expected is not None:
                cursor=0;ordered=[]
                for (first,last),records in sorted(pages.items()):
                    if first!=cursor:break
                    cursor=last;ordered.extend(records)
                else:
                    if cursor==expected:return ordered
        raise RecoveryError('دریافت سوابق کامل نشد. اتصال دستگاه را بررسی کنید.')
    finally:
        if token:
            try:
                req=Request(base+'/salam?'+urlencode({'id':token}),method='DELETE')
                opener.open(req,timeout=3).close()
            except Exception:pass


def backup_database(job):
    db=settings.DATABASES['default']
    if db['ENGINE']!='django.db.backends.sqlite3':return
    source=Path(db['NAME']);folder=Path(settings.ATTENDANCE_RECOVERY_BACKUP_DIR)
    folder.mkdir(parents=True,exist_ok=True)
    reserve=1024**3
    if shutil.disk_usage(folder).free<source.stat().st_size+reserve:
        raise RecoveryError('فضای آزاد سرور برای پشتیبان‌گیری امن کافی نیست. هیچ داده‌ای تغییر نکرد.')
    target=folder/f'attendance-recovery-{job.pk}.sqlite3'
    partial=target.with_suffix('.partial')
    def progress(*args):
        if shutil.disk_usage(folder).free<reserve:raise RecoveryError('پشتیبان‌گیری به دلیل کمبود فضای سرور متوقف شد.')
    try:
        with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True)) as live:
            with closing(sqlite3.connect(partial)) as copy:
                live.backup(copy,pages=256,progress=progress,sleep=.05)
                if copy.execute('PRAGMA integrity_check').fetchall()!=[('ok',)]:raise RecoveryError('پشتیبان پایگاه داده تأیید نشد.')
        partial.replace(target)
    finally:partial.unlink(missing_ok=True)


def prepare_records(job,records):
    unique={};now=timezone.now()
    for raw in records:
        try:
            stamp=datetime.strptime(raw['time'],'%Y-%m-%d %H:%M:%S').replace(tzinfo=utc_timezone.utc)
        except (ValueError,TypeError,KeyError):raise RecoveryError('قالب زمان یکی از رکوردهای دستگاه معتبر نیست.')
        if stamp>now+timedelta(minutes=1):raise RecoveryError('ساعت دستگاه جلوتر از زمان رسمی است. ابتدا ساعت آن بررسی شود.')
        if stamp.astimezone(TZ).date()!=job.day:continue
        form=BatchSerializer(data=normalize_vendor({'cmd':'sendlog','sn':job.serial,'count':1,'record':[raw]}))
        if not form.is_valid():raise RecoveryError('اطلاعات یکی از رکوردهای دستگاه معتبر نیست؛ هیچ رکوردی تغییر نکرد.')
        row=form.validated_data['records'][0]
        unique[row['external_id']]=(row,stamp)
    return list(unique.values())



def should_correct(event,stamp):
    old=event.attendance_at
    candidate=(old is not None and abs((old-event.received_at).total_seconds())<1
        and not timely_receipt(event,event.received_at) and stamp<=event.received_at and old!=stamp)
    if not candidate:return False
    from .personnel_models import PersonnelRecord
    reviewed=AuditLog.objects.filter(object_type__in=['ClockEvent','learning.ClockEvent'],
        object_id=str(event.pk),action__in=['attendance_fine_receipt_reviewed',
            'attendance_replay_timestamp_recovered','attendance_vendor_record_recovered',
            'attendance_history_restored']).exists()
    used_for_fine=PersonnelRecord.objects.filter(user_id=event.user_id,
        source='attendance_tardiness',occurred_at=old).exists() if event.user_id else False
    return not (reviewed or used_for_fine)


def needs_backup(job,records):
    for row,stamp in records:
        event=ClockEvent.objects.filter(source='zamanpardaz',serial_number=job.serial,external_id=row['external_id']).first()
        if event is None or should_correct(event,stamp):return True
        if not event.user_id and ClockIdentity.objects.filter(source='zamanpardaz',serial_number=job.serial,enrollid=row['enrollid']).exists():return True
    return False


def apply_records(job,records,backup_ready=True):
    with transaction.atomic():
        locked=AttendanceRecovery.objects.select_for_update().get(pk=job.pk)
        if locked.state!='applying':raise RecoveryError('وضعیت درخواست تغییر کرده است.')
        counts=dict(scanned=len(records),restored=0,corrected=0,existing=0,unmapped=0)
        for row,stamp in records:
            mapping=ClockIdentity.objects.filter(source='zamanpardaz',serial_number=job.serial,enrollid=row['enrollid']).first()
            uid=mapping.user_id if mapping else None
            event,new=ClockEvent.objects.get_or_create(source='zamanpardaz',serial_number=job.serial,
                external_id=row['external_id'],defaults={k:v for k,v in row.items() if k not in ('serial_number','external_id')}|{'user_id':uid,'attendance_at':stamp})
            for key in ('enrollid','time','mode','inout','event'):
                if getattr(event,key)!=row[key]:raise RecoveryError('یک رکورد با شناسه یکسان و اطلاعات متفاوت وجود دارد. بازیابی لغو شد.')
            counts['restored' if new else 'existing']+=1
            old=event.attendance_at
            # Only correct demonstrably queued uploads that still use their receipt
            # as occurrence. Preserve live receipts and earlier reviewed recoveries.
            correction=not new and should_correct(event,stamp)
            if (new or correction or (not event.user_id and uid)) and not backup_ready:
                raise RecoveryError('سوابق هم‌زمان تغییر کرد. برای پشتیبان‌گیری و بازیابی امن دوباره تلاش کنید.')
            if correction:
                event.attendance_at=stamp;event.save(update_fields=['attendance_at']);counts['corrected']+=1;counts['existing']-=1
            linked=not event.user_id and bool(uid)
            if linked:
                event.user_id=uid;event.save(update_fields=['user_id'])
            if not event.user_id:counts['unmapped']+=1
            if new or correction or linked:
                AuditLog.objects.create(actor=job.requested_by,action='attendance_history_restored',
                    object_type='ClockEvent',object_id=str(event.pk),metadata={'recovery_id':str(job.pk),
                        'old_attendance_at':old.isoformat() if old else None,'attendance_at':stamp.isoformat(),
                        'native_time':row['time'].isoformat(),'created':new,'linked_user':linked,'serial':job.serial})
        locked.state='succeeded';locked.active_slot=None;locked.finished_at=timezone.now()
        for k,v in counts.items():setattr(locked,k,v)
        locked.message='بازیابی کامل شد.' if records else 'برای این روز رکوردی در حافظه دستگاه پیدا نشد.'
        locked.save()
        AuditLog.objects.create(actor=job.requested_by,action='attendance_recovery_completed',
            object_type='AttendanceRecovery',object_id=str(job.pk),metadata=counts|{'day':str(job.day),'serial':job.serial})


def process_next():
    # A crash cannot leave the button locked forever. Never retry ambiguous jobs
    # automatically; a fresh request is safe because event identities are stable.
    AttendanceRecovery.objects.filter(active_slot=True,created_at__lt=timezone.now()-timedelta(minutes=10)).update(
        state='failed',active_slot=None,finished_at=timezone.now(),message='اجرای قبلی متوقف شد؛ می‌توانید دوباره تلاش کنید.')
    with transaction.atomic():
        job=AttendanceRecovery.objects.select_for_update().filter(state='queued',active_slot=True).first()
        if not job:return False
        job.state='fetching';job.started_at=timezone.now();job.save(update_fields=['state','started_at'])
    try:
        if job.serial not in settings.ATTENDANCE_NATIVE_UTC_SERIALS:raise RecoveryError('منطقه زمانی این دستگاه برای بازیابی تأیید نشده است.')
        records=prepare_records(job,fetch_history(job.day,job.serial))
        backup_ready=needs_backup(job,records)
        if backup_ready:backup_database(job)
        AttendanceRecovery.objects.filter(pk=job.pk,state='fetching').update(state='applying')
        apply_records(job,records,backup_ready=backup_ready)
    except Exception as exc:
        message=str(exc) if isinstance(exc,RecoveryError) else 'ارتباط با دستگاه یا سرویس بازیابی ناموفق بود. اتصال را بررسی و دوباره تلاش کنید.'
        logging.getLogger(__name__).error('attendance_recovery_failed id=%s type=%s',job.pk,type(exc).__name__)
        AttendanceRecovery.objects.filter(pk=job.pk).exclude(state='succeeded').update(state='failed',
            active_slot=None,finished_at=timezone.now(),message=message)
    return True
