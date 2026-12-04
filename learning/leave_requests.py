"""Leave allowance, employee requests and attendance-scoped decisions."""
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Sum, F, Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated, IsAdminUser
from rest_framework.response import Response

from .attendance_penalties import TZ
from .attendance_report import current_policy
from .iranian_dates import jalali_string, parse_jalali
from .personnel import require, audit
from .personnel_models import PersonnelRecord as Record

SOURCE = 'employee_leave'
SOS_NOTE = 'تأیید اضطراری SOS'

def sos_balance(user,day,policy):
    from .models import AuditLog
    start,end=month_bounds(day)
    used=AuditLog.objects.filter(action='leave_sos_used',metadata__user_id=user.pk,metadata__month=str(start)).count()
    return {'limit':policy.leave_sos_monthly_limit,'used':used,'remaining':max(0,policy.leave_sos_monthly_limit-used)}

AUTO_NOTE = 'تأیید خودکار طبق ظرفیت روزانه مرخصی'

def locked_policy():
    from .models import AttendancePolicy
    # Acquire a database write lock before reading capacity. This serializes
    # competing submissions on SQLite as well as row-locking databases.
    AttendancePolicy.objects.filter(pk=1).update(leave_auto_daily_limit=F('leave_auto_daily_limit'))
    AttendancePolicy.objects.get_or_create(pk=1)
    return AttendancePolicy.objects.select_for_update().get(pk=1)

def auto_capacity_available(policy, user_id, day):
    start = datetime.combine(day, time.min, TZ)
    approved = set(Record.objects.filter(
        kind='leave', source=SOURCE, status='approved', reference=AUTO_NOTE,
        archived_at__isnull=True, occurred_at__lt=start+timedelta(days=1),
        ended_at__gt=start,
    ).values_list('user_id', flat=True))
    return user_id in approved or len(approved) < policy.leave_auto_daily_limit


def validate_approval(policy, user, start, end, minutes, exclude=None):
    from .leave_access import eligibility
    from rest_framework.exceptions import PermissionDenied
    access = eligibility(user, policy, minutes)
    if not access['allowed']:
        raise PermissionDenied(' '.join(access['reasons']))
    from .leave_rules import request_rules
    rules = request_rules(user,start,end)
    if rules['blocked']:
        raise PermissionDenied('ثبت مرخصی در این بازه مجاز نیست: '+'، '.join(rules['blocked']))
    day = start.astimezone(TZ).date()
    from .leave_policy import capacity
    if not capacity(policy,user.pk,day,exclude):
        raise serializers.ValidationError('ظرفیت مرخصی روزانه تیم تکمیل شده است.')
    lo, hi = month_bounds(day)
    others = Record.objects.filter(user=user, kind='leave', status='approved',
        archived_at__isnull=True).exclude(pk=exclude)
    if others.filter(occurred_at__lt=end, ended_at__gt=start).exists():
        raise serializers.ValidationError('این بازه با مرخصی تأییدشده دیگری تداخل دارد.')
    used = used_leave_minutes(others.filter(occurred_at__gte=lo, occurred_at__lt=hi).select_related('user'))
    if used + minutes > __import__('learning.leave_policy',fromlist=['options']).options(policy)['monthly_minutes']:
        raise serializers.ValidationError('تأیید این درخواست از سهمیه تنظیم‌شده ماه عبور می‌کند.')


LIMIT = 1200


def month_bounds(day):
    solar = jalali_string(datetime.combine(day, time(12), TZ))
    year, month = map(int, solar.split('/')[:2])
    start = parse_jalali(f'{year}/{month}/1').replace(hour=0)
    next_month = parse_jalali(f'{year + (month == 12)}/{1 if month == 12 else month + 1}/1').replace(hour=0)
    return start, next_month


from .leave_state import CANCELLED_APPROVED,CANCELLED_PENDING,cancellation_note


def is_cancelled(record):
    return record.status == 'closed' and record.reference.startswith((CANCELLED_APPROVED,CANCELLED_PENDING))


def used_leave_minutes(rows, reports=None):
    """Credit early returns and confirmed in-office time without treating missing data as proof."""
    from .attendance_penalties import day_events
    from .attendance_report import daily_row
    from .models import ClockIdentity
    reports = {} if reports is None else reports
    total = 0
    now=timezone.now()
    for row in rows:
        if not row.ended_at or row.ended_at<=row.occurred_at or row.occurred_at>now:
            total+=row.minutes
            continue
        key = (row.user_id, row.occurred_at.astimezone(TZ).date())
        if key not in reports:
            links = Q(user_id=row.user_id)
            for mapping in ClockIdentity.objects.filter(user_id=row.user_id):
                links |= Q(user__isnull=True, source=mapping.source, serial_number=mapping.serial_number, enrollid=mapping.enrollid)
            scans = list(day_events(key[1]).filter(links,effective_at__lte=now))
            report = daily_row([(event,event.effective_at.astimezone(TZ)) for event in scans], row.user, current_policy())
            reports[key] = report['events'] if report else []
        events=reports[key]
        entries=[datetime.fromisoformat(e['time']) for e in events if e['kind']=='entry']
        returned = next((stamp for stamp in entries if row.occurred_at <= stamp < row.ended_at), None)
        credit = min(row.minutes, int((row.ended_at-returned).total_seconds() // 60)) if returned else 0
        # Require a real, valid checkout to confirm continuous presence. An open
        # session alone could be a missing punch or a device outage.
        if row.ended_at<=now:
            entry=None;present=0
            for event in events:
                stamp=datetime.fromisoformat(event['time'])
                if event['kind']=='entry':entry=stamp
                elif event['kind']=='exit' and entry is not None:
                    present+=max(0,int((min(stamp,row.ended_at)-max(entry,row.occurred_at)).total_seconds()))
                    entry=None
            credit=max(credit,min(row.minutes,present//60))
        total += max(0,row.minutes-credit)
    return total


def allowance(user, day):
    start, end = month_bounds(day)
    rows = Record.objects.filter(user=user, kind='leave', archived_at__isnull=True,
        status__in=['pending', 'approved'], occurred_at__gte=start, occurred_at__lt=end)
    approved_rows = rows.filter(status='approved').select_related('user')
    planned = approved_rows.aggregate(total=Sum('minutes'))['total'] or 0
    approved = used_leave_minutes(approved_rows)
    pending = rows.filter(status='pending').aggregate(total=Sum('minutes'))['total'] or 0
    from .leave_policy import options
    limit=options(current_policy())['monthly_minutes']
    return {'limit_minutes': limit, 'used_minutes': approved, 'pending_minutes': pending,
            'remaining_minutes': max(0, limit-approved-pending), 'credited_minutes': planned-approved}


def serialize(record, usage_cache=None):
    used=used_leave_minutes([record],usage_cache) if record.status=='approved' else 0
    return {'id':str(record.pk), 'user_id':record.user_id, 'name':record.user.get_full_name() or record.user.username,
            'day':record.occurred_at.astimezone(TZ).date(), 'minutes':record.minutes, 'start':record.occurred_at,
            'end':record.ended_at, 'status':'cancelled' if is_cancelled(record) else record.status,
            'used_minutes':used,
            'credited_minutes':max(0,record.minutes-used) if record.status=='approved' else record.minutes if is_cancelled(record) else 0, 'reason':record.details, 'created_at':record.created_at,
            'decision':cancellation_note(record.reference), 'reviewed_at':record.updated_at}


class LeaveInput(serializers.Serializer):
    sos = serializers.BooleanField(default=False)
    accept_sos_fee = serializers.BooleanField(default=False)
    day = serializers.DateField()
    start_time = serializers.TimeField(input_formats=['%H:%M'], required=False)
    end_time = serializers.TimeField(input_formats=['%H:%M'], required=False)
    minutes = serializers.IntegerField(min_value=1, max_value=480, required=False)
    hours = serializers.DecimalField(max_digits=4, decimal_places=2, min_value=Decimal('.25'), max_value=8, required=False)
    reason = serializers.CharField(max_length=2000, allow_blank=True, default='')

    def validate(self, values):
        if values['day'] < timezone.now().astimezone(TZ).date():
            raise serializers.ValidationError('تاریخ مرخصی نمی‌تواند در گذشته باشد.')
        if 'start_time' in values or 'end_time' in values:
            if not {'start_time', 'end_time'} <= values.keys() or {'minutes', 'hours'} & values.keys():
                raise serializers.ValidationError('زمان شروع و پایان را با هم وارد کنید.')
            start = datetime.combine(values['day'], values['start_time'])
            end = datetime.combine(values['day'], values['end_time'])
            minutes = int((end-start).total_seconds() // 60)
            if not 1 <= minutes <= 480:
                raise serializers.ValidationError('مدت مرخصی باید بین ۱ دقیقه و ۸ ساعت باشد.')
            return {**values, 'minutes':minutes}
        if ('minutes' in values) == ('hours' in values):
            raise serializers.ValidationError('مدت مرخصی را فقط به دقیقه یا ساعت مشخص کنید.')
        if 'hours' in values:
            if values['hours'] * 60 % 15:
                raise serializers.ValidationError('مدت ساعتی مرخصی را در بازه‌های ۱۵ دقیقه‌ای انتخاب کنید یا مدت دقیق را به دقیقه بفرستید.')
            values['minutes'] = int(values.pop('hours') * 60)
        return values


@api_view(['GET','POST'])
@permission_classes([IsAuthenticated])
def employee_requests(request):
    today = timezone.now().astimezone(TZ).date()
    if request.method == 'POST':
        form = LeaveInput(data=request.data)
        form.is_valid(raise_exception=True)
        values = form.validated_data
        with transaction.atomic():
            policy = locked_policy()
            user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
            from .leave_access import eligibility
            access = eligibility(user, policy, values['minutes'],sos=values['sos'])
            if not access['allowed']:
                return Response({'detail':' '.join(access['reasons']),'eligibility':access},status=403)
            from .leave_policy import options,capacity
            config=options(policy)
            minutes = values['minutes']
            if minutes > allowance(user, values['day'])['remaining_minutes'] and not (values['sos'] and config['sos_exceed_allowance']):
                raise serializers.ValidationError('سهمیه مرخصی این ماه تکمیل شده یا برای درخواست‌های در انتظار رزرو شده است.')
            from .attendance_schedule import hours
            shift = datetime.combine(values['day'], hours(policy,values['day'])[0], TZ)
            start = datetime.combine(values['day'], values['start_time'], TZ) if 'start_time' in values else shift
            end = start + timedelta(minutes=minutes)
            if start < shift or end > datetime.combine(values['day'],hours(policy,values['day'])[1],TZ):
                raise serializers.ValidationError('بازه مرخصی باید در شیفت ۸ ساعته باشد.')
            from .leave_rules import request_rules
            rules = request_rules(user,start,end)
            if rules['blocked']:
                raise serializers.ValidationError('ثبت مرخصی در این بازه مجاز نیست: '+'، '.join(rules['blocked']))
            if Record.objects.filter(user=user, kind='leave', archived_at__isnull=True,
                    status__in=['pending','approved'], occurred_at__lt=end, ended_at__gt=start).exists():
                raise serializers.ValidationError('برای این بازه قبلاً درخواست مرخصی ثبت شده است.')
            if values['sos'] and (rules['manual'] or access['requires_manager']):
                raise serializers.ValidationError('این درخواست نیازمند بررسی مدیر است و امکان SOS ندارد.')
            if values['sos'] and not sos_balance(user,values['day'],policy)['remaining']:
                raise serializers.ValidationError('اعتبار SOS این ماه تمام شده است.')
            if not (values['sos'] and config['sos_exempt_capacity']) and not capacity(policy,user.pk,values['day']):
                raise serializers.ValidationError('ظرفیت مرخصی روزانه تیم شما تکمیل شده است.')
            fee=0
            if values['sos']:
                used=sos_balance(user,values['day'],policy)['used']
                fee=config['sos_repeat_fee_rials'] if used else config['sos_first_fee_rials'] if allowance(user,values['day'])['remaining_minutes']==0 else 0
                if fee and not values['accept_sos_fee']:
                    return Response({'detail':f'این مرخصی اضطراری با کسر {fee:,} ریال ثبت می‌شود. تأیید هزینه الزامی است.'},status=400)
            automatic = values['sos'] or not rules['manual'] and not access['requires_manager'] and policy.leave_auto_approve and auto_capacity_available(policy, user.pk, values['day'])
            record = Record.objects.create(user=user, kind='leave', title='درخواست مرخصی ساعتی',
                occurred_at=start, ended_at=end, minutes=minutes, status='approved' if automatic else 'pending',
                reference=SOS_NOTE if values['sos'] else AUTO_NOTE if automatic else '', source=SOURCE, details=values['reason'])
            if automatic:
                apply_approval_effects(record)
                from .leave_notifications import notify_leave_decision
                notify_leave_decision(record)
                audit(request, 'leave_auto_approved', record, {'daily_limit':policy.leave_auto_daily_limit})
            if not automatic:
                from .leave_notifications import notify_leave_review
                notify_leave_review(record, policy)
            if fee:
                penalty=Record.objects.create(user=user,kind='penalty',title='کسر حقوق مرخصی اضطراری SOS',occurred_at=start,amount_minor=fee*10,status='approved',source='leave_sos',reference=str(record.pk),details='هزینه SOS با تأیید کارمند؛ طبق سیاست زمان ثبت درخواست')
                audit(request,'leave_sos_fee_recorded',penalty,{'leave_id':str(record.pk),'amount_rials':fee})
            if values['sos']:
                audit(request,'leave_sos_used',record,{'user_id':user.pk,'month':str(month_bounds(values['day'])[0])})
            audit(request, 'leave_requested', record, {'minutes':minutes})
        return Response(serialize(record), status=201)
    return Response(employee_panel(request.user, request.query_params), headers={'Cache-Control':'private, no-store'})


def employee_panel(user, params):
    today = timezone.now().astimezone(TZ).date()
    class Day(serializers.Serializer):
        day = serializers.DateField(required=False)
    query = Day(data=params)
    query.is_valid(raise_exception=True)
    day = query.validated_data.get('day', today)
    rows = Record.objects.filter(user=user, kind='leave', archived_at__isnull=True).select_related('user')
    from .leave_access import eligibility
    usage_cache={}
    from .leave_policy import options
    return {'leave_options':options(current_policy()),'sos_eligibility':eligibility(user,current_policy(),sos=True),'sos':sos_balance(user,day,current_policy()),'eligibility':eligibility(user,current_policy()),'allowance':allowance(user, day), 'start_time':current_policy().start_time.strftime('%H:%M'),
                     'results':[serialize(row,usage_cache) for row in rows[:100]]}


@api_view(['GET','PUT'])
@permission_classes([IsAdminUser])
def management(request):
    require(request, 'attendance', request.method == 'PUT')
    if request.method == 'PUT':
        class Decision(serializers.Serializer):
            id = serializers.UUIDField()
            status = serializers.ChoiceField(choices=['approved','rejected','cancelled'])
            note = serializers.CharField(max_length=200, allow_blank=True, default='')

            def validate_note(self, value):
                if value == AUTO_NOTE:
                    raise serializers.ValidationError('این متن برای تأیید خودکار رزرو شده است.')
                return value
        form = Decision(data=request.data)
        form.is_valid(raise_exception=True)
        values = form.validated_data
        from django.shortcuts import get_object_or_404
        with transaction.atomic():
            policy = locked_policy()
            original = get_object_or_404(Record, pk=values['id'], kind='leave', source=SOURCE, archived_at__isnull=True)
            get_user_model().objects.select_for_update().get(pk=original.user_id)
            row = Record.objects.select_for_update().select_related('user').get(pk=original.pk)
            if values['status']=='cancelled':
                if is_cancelled(row):return Response(serialize(row))
                if row.status not in ('pending','approved'):
                    raise serializers.ValidationError('فقط درخواست در انتظار یا تأییدشده قابل لغو است.')
                before=row.status
                restored=used_leave_minutes([row]) if before=='approved' else row.minutes
                row.status='closed'
                row.reference=(CANCELLED_APPROVED if before=='approved' else CANCELLED_PENDING)+timezone.now().isoformat()+'|'+values['note'][:130]
                row.save(update_fields=['status','reference','updated_at'])
                from .leave_notifications import notify_leave_decision
                notify_leave_decision(row)
                audit(request,'leave_cancelled',row,{'previous_status':before,'reason':values['note'],'restored_minutes':restored})
                return Response(serialize(row))
            if row.status != 'pending':
                if row.status == values['status']:
                    from .leave_notifications import notify_leave_decision
                    notify_leave_decision(row)
                    return Response(serialize(row))
                raise serializers.ValidationError('این درخواست قبلاً بررسی شده است.')
            if values['status'] == 'approved':
                if row.user_id == request.user.pk:
                    from rest_framework.exceptions import PermissionDenied
                    raise PermissionDenied('درخواست شما باید توسط مدیر دیگری بررسی شود.')
                validate_approval(policy, row.user, row.occurred_at, row.ended_at, row.minutes, row.pk)
            row.status = values['status']
            row.reference = values['note']
            row.save(update_fields=['status','reference','updated_at'])
            if row.status == 'approved':
                apply_approval_effects(row)
            from .leave_notifications import notify_leave_decision
            notify_leave_decision(row)
            audit(request, 'leave_reviewed', row, {'status':row.status})
        return Response(serialize(row))
    class Filters(serializers.Serializer):
        status = serializers.ChoiceField(choices=['all','pending','approved','rejected','cancelled'], default='pending')
        start = serializers.DateField(required=False)
        end = serializers.DateField(required=False)
        search = serializers.CharField(max_length=100, allow_blank=True, default='')
    form = Filters(data=request.query_params)
    form.is_valid(raise_exception=True)
    values = form.validated_data
    rows = Record.objects.filter(kind='leave', source=SOURCE, archived_at__isnull=True).select_related('user')
    if values['status'] != 'all':
        rows = rows.filter(status='closed' if values['status']=='cancelled' else values['status'])
    if values.get('start'):
        rows = rows.filter(occurred_at__gte=datetime.combine(values['start'],time.min,TZ))
    if values.get('end'):
        rows = rows.filter(occurred_at__lt=datetime.combine(values['end']+timedelta(days=1),time.min,TZ))
    from django.db.models import Q
    for term in values['search'].split():
        rows = rows.filter(Q(user__first_name__icontains=term)|Q(user__last_name__icontains=term))
    usage_cache={}
    return Response({'results':[serialize(row,usage_cache) for row in rows[:200]], 'count':rows.count()},
                    headers={'Cache-Control':'private, no-store'})


def apply_approval_effects(row):
    from .attendance_penalties import tardiness, delay_seconds, day_events
    from .models import ClockIdentity
    day = row.occurred_at.astimezone(TZ).date()
    absence = Record.objects.filter(user=row.user,source='attendance_absence',
        external_id=f'{row.user_id}:{day}',status='active').first()
    if absence:
        absence.status='rejected'
        absence.save()
    links = set(ClockIdentity.objects.filter(user=row.user).values_list('source','serial_number','enrollid'))
    first = next((e for e in day_events(day) if e.user_id == row.user_id or
        (e.user_id is None and (e.source,e.serial_number,e.enrollid) in links)), None)
    fine = Record.objects.filter(user=row.user,source='attendance_tardiness',
        external_id=f'{row.user_id}:{day}',status='active',archived_at__isnull=True).first()
    if first and fine:
        policy=current_policy()
        entry=first.effective_at.astimezone(TZ)
        minutes, amount=tardiness(entry,policy,policy.tardiness_exempt_users.filter(pk=row.user_id).exists(),row.user_id)
        fine.minutes=minutes
        fine.amount_minor=amount*100
        seconds=delay_seconds(entry,policy,row.user_id)
        fine.reference=f'delay_seconds:{seconds}'
        fine.details=f'محاسبه مجدد پس از تأیید مرخصی: {minutes} دقیقه و {seconds%60} ثانیه تأخیر.'
        fine.save()

    # Approval reinterprets immutable punches immediately, including historical
    # exits uploaded during an outage. Never issue unrelated fines here.
    from .missing_checkout import reconcile
    reconcile(withdrawals_only=True, user_id=row.user_id)
    from .early_leave_departure import issue as issue_early_departure
    from .attendance_holidays import is_holiday
    from .attendance_suspension import suspended_user_ids
    policy=current_policy()
    if row.user.is_active and not is_holiday(day) and row.user_id not in suspended_user_ids(day) and not policy.tardiness_exempt_users.filter(pk=row.user_id).exists():
        events=list(day_events(day).filter(user_id=row.user_id))
        issue_early_departure(day,row.user,events,{e.pk for e in events},policy)
