"""Correct issued legacy base pay, marriage allowance and insurance."""
from decimal import Decimal

from django.db import transaction

from .models import AuditLog, PayrollPayment
from .payroll import bounds, details
from .payroll_compensation import (
    BASE_SALARY_RIALS, BASE_SALARY_TOMANS, family_allowance_rials,
    effective_base_salary, prorated_rials, sales_compensation,
)
from .payroll_payslips import build_payslip, formatted

PREVIOUS_BASE_RIALS = 223225500


def amount(snapshot, key):
    return Decimal(str(snapshot.get(key, 0)))


@transaction.atomic
def reconcile_legacy_rates(*, expected_count=None, apply=False):
    planned = []
    for payment in PayrollPayment.objects.select_for_update().select_related('worksheet__user').order_by('pk'):
        before = payment.snapshot
        if not {'total_sales', 'base_salary', 'total_salary', 'effective_base_salary'} <= before.keys():
            continue
        row = payment.worksheet
        month, start, end = bounds(row.month)
        current = details(row.user, month, start, end)
        first_month = before.get('first_month', current['first_month'])
        paid_days = before.get('paid_days', current['paid_days'])
        prorated = before.get('prorated', first_month)
        sales = amount(before, 'total_sales')
        configured = amount(before, 'base_salary')
        legacy_default = configured == PREVIOUS_BASE_RIALS
        if legacy_default:
            configured = Decimal(BASE_SALARY_RIALS)
        policy = sales_compensation(sales, currency='rial', first_month=first_month, paid_days=paid_days)
        adjustment = before.get('post_payment_adjustment', {})
        overrides = adjustment.get('overrides', [])
        base = amount(before, 'effective_base_salary')
        if 'effective_base_salary' not in overrides:
            base = prorated_rials(
                effective_base_salary(configured, sales, currency='rial', first_month=first_month)
                + amount(before, 'seniority_allowance'),
                paid_days if prorated or first_month else 30,
            )
        insurance = amount(before, 'insurance_deduction') if 'insurance_deduction' in overrides else Decimal(str(policy['insurance_deduction']))
        marital_status = before.get('marital_status', current['marital_status'])
        children = before.get('children_count', current['children_count'])
        family = family_allowance_rials(marital_status, children, paid_days)
        changes = {
            'base_salary': configured, 'effective_base_salary': base,
            'insurance_deduction': insurance, 'employer_insurance': Decimal(str(policy['employer_insurance'])),
            **family, 'marital_allowance_adjustment': Decimal(0),
        }
        reset_row_base = legacy_default and row.base_salary == PREVIOUS_BASE_RIALS // 10
        if not (reset_row_base or any(amount(before, k) != v for k, v in changes.items())
                or bool(before.get('insurance_waived')) != policy['insurance_waived']):
            continue
        after = {**before, **{key: str(value) for key, value in changes.items()}}
        after.update(first_month=first_month, paid_days=paid_days, prorated=prorated,
                     marital_status=marital_status, children_count=children, insurance_waived=policy['insurance_waived'])
        adjusted_base = base + family['marital_allowance'] + family['child_allowance']
        net = adjusted_base + amount(before, 'total_bonus') - insurance - amount(before, 'penalties') - amount(before, 'work_shortfall_deduction')
        after['adjusted_base_salary'] = str(adjusted_base)
        after['total_salary'] = after['preliminary_balance'] = str(net)
        if reset_row_base and before.get('revision') == row.revision:
            after['revision'] = row.revision + 1
        if payment.completed_at:
            original = adjustment.get('recorded_net')
            if original is None:
                original = str(before.get('commission_correction', {}).get('previous_net', before['total_salary'])).replace(',', '')
            after['post_payment_adjustment'] = {
                **adjustment, 'recorded_net': original, 'difference': str(net - Decimal(original)), 'overrides': overrides,
            }
        slip = build_payslip(row.user, after)
        if payment.completed_at:
            slip['post_payment_adjustment'] = {'recorded_net': formatted(original), 'difference': formatted(net - Decimal(original))}
        after['generated_payslip'] = slip
        planned.append((payment, before, after, reset_row_base))

    if (apply or expected_count is not None) and len(planned) != expected_count:
        raise ValueError(f'Expected {expected_count} legacy rate corrections, found {len(planned)}')
    if apply:
        for payment, before, after, reset_row_base in planned:
            row = payment.worksheet
            AuditLog.objects.create(
                action='payroll_legacy_rates_corrected', object_type='payroll', object_id=str(row.pk),
                metadata={'month': row.month, 'previous_snapshot': before, 'payment_revision': payment.revision,
                          'previous_row_base_salary': row.base_salary},
            )
            if reset_row_base:
                row.base_salary = BASE_SALARY_TOMANS
                row.revision += 1
                row.save(update_fields=['base_salary', 'revision', 'updated_at'])
            payment.snapshot = after
            payment.revision += 1
            payment.save(update_fields=['snapshot', 'revision', 'updated_at'])
    return len(planned)
