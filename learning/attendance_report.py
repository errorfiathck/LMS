"""Daily attendance and audited attendance settings."""
import csv
import io
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import DateTimeField, Q, Value
from django.db.models.functions import Coalesce, Concat
from django.http import HttpResponse
from .personnel_models import TeamMembership, Team
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from .models import AttendancePolicy, ClockEvent, ClockIdentity
from .personnel import audit, require
from .equipment import phone_search
from .attendance_penalties import can_clock_in, tardiness

TZ = ZoneInfo('Asia/Tehran')
MINIMUM_PRESENT_SECONDS = 600
# New checkout policy starts today; preserve earlier attendance history.
EXIT_RESTRICTION_START = date(2026, 11, 22)
PAGE_SIZE = 50


class Filters(serializers.Serializer):
    start = serializers.DateField()
    end = serializers.DateField()
    search = serializers.CharField(required=False, allow_blank=True, max_length=100)
    serial = serializers.CharField(required=False, allow_blank=True, max_length=80)
    status = serializers.ChoiceField(choices=['', 'open', 'closed', 'unmapped'], required=False)
    user_id = serializers.IntegerField(min_value=1, required=False)
    team = serializers.IntegerField(min_value=1, required=False)
    active = serializers.ChoiceField(choices=['', '1', '0'], required=False)
    penalty = serializers.ChoiceField(choices=['', '1', '0'], required=False)
    page = serializers.IntegerField(min_value=1, default=1)

    def validate(self, data):
        if data['start'].year < 1900 or data['end'].year > 9998:
            raise serializers.ValidationError('تاریخ خارج از محدوده است.')
        if not 0 <= (data['end'] - data['start']).days <= 92:
            raise serializers.ValidationError('بازه باید حداکثر ۹۳ روز باشد.')
        return data


class PolicySerializer(serializers.ModelSerializer):
    def to_representation(self, instance):
        data=super().to_representation(instance)
        from .leave_policy import options
        data["leave_options"]=options(instance)
        return data

    def validate_leave_options(self, value):
        from .leave_policy import Options
        form=Options(data=value); form.is_valid(raise_exception=True)
        return form.validated_data


    checkout_deadline = serializers.TimeField(format='%H:%M', input_formats=['%H:%M'], required=False)
    checkout_penalty_tomans = serializers.IntegerField(min_value=0,max_value=2147483647,required=False)

    def validate_checkout_deadline(self,value):
        if value < time(18):raise serializers.ValidationError('مهلت خروج باید از ساعت ۱۸:۰۰ به بعد باشد.')
        return value

    start_time = serializers.TimeField(format='%H:%M', input_formats=['%H:%M'])
    late_threshold_minutes = serializers.IntegerField(min_value=0, max_value=1439)
    base_penalty_tomans = serializers.IntegerField(min_value=0, max_value=2147483647)
    absence_penalty_tomans = serializers.IntegerField(min_value=0, max_value=2147483647, required=False)
    extra_penalty_tomans = serializers.IntegerField(min_value=0, max_value=2147483647)
    leave_return_penalty_tomans = serializers.IntegerField(min_value=0, max_value=2147483647, required=False)

    leave_sos_monthly_limit = serializers.IntegerField(min_value=0,max_value=100,required=False)

    leave_auto_daily_limit = serializers.IntegerField(min_value=1, max_value=1000, required=False)

    departure_times = serializers.DictField(child=serializers.TimeField(format='%H:%M'),required=False)

    def validate_departure_times(self,value):
        users=set(get_user_model().objects.filter(pk__in=[int(k) for k in value if k.isdecimal()]).values_list('pk',flat=True))
        if any(not k.isdecimal() or int(k) not in users for k in value):raise serializers.ValidationError('پرسنل معتبر انتخاب کنید.')
        if any(v<time(0,1) or v>time(23,59) for v in value.values()):raise serializers.ValidationError('ساعت خروج معتبر انتخاب کنید.')
        return {k:v.strftime('%H:%M') for k,v in value.items()}

    class Meta:
        model = AttendancePolicy
        fields = ['leave_options','leave_sos_monthly_limit','departure_times','checkout_enabled','checkout_deadline','checkout_penalty_tomans','checkout_effective_date','start_time', 'late_threshold_minutes', 'base_penalty_tomans', 'extra_penalty_tomans', 'leave_return_penalty_tomans', 'absence_penalty_tomans', 'absence_effective_date', 'leave_auto_approve', 'leave_auto_daily_limit', 'active_script_hourly_leave']


def current_policy():
    return AttendancePolicy.objects.filter(pk=1).first() or AttendancePolicy()


@api_view(['GET', 'PUT'])
@permission_classes([IsAdminUser])
def policy_settings(request):
    require(request, 'attendance', request.method == 'PUT')
    if request.method == 'PUT':
        form = PolicySerializer(data=request.data, partial=True)
        form.is_valid(raise_exception=True)
        with transaction.atomic():
            policy, _ = AttendancePolicy.objects.select_for_update().get_or_create(pk=1)
            before = PolicySerializer(policy).data
            form.update(policy, form.validated_data)
            after = PolicySerializer(policy).data
            if before != after:
                audit(request, 'attendance_policy_updated', policy, {'before': before, 'after': after})
    else:
        policy = current_policy()
    return Response(PolicySerializer(policy).data, headers={'Cache-Control': 'no-store'})


def exemption_person(user):
    return {'id': user.pk, 'name': user.get_full_name().strip() or user.username,
            'phone': user.username, 'active': user.is_active}


@api_view(['GET', 'PUT', 'DELETE'])
@permission_classes([IsAdminUser])
def penalty_exemptions(request):
    require(request, 'attendance', request.method != 'GET')
    users = get_user_model().objects.all()
    if request.method != 'GET':
        class Selection(serializers.Serializer):
            user_id = serializers.IntegerField(min_value=1, max_value=2**63-1)

        form = Selection(data=request.data)
        form.is_valid(raise_exception=True)
        user = users.filter(pk=form.validated_data['user_id']).first()
        if not user:
            raise serializers.ValidationError('پرسنل موردنظر یافت نشد.')
        with transaction.atomic():
            policy, _ = AttendancePolicy.objects.select_for_update().get_or_create(pk=1)
            selected = policy.checkout_exempt_users if request.query_params.get('kind') == 'checkout' else policy.absence_exempt_users if request.query_params.get('kind') == 'absence' else policy.tardiness_exempt_users
            adding = request.method == 'PUT'
            if adding != selected.filter(pk=user.pk).exists():
                if adding:
                    selected.add(user)
                else:
                    selected.remove(user)
                audit(request, 'attendance_exemption_added' if adding else 'attendance_exemption_removed',
                      policy, {'user_id': user.pk})
        return Response(exemption_person(user))
    policy = current_policy()
    selected = (policy.checkout_exempt_users if request.query_params.get('kind') == 'checkout' else policy.absence_exempt_users if request.query_params.get('kind') == 'absence' else policy.tardiness_exempt_users).all() if not policy._state.adding else users.none()
    query = request.query_params.get('search')
    if query is not None:
        query = query.strip()[:100].translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩','01234567890123456789'))
        if not query:
            return Response([])
        matches = users.filter(is_active=True).exclude(pk__in=selected.values('pk')).annotate(
            full_name=Concat('first_name', Value(' '), 'last_name')
        ).filter(Q(full_name__icontains=query) | phone_search('username', query))
        return Response([exemption_person(user) for user in matches.order_by('first_name','last_name','pk')[:30]])
    return Response([exemption_person(user) for user in selected.order_by('first_name','last_name','pk')])


def daily_row(scans, user, policy, exempt=False):
    scans = list(scans)
    approved_leave = []
    if user and scans and max(stamp.astimezone(TZ).date() for _, stamp in scans) >= EXIT_RESTRICTION_START:
        from .personnel_models import PersonnelRecord
        leave_rows = PersonnelRecord.objects.filter(
            Q(status='approved') | Q(status='closed',reference__startswith='cancelled_approved:'),
            user=user, kind='leave', archived_at__isnull=True,
            occurred_at__lt=datetime.combine(max(stamp.astimezone(TZ).date() for _,stamp in scans)+timedelta(days=1),time.min,TZ),
            ended_at__gt=min(stamp for _, stamp in scans),
        ).values_list('occurred_at', 'ended_at','status','updated_at','reference','pk','created_at')
        from .leave_state import cancellation_end
        approved_leave=[(start,cancellation_end(end,reference,changed) if status=='closed' else end,pk,created) for start,end,status,changed,reference,pk,created in leave_rows]
    first_event = entry = None
    pending = last = None
    seconds = 0
    details = []
    previous = None
    for event, stamp in scans:
        early_leave = None
        covered = any(start <= stamp < end for start,end,_,_ in approved_leave)
        if not covered and stamp.astimezone(TZ).date() >= date(2026,11,23) and not (stamp.astimezone(TZ).date() >= date(2026,11,28) and time(14) <= stamp.astimezone(TZ).time() <= time(14,45)):
            early_leave = next(iter(sorted(
                [(start,pk) for start,end,pk,created in approved_leave
                 if created <= stamp < start and start.astimezone(TZ).date()==stamp.astimezone(TZ).date() and stamp<end],
                key=lambda value:value[0])),None)
        if stamp == previous:
            kind = 'duplicate'
        elif pending is None:
            if can_clock_in(stamp):
                pending = stamp
                kind = 'entry'
                if entry is None:
                    first_event, entry = event, stamp
            else:
                kind = 'after_hours'
        elif (stamp - pending).total_seconds() < MINIMUM_PRESENT_SECONDS:
            kind = 'too_early'
        elif (stamp.astimezone(TZ).date() >= EXIT_RESTRICTION_START
                and stamp.astimezone(TZ).time() < departure_time(policy,user,stamp.astimezone(TZ).date())
                and not (stamp.astimezone(TZ).date() >= date(2026,11,28) and time(14) <= stamp.astimezone(TZ).time() <= time(14,45))
                and not covered and early_leave is None):
            kind = 'exit_not_allowed'
        else:
            seconds += (stamp - pending).total_seconds()
            pending = None
            last = stamp
            kind = 'exit'
        previous = stamp
        details.append({
            'id': event.pk, 'time': stamp.isoformat(), 'kind': kind,
            'early_departure_seconds': int((early_leave[0]-stamp).total_seconds()) if kind=='exit' and early_leave else 0,
            'leave_id': str(early_leave[1]) if kind=='exit' and early_leave else None,
            'serial': event.serial_number, 'timestamp_source': 'server' if event.attendance_at else 'legacy',
        })

    if entry is None:
        return None

    from .attendance_suspension import suspended_user_ids
    from .attendance_holidays import is_holiday
    exempt = exempt or is_holiday(entry.date()) or bool(user and user.pk in suspended_user_ids(entry.date()))
    late_minutes, penalty = tardiness(entry, policy, exempt or user is None, user_id=user.pk if user else None)

    return {
        'id': first_event.pk,
        'day': entry.date().isoformat(),
        'user_id': user.pk if user else None,
        'name': (user.get_full_name() or user.username) if user else str(first_event.enrollid),
        'enrollid': first_event.enrollid,
        'entry': entry.isoformat(),
        'exit': last.isoformat() if last else None,
        'minutes': int(seconds // 60),
        'late_minutes': late_minutes if user else None,
        'penalty_tomans': penalty,
        'penalty_exempt': exempt,
        'status': 'unmapped' if user is None else 'open' if pending else 'closed',
        'scans': sum(e['kind'] != 'duplicate' for e in details),
        'devices': sorted({event.serial_number for event, _ in scans}),
        'events': details,
    }


@api_view(['GET'])
@permission_classes([IsAdminUser])
def report(request):
    require(request, 'attendance')
    form = Filters(data=request.query_params)
    form.is_valid(raise_exception=True)
    filters = form.validated_data
    start = datetime.combine(filters['start'], time.min, TZ)
    end = datetime.combine(filters['end'] + timedelta(days=1), time.min, TZ)
    events = ClockEvent.objects.annotate(
        effective_at=Coalesce('attendance_at', 'time', output_field=DateTimeField()),
    ).filter(
        Q(attendance_at__gte=start, attendance_at__lt=end)
        | Q(attendance_at__isnull=True, time__gte=start, time__lt=end),
    ).exclude(source='integration_smoke').exclude(serial_number__startswith='TEST-').select_related('user').order_by('effective_at', 'pk')
    identities = {(i.source, i.serial_number, i.enrollid): i.user for i in ClockIdentity.objects.select_related('user')}
    team_users = None
    if filters.get('team'):
        team_users = set(TeamMembership.objects.filter(
            team_id=filters['team'], ended_at__isnull=True,
        ).values_list('user_id', flat=True))

    groups = {}
    for event in events.iterator():
        user = event.user or identities.get((event.source, event.serial_number, event.enrollid))
        if filters.get('user_id') and (user is None or user.pk != filters['user_id']):
            continue
        if team_users is not None and (user is None or user.pk not in team_users):
            continue
        if filters.get('active') and (user is None or user.is_active != (filters['active'] == '1')):
            continue
        stamp = event.effective_at.astimezone(TZ)
        identity = ('user', user.pk) if user else (event.source, event.serial_number, event.enrollid)
        groups.setdefault((stamp.date(), identity), (user, []))[1].append((event, stamp))

    policy = current_policy()
    exempt_ids = set(policy.tardiness_exempt_users.values_list('pk', flat=True)) if not policy._state.adding else set()
    search = filters.get('search', '').casefold()
    rows = []
    for user, scans in groups.values():
        row = daily_row(scans, user, policy, user is not None and user.pk in exempt_ids)
        if row is None:
            continue
        if filters.get('serial') and filters['serial'] not in row['devices']:
            continue
        if filters.get('status') and filters['status'] != row['status']:
            continue
        if filters.get('penalty') and bool(row['penalty_tomans']) != (filters['penalty'] == '1'):
            continue
        codes = ' '.join(str(event.enrollid) for event, _ in scans)
        if search and search not in f"{row['name']} {user.username if user else ''} {codes}".casefold():
            continue
        rows.append(row)

    rows.sort(key=lambda row: (row['entry'], row['id']), reverse=True)
    summary = {
        'days': len(rows),
        'open': sum(row['status'] == 'open' for row in rows),
        'unmapped': sum(row['status'] == 'unmapped' for row in rows),
        'minutes': sum(row['minutes'] for row in rows),
        'penalty_tomans': sum(row['penalty_tomans'] for row in rows),
    }
    if request.query_params.get('export') == 'csv':
        response = export_csv(rows)
    else:
        offset = (filters['page'] - 1) * PAGE_SIZE
        response = Response({
            'results': rows[offset:offset + PAGE_SIZE], 'count': len(rows), 'summary': summary,
            'page': filters['page'], 'teams': list(Team.objects.filter(deleted_at__isnull=True).order_by('name').values('id', 'name')),
        })
    response['Cache-Control'] = 'no-store'
    return response


def export_csv(rows):
    fields = ['day', 'name', 'enrollid', 'entry', 'exit', 'minutes', 'late_minutes', 'penalty_tomans', 'status', 'devices']
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(fields)

    def safe(value):
        value = '' if value is None else str(value)
        return "'" + value if value.startswith(('=', '+', '-', '@', '\t', '\r')) else value

    for row in rows:
        writer.writerow([safe(row[field]) for field in fields[:-1]] + [safe(','.join(row['devices']))])
    response = HttpResponse('\ufeff' + stream.getvalue(), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="attendance.csv"'
    return response


@api_view(['GET','POST'])
@permission_classes([IsAdminUser])
def mappings(request):
    from django.contrib.auth import get_user_model
    from django.db import transaction
    from .models import AuditLog
    require(request,'attendance',request.method=='POST')
    if request.method=='GET':
        from django.db.models import Max
        class Selection(serializers.Serializer):
            user_id=serializers.IntegerField(min_value=1,required=False)
        selection=Selection(data=request.query_params);selection.is_valid(raise_exception=True)
        identities=ClockIdentity.objects.all()
        if selection.validated_data.get('user_id'):
            identities=identities.filter(user_id=selection.validated_data['user_id'])
        devices=ClockEvent.objects.exclude(serial_number__startswith='TEST-').exclude(source='integration_smoke').values('serial_number').annotate(last_received=Max('received_at')).order_by('serial_number')
        response=Response({'devices':list(devices), 'declared_device_serial':'54C9E409', 'mappings':[{'source':i.source,'serial':i.serial_number,'enrollid':i.enrollid,'user_id':i.user_id} for i in identities]})
        response['Cache-Control']='no-store'
        return response
    class Mapping(serializers.Serializer):
        source=serializers.RegexField(r'^[a-zA-Z0-9_-]{1,80}$')
        serial=serializers.CharField(max_length=80)
        enrollid=serializers.IntegerField(min_value=0,max_value=9223372036854775807)
        user_id=serializers.PrimaryKeyRelatedField(queryset=get_user_model().objects.filter(is_active=True))
    form=Mapping(data=request.data);form.is_valid(raise_exception=True);v=form.validated_data
    with transaction.atomic():
        identity,new=ClockIdentity.objects.get_or_create(source=v['source'],serial_number=v['serial'],enrollid=v['enrollid'],defaults={'user':v['user_id']})
        if identity.user_id!=v['user_id'].pk:raise serializers.ValidationError('این کد قبلاً به فرد دیگری متصل شده؛ اصلاح نیازمند بررسی مدیر ارشد است.')
        if new:AuditLog.objects.create(actor=request.user,action='attendance_identity_mapped',object_type='ClockIdentity',object_id=str(identity.pk),metadata={'user':identity.user_id})
    return Response({'created':new})


def departure_time(policy,user,day=None):
    if day is not None:
        from .attendance_schedule import hours
        return hours(policy,day,user)[1]
    value=(policy.departure_times or {}).get(str(user.pk)) if user else None
    try:return time.fromisoformat(value) if value else time(18)
    except (ValueError,TypeError):return time(18)


@api_view(['GET','PUT'])
@permission_classes([IsAdminUser])
def personal_settings(request,user_id):
    require(request,'attendance',request.method=='PUT')
    from django.shortcuts import get_object_or_404
    user=get_object_or_404(get_user_model(),pk=user_id)
    class Input(serializers.Serializer):
        departure_time=serializers.TimeField(allow_null=True)
        tardiness_exempt=serializers.BooleanField()
        absence_exempt=serializers.BooleanField()
        checkout_exempt=serializers.BooleanField()
    with transaction.atomic():
        policy,_=AttendancePolicy.objects.select_for_update().get_or_create(pk=1)
        if request.method=='PUT':
            form=Input(data=request.data);form.is_valid(raise_exception=True);v=form.validated_data
            times=dict(policy.departure_times or {})
            if v['departure_time'] is None:times.pop(str(user.pk),None)
            else:times[str(user.pk)]=v['departure_time'].strftime('%H:%M')
            policy.departure_times=times;policy.save(update_fields=['departure_times'])
            for key,relation in [('tardiness_exempt',policy.tardiness_exempt_users),('absence_exempt',policy.absence_exempt_users),('checkout_exempt',policy.checkout_exempt_users)]:
                relation.add(user) if v[key] else relation.remove(user)
            audit(request,'attendance_personal_settings_updated',policy,{'user_id':user.pk,'departure_time':times.get(str(user.pk)),**{k:v[k] for k in ('tardiness_exempt','absence_exempt','checkout_exempt')}})
        return Response({'user_id':user.pk,'name':user.get_full_name() or user.username,'departure_time':(policy.departure_times or {}).get(str(user.pk)), 'tardiness_exempt':policy.tardiness_exempt_users.filter(pk=user.pk).exists(),'absence_exempt':policy.absence_exempt_users.filter(pk=user.pk).exists(),'checkout_exempt':policy.checkout_exempt_users.filter(pk=user.pk).exists()},headers={'Cache-Control':'no-store'})
