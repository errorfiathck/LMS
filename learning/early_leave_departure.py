"""Reconcile departures before an approved, already-submitted leave begins."""
from datetime import datetime
from .attendance_penalties import TZ
from .personnel_models import PersonnelRecord

SOURCE='attendance_early_leave_departure'
RATE=4600

def issue(day,user,scans,eligible_ids,policy,*,apply=True):
    from .attendance_report import daily_row
    row=daily_row([(e,e.effective_at.astimezone(TZ)) for e in scans],user,policy)
    due=created=0
    for event in row['events'] if row else []:
        seconds=event.get('early_departure_seconds',0)
        minutes=seconds//60
        if event['id'] not in eligible_ids or minutes<1:continue
        due+=1
        if apply:
            record,new=PersonnelRecord.objects.get_or_create(source=SOURCE,external_id=f'{user.pk}:{event["id"]}:{day}',defaults={
                'user':user,'kind':'penalty','title':'جریمه خروج پیش از شروع مرخصی',
                'occurred_at':datetime.fromisoformat(event['time']),'minutes':minutes,'amount_minor':minutes*RATE*100,
                'reference':f'early_seconds:{seconds}',
                'details':f'خروج {minutes} دقیقه و {seconds%60} ثانیه پیش از شروع مرخصی تأییدشده؛ نرخ هر دقیقه {RATE} تومان. شناسه مرخصی: {event["leave_id"]}'})
            if new:
                from .models import AuditLog
                AuditLog.objects.create(action='early_leave_departure_fine_issued',object_type='PersonnelRecord',object_id=str(record.pk),metadata={'scan_id':event['id'],'leave_id':event['leave_id'],'seconds':seconds,'rate_tomans':RATE})
            if not new:
                from .fine_notifications import sync_fine_alert
                sync_fine_alert(record,allow_issue=True)
            created+=new
    return due,created
