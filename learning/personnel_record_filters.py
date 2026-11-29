"""Validated Tehran-calendar filters shared by paginated personnel records."""
from datetime import timedelta
from rest_framework.exceptions import ValidationError
from .iranian_dates import parse_jalali

def filter_records(rows,params):
    month=params.get('jalali_month','').strip()
    start=end=None
    if month:
        from .payroll import bounds
        _,start,end=bounds(month)
    date_from=params.get('date_from','').strip();date_to=params.get('date_to','').strip()
    if month and (date_from or date_to):raise ValidationError('ماه یا بازه تاریخ را انتخاب کنید، نه هر دو.')
    if date_from:start=parse_jalali(date_from).replace(hour=0)
    if date_to:end=parse_jalali(date_to).replace(hour=0)+timedelta(days=1)
    if start and end and start>=end:raise ValidationError('تاریخ پایان باید پس از تاریخ شروع باشد.')
    if start:rows=rows.filter(occurred_at__gte=start)
    if end:rows=rows.filter(occurred_at__lt=end)
    status=params.get('record_status','')
    if status:
        if status not in ['active','closed','pending','approved','rejected']:raise ValidationError('وضعیت سابقه معتبر نیست.')
        rows=rows.filter(status=status)
    source=params.get('record_source','')
    if source:
        if source=='manual':rows=rows.filter(source__in=['','payroll_manual','member_bulk_penalty'])
        elif source=='automatic':rows=rows.exclude(source__in=['','payroll_manual','member_bulk_penalty'])
        else:raise ValidationError('منبع سابقه معتبر نیست.')
    return rows
