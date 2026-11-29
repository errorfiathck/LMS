"""Reissue completed payslips after a commission correction and retain the original ledger."""
from decimal import Decimal

from django.db import transaction

from .models import AuditLog, PayrollPayment
from .payroll import bounds, details, rial_response, settled_display
from .payroll_compensation import sales_compensation
from .payroll_payslips import build_payslip, formatted


@transaction.atomic
def correct_completed_commissions(month, *, expected_count, apply=False):
    month, start, end = bounds(month)
    payments = PayrollPayment.objects.select_for_update().filter(
        worksheet__month=month, completed_at__isnull=False,
    ).select_related('worksheet__user').order_by('pk')
    corrections = []
    for payment in payments:
        user = payment.worksheet.user
        before = payment.snapshot
        if 'commission_correction' in before:
            continue
        current = rial_response(details(user, month, start, end))
        review = settled_display(current, payment, 'rial').get('settled_commission_review')
        if review is None:
            continue
        delta = -Decimal(review['issued_minus_policy'])
        after = dict(before)
        policy = sales_compensation(
            Decimal(before['total_sales']), currency='rial',
            first_month=before.get('first_month', current['first_month']),
        )
        after['commission'] = policy['commission']
        after['commission_band'] = policy['commission_band']
        after['commission_blocks'] = policy['commission_blocks']
        after['total_bonus'] = str(Decimal(before['total_bonus']) + delta)
        after['total_salary'] = str(Decimal(before['total_salary']) + delta)
        after['preliminary_balance'] = after['total_salary']
        after['commission_correction'] = {
            'previous_net': formatted(before['total_salary']),
            'commission_change': formatted(delta),
        }
        slip = build_payslip(user, after)
        slip['commission_correction'] = after['commission_correction']
        after['generated_payslip'] = slip
        corrections.append((payment, before, after))
    if len(corrections) != expected_count:
        raise ValueError(f'Expected {expected_count} commission corrections, found {len(corrections)}')
    if apply:
        for payment, before, after in corrections:
            AuditLog.objects.create(
                action='payroll_commission_payslip_corrected',
                object_type='payroll',
                object_id=str(payment.worksheet_id),
                metadata={'month': month, 'payment_revision': payment.revision, 'previous_snapshot': before},
            )
            payment.snapshot = after
            payment.revision += 1
            payment.save(update_fields=['snapshot', 'revision', 'updated_at'])
    return len(corrections)


@transaction.atomic
def reconcile_issued_sales_pay(*, expected_count, apply=False, progressive_commission_only=False):
    """Reconcile progressive fixed pay and commission on issued records."""
    from .payroll_compensation import PROGRESSIVE_BASE_RIALS, prorated_rials

    corrections = []
    payments = PayrollPayment.objects.select_for_update().select_related('worksheet__user').order_by('pk')
    for payment in payments:
        before = payment.snapshot
        if not {'total_sales', 'effective_base_salary', 'commission'} <= before.keys():
            continue
        row = payment.worksheet
        month, start, end = bounds(row.month)
        current = details(row.user, month, start, end)
        policy = sales_compensation(
            Decimal(str(before['total_sales'])), currency='rial',
            first_month=before.get('first_month', current['first_month']),
        )
        progressive = policy['commission_band'] == 'progressive'
        if progressive_commission_only and not progressive:
            continue
        old_base = Decimal(str(before['effective_base_salary']))
        old_commission = Decimal(str(before['commission']))
        base = old_base
        commission = old_commission
        overrides = before.get('post_payment_adjustment', {}).get('overrides', [])
        if not progressive_commission_only and payment.completed_at and progressive and 'effective_base_salary' not in overrides:
            days = before['paid_days'] if before.get('prorated') else 30
            base = prorated_rials(PROGRESSIVE_BASE_RIALS + Decimal(str(before.get('seniority_allowance', 0))), days)
        if (progressive or not payment.completed_at) and 'commission' not in overrides:
            commission = Decimal(policy['commission'])
        base_change = base - old_base
        commission_change = commission - old_commission
        if base_change == commission_change == 0:
            continue
        after = dict(before)
        after['effective_base_salary'] = str(base)
        after['commission'] = str(commission)
        after['commission_band'] = policy['commission_band']
        if 'commission' not in overrides:
            after['commission_blocks'] = policy['commission_blocks']
        if 'adjusted_base_salary' in before:
            after['adjusted_base_salary'] = str(Decimal(str(before['adjusted_base_salary'])) + base_change)
        after['total_bonus'] = str(Decimal(str(before['total_bonus'])) + commission_change)
        after['total_salary'] = str(Decimal(str(before['total_salary'])) + base_change + commission_change)
        after['preliminary_balance'] = after['total_salary']
        correction = dict(before.get('commission_correction', {
            'previous_net': formatted(before['total_salary']),
        }))
        previous_change = Decimal(correction.get('commission_change', '0').replace(',', ''))
        correction['commission_change'] = formatted(previous_change + commission_change)
        if base_change:
            correction['base_change'] = formatted(base_change)
        after['commission_correction'] = correction
        slip = build_payslip(row.user, after)
        slip['commission_correction'] = correction
        if 'post_payment_adjustment' in after:
            adjustment = dict(after['post_payment_adjustment'])
            difference = Decimal(after['total_salary']) - Decimal(adjustment['recorded_net'])
            adjustment['difference'] = str(difference)
            after['post_payment_adjustment'] = adjustment
            slip = build_payslip(row.user, after)
            slip['commission_correction'] = correction
            slip['post_payment_adjustment'] = {
                'recorded_net': formatted(adjustment['recorded_net']), 'difference': formatted(difference),
            }
        after['generated_payslip'] = slip
        corrections.append((payment, before, after))

    if (apply or expected_count is not None) and len(corrections) != expected_count:
        raise ValueError(f'Expected {expected_count} salary corrections, found {len(corrections)}')
    if apply:
        for payment, before, after in corrections:
            AuditLog.objects.create(
                action='payroll_sales_policy_corrected',
                object_type='payroll',
                object_id=str(payment.worksheet_id),
                metadata={'month': payment.worksheet.month, 'payment_revision': payment.revision, 'previous_snapshot': before},
            )
            payment.snapshot = after
            payment.revision += 1
            payment.save(update_fields=['snapshot', 'revision', 'updated_at'])
    return len(corrections)
