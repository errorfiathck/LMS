"""Issue one attendance fine per active employee and Tehran workday."""
import logging
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import DateTimeField, Q
from django.db.models.functions import Coalesce

from .models import AttendancePolicy, ClockEvent, ClockIdentity
from .personnel_models import PersonnelRecord

TZ = ZoneInfo('Asia/Tehran')
SOURCE = 'attendance_tardiness'
RETURN_SOURCE = 'attendance_leave_return'
RETURN_FINE_START = date(2026, 11, 18)
CLOSING_TIME = time(18)


def can_clock_in(stamp):
    return stamp.astimezone(TZ).time() <= CLOSING_TIME


def delay_seconds(entry, policy, user_id=None):
    entry = entry.astimezone(TZ)
    from .attendance_schedule import hours
    start = datetime.combine(entry.date(), hours(policy,entry.date())[0], TZ)
    if entry <= start:
        return 0
    elapsed = entry - start
    if user_id:
        intervals = PersonnelRecord.objects.filter(
            Q(status='approved') | Q(status='closed',reference__startswith='cancelled_approved:'),
            user_id=user_id, kind='leave', archived_at__isnull=True,
            occurred_at__lt=entry, ended_at__gt=start,
        ).order_by('occurred_at').values_list('occurred_at', 'ended_at','status','updated_at','reference')
        covered_until = start
        for leave_start, leave_end, status, changed, reference in intervals:
            if status=='closed':
                from .leave_state import cancellation_end
                leave_end=cancellation_end(leave_end,reference,changed)
            left = max(covered_until, leave_start)
            right = min(entry, leave_end)
            if right > left:
                elapsed -= right - left
                covered_until = right
    return int(elapsed.total_seconds())


def tardiness(entry, policy, exempt=False, user_id=None):
    from .attendance_suspension import suspended_user_ids
    exempt = exempt or bool(user_id and user_id in suspended_user_ids(entry.astimezone(TZ).date()))
    from .attendance_holidays import is_holiday
    exempt = exempt or is_holiday(entry.astimezone(TZ).date())
    minutes = delay_seconds(entry, policy, user_id) // 60
    if exempt or not can_clock_in(entry) or minutes < policy.late_threshold_minutes:
        return minutes, 0
    return minutes, minutes * policy.extra_penalty_tomans


def day_events(day):
    start = datetime.combine(day, time.min, TZ)
    end = datetime.combine(day + timedelta(days=1), time.min, TZ)
    return ClockEvent.objects.filter(
        Q(attendance_at__gte=start, attendance_at__lt=end)
        | Q(attendance_at__isnull=True, time__gte=start, time__lt=end),
    ).exclude(source='integration_smoke').exclude(serial_number__startswith='TEST-').annotate(
        effective_at=Coalesce('attendance_at', 'time', output_field=DateTimeField()),
    ).order_by('effective_at', 'pk')


def timely_receipt(event, received_at):
    device_time = event.time
    # Some vendor clocks send UTC wall time in the native, offset-free format.
    # Preserve stored raw timestamps and dedupe IDs when interpreting freshness.
    if (event.source == 'zamanpardaz' and event.external_id.startswith('sendlog:')
            and event.serial_number in settings.ATTENDANCE_NATIVE_UTC_SERIALS):
        device_time = device_time.astimezone(TZ).replace(tzinfo=timezone.utc)
    return abs(received_at - device_time) <= timedelta(minutes=5)


def issue_return_fines(day, user, scans, eligible_ids, policy, *, apply):
    """Assess each verified re-entry that closes an absence spanning approved leave."""
    from .attendance_suspension import suspended_user_ids
    from .attendance_holidays import is_holiday
    if is_holiday(day) or user.pk in suspended_user_ids(day) or day < RETURN_FINE_START or len(scans) < 3:
        return 0, 0
    from .attendance_report import daily_row
    from .attendance_report import departure_time
    closing = datetime.combine(day, departure_time(policy,user,day), TZ)
    from .attendance_schedule import hours
    shift = datetime.combine(day, hours(policy,day,user)[0], TZ)
    leaves = []
    for start, end in PersonnelRecord.objects.filter(
        user=user, kind='leave', status='approved', archived_at__isnull=True,
        occurred_at__lt=closing, ended_at__gt=shift,
    ).order_by('occurred_at').values_list('occurred_at', 'ended_at'):
        if leaves and start <= leaves[-1][1]:
            leaves[-1] = (leaves[-1][0], max(end, leaves[-1][1]))
        else:
            leaves.append((start, end))
    if not leaves:
        return 0, 0
    report = daily_row([(event, event.effective_at.astimezone(TZ)) for event in scans], user, policy)
    if not report:
        return 0, 0
    due = created = 0
    departure = None
    for scan, detail in zip(scans, report['events']):
        stamp = scan.effective_at
        if detail['kind'] == 'exit':
            departure = stamp
            continue
        if detail['kind'] != 'entry' or departure is None:
            continue
        ends = [end for start, end in leaves if start <= stamp and departure < end]
        departure = None
        if not ends or scan.pk not in eligible_ids:
            continue
        leave_end = max(ends)
        # Lunch is authorized absence, including a leave ending at 14:00.
        if day >= date(2026,11,28) and time(14) <= leave_end.astimezone(TZ).time() <= time(14,45):
            leave_end = datetime.combine(day,time(14,45),TZ)
        seconds = int((stamp - leave_end).total_seconds())
        minutes = seconds // 60
        amount = minutes * policy.leave_return_penalty_tomans
        if leave_end >= closing or amount <= 0:
            continue
        due += 1
        if apply:
            record, new = PersonnelRecord.objects.get_or_create(
                source=RETURN_SOURCE, external_id=f'{user.pk}:{day}:{scan.pk}',
                defaults={'user': user, 'kind': PersonnelRecord.Kind.PENALTY,
                          'title': 'جریمه تأخیر در بازگشت از مرخصی', 'occurred_at': stamp,
                          'minutes': minutes, 'amount_minor': amount * 100,
                          'reference': f'delay_seconds:{seconds}',
                          'details': f'{minutes} دقیقه و {seconds % 60} ثانیه تأخیر پس از پایان مرخصی تأییدشده.'},
            )
            if not new:
                from .fine_notifications import sync_fine_alert
                sync_fine_alert(record, allow_issue=True)
            created += new
    return due, created


def issue_fines(day, eligible_events, *, apply=True):
    """Reconcile eligible first scans. The caller owns the transaction for writes."""
    user_ids = {event.user_id for event in eligible_events if event.user_id}
    eligible_ids = {event.pk for event in eligible_events}
    if not user_ids:
        return 0, 0

    if apply:
        from .leave_requests import locked_policy
        policy = locked_policy()
    else:
        policy = AttendancePolicy.objects.filter(pk=1).first() or AttendancePolicy()
    if not policy._state.adding:
        user_ids.difference_update(policy.tardiness_exempt_users.filter(pk__in=user_ids).values_list('pk', flat=True))
    users = get_user_model().objects.filter(pk__in=user_ids, is_active=True).order_by('pk')
    if apply:
        users = users.select_for_update()
    due = created = 0
    for user in users:
        from .attendance_suspension import suspended_user_ids
        from .attendance_holidays import is_holiday
        if is_holiday(day) or user.pk in suspended_user_ids(day):
            continue
        identity = Q(user_id=user.pk)
        for mapping in ClockIdentity.objects.filter(user=user):
            identity |= Q(user__isnull=True, source=mapping.source, serial_number=mapping.serial_number, enrollid=mapping.enrollid)
        scans = list(day_events(day).filter(identity))
        from .early_leave_departure import issue as issue_early_departure
        early_due,early_created=issue_early_departure(day,user,scans,eligible_ids,policy,apply=apply)
        due+=early_due;created+=early_created
        return_due, return_created = issue_return_fines(day, user, scans, eligible_ids, policy, apply=apply)
        due += return_due
        created += return_created
        first = scans[0] if scans else None
        if first is None or first.pk not in eligible_ids:
            continue
        entry = first.effective_at.astimezone(TZ)
        minutes, amount = tardiness(entry, policy, user_id=user.pk)
        if not amount:
            continue
        due += 1
        if apply:
            seconds = delay_seconds(entry, policy, user.pk)
            record, new = PersonnelRecord.objects.get_or_create(source=SOURCE, external_id=f'{user.pk}:{day}', defaults={
                'user': user, 'kind': PersonnelRecord.Kind.PENALTY, 'title': 'جریمه تأخیر در ورود',
                'occurred_at': entry, 'minutes': minutes, 'amount_minor': amount * 100,
                'reference': f'delay_seconds:{seconds}',
                'details': f'تأخیر {minutes} دقیقه و {seconds % 60} ثانیه در اولین ورود روز طبق قوانین حضور و غیاب.',
            })
            if not new:
                # Repair a missing alert/outbox without changing an existing fine
                # or resending an already submitted SMS.
                from .fine_notifications import sync_fine_alert
                sync_fine_alert(record, allow_issue=True)
            created += new
    return due, created


def issue_live_fines(events, received_at):
    """Called inside intake for newly accepted scans."""
    today = received_at.astimezone(TZ).date()
    eligible = [event for event in events if timely_receipt(event, received_at)]
    if len(eligible) != len(events):
        logging.getLogger(__name__).warning(
            'attendance_fines_unverified_receipts skipped=%s total=%s; review clock timezone or queued scans',
            len(events) - len(eligible), len(events))
    return issue_fines(today, eligible)
