from .attendance_schedule import hours as scheduled_hours
"""Daily personnel roster, including employees without a recorded arrival."""
from collections import defaultdict
from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response

from .attendance_penalties import SOURCE, TZ, day_events
from .attendance_report import PAGE_SIZE, current_policy, daily_row
from .models import ClockIdentity
from .personnel import require
from .personnel_models import PersonnelRecord, Team, TeamMembership


class RosterFilters(serializers.Serializer):
    day = serializers.DateField()
    status = serializers.ChoiceField(choices=['all', 'present', 'absent', 'late', 'leave', 'leave_pending', 'unmapped', 'suspended', 'exempt', 'holiday'], default='all')
    search = serializers.CharField(max_length=100, allow_blank=True, default='')
    team = serializers.IntegerField(min_value=1, required=False)
    active = serializers.ChoiceField(choices=['all', '1', '0'], default='1')
    device_link = serializers.ChoiceField(choices=['all', 'linked', 'unlinked'], default='all')
    checkout = serializers.ChoiceField(choices=['all', 'open', 'closed'], default='all')
    penalty = serializers.ChoiceField(choices=['all', 'recorded', 'exempt', 'none'], default='all')
    page = serializers.IntegerField(min_value=1, default=1)

    def validate_day(self, day):
        if day.year < 1900 or day > timezone.now().astimezone(TZ).date():
            raise serializers.ValidationError('یک روز گذشته یا امروز را انتخاب کنید.')
        return day


def search_key(value):
    table = str.maketrans('يكى۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', 'یکی01234567890123456789')
    return ''.join(value.casefold().translate(table).replace('\u200c', '').split())


def roster_data(request, paginate=True):
    require(request, 'attendance')
    form = RosterFilters(data=request.query_params)
    form.is_valid(raise_exception=True)
    filters = form.validated_data
    day = filters['day']
    from .attendance_holidays import holiday_title
    holiday = holiday_title(day)
    start = datetime.combine(day, time.min, TZ)
    end = start + timedelta(days=1)
    users = get_user_model().objects.filter(date_joined__lt=end).order_by('first_name', 'last_name', 'pk')
    if filters['active'] != 'all':
        users = users.filter(is_active=filters['active'] == '1')
    memberships = TeamMembership.objects.filter(started_at__lt=end, user__in=users).filter(
        Q(ended_at__isnull=True) | Q(ended_at__gt=start)
    ).select_related('team')
    team_names = defaultdict(dict)
    for item in memberships:
        team_names[item.user_id][item.team_id] = item.team.name
    users = {user.pk: user for user in users if not filters.get('team') or filters['team'] in team_names[user.pk]}

    links = defaultdict(set)
    mappings = {}
    for link in ClockIdentity.objects.filter(user_id__in=users):
        mappings[link.source, link.serial_number, link.enrollid] = link.user_id
        links[link.user_id].add(str(link.enrollid))
    linked_users = set(links)
    scans = defaultdict(list)
    for event in day_events(day).iterator():
        uid = event.user_id or mappings.get((event.source, event.serial_number, event.enrollid))
        if uid in users:
            scans[uid].append((event, event.effective_at.astimezone(TZ)))
            links[uid].add(str(event.enrollid))

    records = PersonnelRecord.objects.filter(user_id__in=users, archived_at__isnull=True)
    fines = defaultdict(int)
    for record in records.filter(source__in=[SOURCE, 'attendance_absence', 'attendance_missing_checkout', 'attendance_early_leave_departure'],
            external_id__endswith=f':{day}', kind='penalty').exclude(
            status__in=['pending', 'rejected']).filter(amount_minor__gt=0):
        fines[record.user_id] += record.amount
    leave = defaultdict(list)
    for record in records.filter(kind='leave', status__in=['pending', 'approved'], occurred_at__lt=end, ended_at__gt=start).order_by('occurred_at', 'pk'):
        leave[record.user_id].append({'id': str(record.pk), 'start': record.occurred_at, 'end': record.ended_at,
            'status': record.status, 'title': record.title, 'details': record.details,
            'minutes': record.minutes,
            'day_minutes': int((min(record.ended_at, end) - max(record.occurred_at, start)).total_seconds() // 60)})
    policy = current_policy()
    exempt = set() if policy._state.adding else set(policy.tardiness_exempt_users.values_list('pk', flat=True))
    absence_exempt = set() if policy._state.adding else set(policy.absence_exempt_users.values_list('pk', flat=True))
    from .attendance_suspension import suspended_user_ids
    suspended = set(suspended_user_ids(day))
    search = search_key(filters['search'])
    totals = dict.fromkeys(('all', 'present', 'absent', 'late', 'leave', 'leave_pending', 'unmapped', 'suspended', 'exempt', 'holiday'), 0)
    rows = []
    for uid, user in users.items():
        if filters['device_link'] != 'all' and ((uid in linked_users) != (filters['device_link'] == 'linked')):
            continue
        name = user.get_full_name().strip() or user.username
        if search and not any(search in search_key(value) for value in (name, user.username, *links[uid])):
            continue
        attendance = daily_row(scans[uid], user, policy, uid in exempt) if scans[uid] else None
        fine = fines.get(uid)
        # Present includes late arrivals. An exemption changes the fine, not the time observed.
        late = bool(attendance and attendance['late_minutes'] and
                    attendance['late_minutes'] >= policy.late_threshold_minutes)
        status = ('late' if late else 'present') if attendance else (
            'leave' if any(item['status'] == 'approved' for item in leave[uid])
            else 'leave_pending' if leave[uid] else 'absent' if links[uid] else 'unmapped'
        )
        if status == 'absent' and uid in exempt | absence_exempt:
            status = 'exempt'
        if uid in suspended:
            status = 'suspended'
            late = False
        if holiday is not None:
            late = False
            status = 'present' if attendance else 'holiday'
        if filters['checkout'] != 'all' and (not attendance or attendance['status'] != filters['checkout']):
            continue
        penalty_exempt = holiday is not None or uid in suspended or status == 'exempt' or uid in (absence_exempt if status == 'absent' else exempt)
        penalty = 'recorded' if fine else 'exempt' if penalty_exempt else 'none'
        if filters['penalty'] != 'all' and filters['penalty'] != penalty:
            continue
        totals['all'] += 1
        totals[status] += 1
        # Leave overlaps attendance: a morning leave does not erase a later arrival.
        has_approved = any(item['status'] == 'approved' for item in leave[uid])
        has_pending = any(item['status'] == 'pending' for item in leave[uid])
        if has_approved and status != 'leave':
            totals['leave'] += 1
        if has_pending and status != 'leave_pending':
            totals['leave_pending'] += 1
        if late:
            totals['present'] += 1
        matches = (filters['status'] in ('all', status)
                   or (late and filters['status'] == 'present')
                   or (has_approved and filters['status'] == 'leave')
                   or (has_pending and filters['status'] == 'leave_pending'))
        if not matches:
            continue
        rows.append({
            'id': uid, 'name': name, 'status': status, 'active': user.is_active,
            'teams': sorted(team_names[uid].values()), 'codes': sorted(links[uid]),
            'device_linked': uid in linked_users,
            'attendance': {key: value for key, value in attendance.items() if key != 'events'} if attendance else None,
            'leave': leave[uid], 'penalty_state': penalty, 'recorded_penalty': fine if fine else None,
            'events': attendance['events'] if attendance else [
                {'id': event.pk, 'time': stamp.isoformat(), 'kind': 'after_hours', 'serial': event.serial_number}
                for event, stamp in scans[uid]
            ],
        })

    offset = (filters['page'] - 1) * PAGE_SIZE
    return Response({
        'results': rows[offset:offset + PAGE_SIZE] if paginate else rows, 'count': len(rows), 'page_size': PAGE_SIZE,
        'totals': totals, 'day': day, 'holiday_title': holiday,
        'teams': list(Team.objects.filter(Q(deleted_at__isnull=True) | Q(deleted_at__gte=start)).order_by('name').values('id', 'name')),
        'start_time': scheduled_hours(policy,day)[0].strftime('%H:%M'), 'late_threshold_minutes': policy.late_threshold_minutes,
    }, headers={'Cache-Control': 'private, no-store'})

@api_view(['GET'])
@permission_classes([IsAdminUser])
def roster(request):
    return roster_data(request)
