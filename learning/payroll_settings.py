"""Validated payroll calculation settings for one payroll month."""
from decimal import Decimal

from django.db import transaction
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response

from .models import AuditLog, PayrollPolicy
from .payroll_time import UNUSED_LEAVE_HOURLY_RIALS

DEFAULTS = {
    'base': 218255500, 'labor_base': 218255500, 'progressive_base': 150000000,
    'seniority': 0,
    'marriage': 5000000, 'child': 16625550, 'child_cap': 2, 'month_days': 30,
    'insurance': 16000000, 'first_month_waiver': True, 'academy_insurance': True, 'progressive_waiver': True,
    'minimum_sales': 500000000, 'middle_sales': 1500000000, 'progressive_sales': 2300000000,
    'first_percent': 10, 'lower_percent': 4, 'middle_percent': 6, 'block_size': 500000000,
    'block_1': 25000000, 'block_2': 35000000, 'block_3': 50000000,
    'block_4': 50000000, 'block_5': 50000000, 'block_6': 100000000,
    'leave_minutes': 1200, 'leave_single': UNUSED_LEAVE_HOURLY_RIALS, 'leave_married': UNUSED_LEAVE_HOURLY_RIALS,
    'leave_one_child': UNUSED_LEAVE_HOURLY_RIALS, 'leave_two_children': UNUSED_LEAVE_HOURLY_RIALS, 'shortfall_hourly': 907500,
}


def policy_values(month):
    overrides = PayrollPolicy.objects.filter(month=month).values_list('values', flat=True).first()
    return {**DEFAULTS, **(overrides or {})}


class PolicyInput(serializers.Serializer):
    revision = serializers.IntegerField(min_value=0)
    apply_completed = serializers.BooleanField(default=False)

    def get_fields(self):
        fields = super().get_fields()
        for key, default in DEFAULTS.items():
            if isinstance(default, bool):
                fields[key] = serializers.BooleanField()
            else:
                limits = {'month_days': (1, 31), 'child_cap': (0, 100), 'block_size': (1, 10**13),
                          'leave_minutes': (0, 44640)}
                lo, hi = limits.get(key, (0, 100 if key.endswith('_percent') else 10**13))
                fields[key] = serializers.IntegerField(min_value=lo, max_value=hi, required=key!='seniority')
        return fields

    def validate(self, data):
        if not data['minimum_sales'] < data['middle_sales'] < data['progressive_sales']:
            raise serializers.ValidationError('آستانه‌های فروش باید به ترتیب صعودی باشند.')
        if any(data[key] % 10 for key in ('base', 'labor_base', 'progressive_base')):
            raise serializers.ValidationError('حقوق پایه باید مضرب ۱۰ ریال باشد.')
        return data


@api_view(['GET', 'PATCH'])
@permission_classes([IsAdminUser])
@transaction.atomic
def settings_view(request):
    from .payroll import bounds
    from .models import PayrollMonth, PayrollPayment
    from .payroll_policy_refresh import refresh_paid_policy
    from .personnel import require

    require(request, 'payroll', request.method == 'PATCH')
    month, _, _ = bounds(request.query_params.get('month', ''))
    records = PayrollPolicy.objects.select_for_update()
    record = records.filter(month=month).first()
    values = {**DEFAULTS, **(record.values if record else {})}
    revision = record.revision if record else 0
    if request.method == 'PATCH':
        form = PolicyInput(data=request.data)
        form.is_valid(raise_exception=True)
        updated = dict(form.validated_data)
        apply_completed = updated.pop('apply_completed')
        if updated.pop('revision') != revision:
            return Response({'detail': 'تنظیمات تغییر کرده است؛ دوباره بارگیری کنید.'}, status=409)
        updated.setdefault('seniority', values['seniority'])
        if updated != values:
            record, _ = records.get_or_create(month=month)
            if record.revision != revision:
                return Response({'detail': 'تنظیمات تغییر کرده است؛ دوباره بارگیری کنید.'}, status=409)
            record.values = updated
            record.revision += 1
            record.save(update_fields=['values','revision'])
            AuditLog.objects.create(actor=request.user, action='payroll_policy_updated',
                object_type='payroll_policy', object_id=month, metadata={'previous': values, 'current': updated, 'apply_completed': apply_completed})
            # Keep explicit worksheet overrides; move inherited defaults forward.
            rows=PayrollMonth.objects.select_for_update().filter(month=month)
            completed_ids=PayrollPayment.objects.filter(worksheet__month=month,completed_at__isnull=False).values_list('worksheet_id',flat=True)
            eligible=rows if apply_completed else rows.exclude(pk__in=completed_ids)
            for row in eligible:
                fields=[]
                for field,key,factor in [('base_salary','base',10),('leave_allowance_minutes','leave_minutes',1)]:
                    if getattr(row,field)==values[key]//factor and values[key]!=updated[key]:
                        setattr(row,field,updated[key]//factor);fields.append(field)
                if row.seniority_allowance==Decimal(values['seniority'])/10 and values['seniority']!=updated['seniority']:
                    row.seniority_allowance=Decimal(updated['seniority'])/10
                    fields.append('seniority_allowance')
                if fields:
                    row.revision+=1;row.save(update_fields=[*fields,'revision'])
            if apply_completed:
                for payment in PayrollPayment.objects.select_for_update().select_related('worksheet__user').filter(worksheet__month=month,completed_at__isnull=False):
                    refresh_paid_policy(payment,updated,request.user)
            values, revision = updated, record.revision
    return Response({'values': values, 'revision': revision, 'defaults': DEFAULTS})
