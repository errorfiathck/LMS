"""Authenticated, atomic intake of immutable vendor clock events."""
import secrets
import logging
import hashlib
import json
from datetime import datetime, timedelta, timezone as utc_timezone
from zoneinfo import ZoneInfo
from drf_spectacular.utils import extend_schema
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from .models import ClockEvent, ClockIdentity, AuditLog
from .attendance_penalties import issue_live_fines

class EventSerializer(serializers.Serializer):
    external_id = serializers.CharField(max_length=160)
    serial_number = serializers.CharField(max_length=80)
    enrollid = serializers.IntegerField(min_value=0, max_value=9223372036854775807)
    name = serializers.CharField(max_length=300, required=False, allow_blank=True, default='')
    time = serializers.RegexField(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$')
    mode = serializers.IntegerField(min_value=-2147483648, max_value=2147483647)
    inout = serializers.IntegerField(min_value=-2147483648, max_value=2147483647)
    event = serializers.IntegerField(min_value=-2147483648, max_value=2147483647)

    def validate_time(self, value):
        return serializers.DateTimeField().run_validation(value)

class BatchSerializer(serializers.Serializer):
    source = serializers.RegexField(r'^[a-zA-Z0-9_-]{1,80}$')
    records = EventSerializer(many=True, allow_empty=False, max_length=500)

def normalize_vendor(data):
    if not isinstance(data, dict) or data.get('cmd') != 'sendlog':
        return data
    class VendorBatch(serializers.Serializer):
        cmd = serializers.ChoiceField(choices=['sendlog'])
        sn = serializers.CharField(max_length=80)
        count = serializers.IntegerField(min_value=1, max_value=500)
        logindex = serializers.IntegerField(min_value=0, required=False)
        record = serializers.ListField(child=serializers.DictField(), allow_empty=False, max_length=500)
    header = VendorBatch(data=data)
    header.is_valid(raise_exception=True)
    payload = header.validated_data
    if payload['count'] != len(payload['record']):
        raise ValidationError({'count': 'Must match record length.'})
    rows = []
    for raw in payload['record']:
        row = dict(raw)
        value = row.get('time')
        if isinstance(value, str):
            try:
                parsed = datetime.strptime(value, '%Y-%m-%d %H:%M:%S')
            except ValueError:
                pass  # Standard serializer validates ISO times and reports errors.
            else:
                row['time'] = parsed.replace(tzinfo=ZoneInfo('Asia/Tehran')).isoformat()
        row['serial_number'] = payload['sn']
        # Names are display data; encoding changes must not change event identity.
        identity = {key: row.get(key) for key in ('enrollid', 'time', 'mode', 'inout', 'event')}
        row['external_id'] = 'sendlog:' + hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=True).encode()).hexdigest()
        rows.append(row)
    return {'source': 'zamanpardaz', 'records': rows}

def occurrence_time(source, row, received_at):
    """Keep live server time, but never turn a verified UTC backlog into live scans.

    Native identity/raw time stay immutable. Only explicitly configured devices
    have a known clock interpretation; unknown clocks still require recovery.
    """
    if (source == 'zamanpardaz' and row['external_id'].startswith('sendlog:')
            and row['serial_number'] in settings.ATTENDANCE_NATIVE_UTC_SERIALS):
        native = row['time'].astimezone(ZoneInfo('Asia/Tehran')).replace(tzinfo=utc_timezone.utc)
        if native > received_at + timedelta(minutes=5):
            raise ValidationError('ساعت دستگاه جلوتر از زمان رسمی است؛ اتصال و ساعت دستگاه بررسی شود.')
        if received_at - native > timedelta(minutes=5):
            earliest = datetime.fromisoformat(settings.ATTENDANCE_RECOVERY_EARLIEST_DAY).date()
            if native.astimezone(ZoneInfo('Asia/Tehran')).date() < earliest:
                raise ValidationError('زمان رکورد خارج از دوره تأییدشده دستگاه است؛ بازیابی بررسی شود.')
            return native
    return received_at


@extend_schema(request=BatchSerializer, responses={200: serializers.DictField()}, description='Immutable clock event batch. Authorization: Bearer connector token. See docs/attendance-integration.md.')
@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def intake(request):
    attendance_at = timezone.now()
    token = settings.ATTENDANCE_IMPORT_TOKEN
    if not token or not secrets.compare_digest(request.headers.get('Authorization', '').encode(), f'Bearer {token}'.encode()):
        raise PermissionDenied('توکن اتصال معتبر نیست.')
    batch = BatchSerializer(data=normalize_vendor(request.data))
    if not batch.is_valid():
        # Persist only serializer field paths and error codes, never clock payloads.
        def codes(value, path=''):
            if isinstance(value, dict):
                return [item for key, child in value.items() for item in codes(child, path + '.' + str(key))]
            if isinstance(value, list):
                return [item for index, child in enumerate(value) for item in codes(child, path + '.' + str(index))]
            return [path + ':' + str(getattr(value, 'code', 'invalid'))]
        logging.getLogger(__name__).warning('clock_intake_validation %s', ','.join(codes(batch.errors))[:2000])
        raise ValidationError(batch.errors)
    source = batch.validated_data['source']
    rows = batch.validated_data['records']
    keys = [(r['serial_number'], r['external_id']) for r in rows]
    if len(keys) != len(set(keys)):
        raise ValidationError('شناسه رکورد در بسته تکراری است.')
    created = duplicates = unmapped = 0
    new_events = []
    with transaction.atomic():
        for row in rows:
            key = {k: row[k] for k in ('serial_number', 'external_id')}
            values = {k: v for k, v in row.items() if k not in key}
            identity = ClockIdentity.objects.filter(source=source, serial_number=row['serial_number'], enrollid=row['enrollid']).first()
            obj, new = ClockEvent.objects.get_or_create(source=source, **key, defaults={**values, 'attendance_at': occurrence_time(source, row, attendance_at), 'user_id': identity.user_id if identity else None})
            if not new and any(getattr(obj, k) != v for k, v in values.items() if not (row['external_id'].startswith('sendlog:') and k == 'name')):
                raise ValidationError({'external_id': row['external_id'], 'detail': 'شناسه قبلاً با محتوای متفاوت دریافت شده؛ کل بسته رد شد.'})
            if new:
                new_events.append(obj)
                if obj.attendance_at != attendance_at:
                    AuditLog.objects.create(action='attendance_queued_upload_timestamp',
                        object_type='ClockEvent', object_id=str(obj.pk),
                        metadata={'attendance_at': obj.attendance_at.isoformat(),
                                  'received_at': attendance_at.isoformat(), 'serial': obj.serial_number})
            created += new
            duplicates += not new
            unmapped += obj.user_id is None
        issue_live_fines(new_events, attendance_at)
    if new_events:
        from .personnel_models import PersonnelRecord
        if PersonnelRecord.objects.filter(source='attendance_missing_checkout',status='active',archived_at__isnull=True,user_id__in=[e.user_id for e in new_events if e.user_id]).exists():
            from .missing_checkout import reconcile
            reconcile()
    return Response({'created': created, 'duplicates': duplicates, 'unmapped': unmapped})
