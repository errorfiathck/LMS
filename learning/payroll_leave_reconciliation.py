"""Refresh issued unused-leave amounts while retaining the recorded transfer."""
from decimal import Decimal

from django.db import transaction

from .models import AuditLog, PayrollPayment, PayrollPolicy
from .payroll_settings import DEFAULTS
from .payroll_time import prorated_leave_minutes, rounded_payroll_minutes, unused_leave_bonus_rials, unused_leave_rate_rials
from .payroll_payslips import build_payslip, formatted


LEGACY_RATES = dict(leave_single=909397, leave_married=930231, leave_one_child=1020337, leave_two_children=1068777)


def updated_rates(values):
    return {**values, **{key: DEFAULTS[key] for key, rate in LEGACY_RATES.items() if values.get(key) == rate}}


@transaction.atomic
def reconcile_unused_leave():
    for record in PayrollPolicy.objects.select_for_update():
        values = updated_rates(record.values)
        if values != record.values:
            AuditLog.objects.create(action='payroll_leave_policy_updated', object_type='payroll_policy',
                                    object_id=record.month, metadata={'previous':record.values,'current':values})
            record.values = values
            record.revision += 1
            record.save(update_fields=['values','revision'])

    changed = 0
    payments = PayrollPayment.objects.select_for_update().select_related('worksheet__user')
    for pay in payments:
        before = pay.snapshot
        if 'generated_payslip' not in before:
            continue
        adjustment = before.get('post_payment_adjustment', {})
        if 'leave_bonus' in adjustment.get('overrides', []):
            continue
        rules = updated_rates(before.get('calculation_policy', {}))
        row = pay.worksheet
        allowed = prorated_leave_minutes(
            int(before.get('leave_allowance_minutes', row.leave_allowance_minutes)),
            int(before['paid_days']), rules.get('month_days',30),
        )
        used = rounded_payroll_minutes(int(before['used_leave_minutes']))
        unused = max(0, allowed-used)
        rate = unused_leave_rate_rials(before.get('marital_status'), before.get('children_count', 0), rules)
        bonus = unused_leave_bonus_rials(unused,rate)
        old_bonus = Decimal(str(before['leave_bonus']))
        delta = bonus - old_bonus
        if (delta == 0 and Decimal(str(before.get('leave_hourly_rate_rials') or 0)) == rate
                and before.get('effective_leave_allowance_minutes') == allowed and before.get('unused_leave_minutes') == unused
                and rules == before.get('calculation_policy', {})):
            continue
        after = dict(before, effective_leave_allowance_minutes=allowed, used_leave_billed_minutes=used,
                     unused_leave_minutes=unused, leave_bonus=str(bonus), leave_hourly_rate_rials=str(rate))
        if 'calculation_policy' in before:
            after['calculation_policy'] = rules
        net = Decimal(str(before['total_salary'])) + delta
        after['total_bonus'] = str(Decimal(str(before['total_bonus'])) + delta)
        after['total_salary'] = after['preliminary_balance'] = str(net)
        if pay.completed_at and delta:
            original = adjustment.get('recorded_net')
            if original is None:
                original = str(before.get('commission_correction', {}).get('previous_net', before['total_salary'])).replace(',','')
            after['post_payment_adjustment'] = {**adjustment, 'recorded_net':original, 'difference':str(net-Decimal(original))}
        slip = build_payslip(row.user,after)
        if 'commission_correction' in before['generated_payslip']:
            slip['commission_correction'] = before['generated_payslip']['commission_correction']
        if 'post_payment_adjustment' in after:
            metadata = after['post_payment_adjustment']
            slip['post_payment_adjustment'] = {key:formatted(metadata[key]) for key in ('recorded_net','difference')}
        after['generated_payslip'] = slip
        AuditLog.objects.create(action='payroll_unused_leave_recalculated',object_type='payroll',object_id=str(row.pk),
                                metadata={'previous_snapshot':before,'payment_revision':pay.revision,'month':row.month})
        pay.snapshot = after
        pay.revision += 1
        pay.save(update_fields=['snapshot','revision','updated_at'])
        changed += 1
    return changed
