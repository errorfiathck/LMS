"""Reissue a completed payroll snapshot without modifying the recorded transfer."""
from decimal import Decimal

from rest_framework import serializers

from .models import AuditLog
from .payroll import RewardInput
from .payroll_compensation import effective_base_salary, prorated_rials, sales_compensation
from .payroll_payslips import build_payslip, formatted
from .payroll_time import (prorated_leave_minutes, rounded_payroll_minutes,
                           unused_leave_bonus_rials, unused_leave_rate_rials)


SALES_FIELDS = ('ai_sales', 'trading_sales')

ADJUSTABLE_AMOUNTS = {
    'effective_base_salary': 1,
    'commission': 1,
    'leave_bonus': 1,
    'insurance_deduction': -1,
    'work_shortfall_deduction': -1,
}


class PaidAdjustmentInput(serializers.Serializer):
    payment_revision = serializers.IntegerField(min_value=0)
    reason = serializers.CharField(max_length=1000)
    leave_taken_override_minutes = serializers.IntegerField(min_value=0, max_value=44640, required=False, allow_null=True)
    work_shortfall_minutes = serializers.IntegerField(min_value=0, max_value=44640, required=False)
    rewards = RewardInput(many=True, required=False, max_length=100)
    bonus_title = serializers.CharField(max_length=200, required=False)
    bonus_amount = serializers.IntegerField(min_value=1, max_value=10000000000000, required=False)

    def get_fields(self):
        fields = super().get_fields()
        for key in SALES_FIELDS:
            fields[key] = serializers.IntegerField(min_value=0, max_value=10000000000000, required=False)
        for key in ADJUSTABLE_AMOUNTS:
            fields[key] = serializers.DecimalField(
                max_digits=16, decimal_places=2, min_value=Decimal(0),
                max_value=Decimal(10000000000000), required=False,
            )
        return fields

    def validate(self, data):
        unknown = set(self.initial_data) - self.fields.keys()
        if unknown:
            raise serializers.ValidationError('فیلد اصلاح حقوق معتبر نیست.')
        if any(data.get(key, 0) % 10 for key in SALES_FIELDS):
            raise serializers.ValidationError('مبلغ فروش باید مضرب ۱۰ ریال باشد.')
        if 'rewards' in data and ('bonus_title' in data or 'bonus_amount' in data):
            raise serializers.ValidationError('فهرست پاداش و پاداش جداگانه را هم‌زمان ارسال نکنید.')
        if ('bonus_title' in data) != ('bonus_amount' in data):
            raise serializers.ValidationError('عنوان و مبلغ پاداش را با هم وارد کنید.')
        for minutes, amount in [('leave_taken_override_minutes', 'leave_bonus'), ('work_shortfall_minutes', 'work_shortfall_deduction')]:
            if minutes in data and amount in data:
                raise serializers.ValidationError('برای هر مورد، دقیقه یا مبلغ را جداگانه اصلاح کنید.')
        return data


def adjust_paid_snapshot(payment, data, actor, *, first_month=False, automatic_leave_minutes=0):
    before = payment.snapshot
    if not {'total_salary', 'total_bonus', 'generated_payslip'} <= before.keys():
        raise serializers.ValidationError('فیش صادرشده برای اصلاح در دسترس نیست.')
    after = dict(before)
    metadata = before.get('post_payment_adjustment', {})
    overrides = set(metadata.get('overrides', []))
    changed = {}
    net = Decimal(str(before['total_salary']))
    bonus = Decimal(str(before['total_bonus']))
    automatic = {}
    for key in SALES_FIELDS:
        if key in data and Decimal(str(before.get(key, 0))) != data[key]:
            after[key] = str(data[key])
            changed[key] = after[key]
    if changed:
        total_sales = sum(Decimal(str(after.get(key, 0))) for key in SALES_FIELDS)
        previous_sales = Decimal(str(before['total_sales']))
        after['total_sales'] = str(total_sales)
        first_month = before.get('first_month', first_month)
        rules = before.get('calculation_policy', {})
        paid_days = before.get('paid_days', 30)
        previous_policy = sales_compensation(previous_sales, currency='rial', first_month=first_month, paid_days=paid_days, policy=rules)
        policy = sales_compensation(total_sales, currency='rial', first_month=first_month, paid_days=paid_days, policy=rules)
        after['commission_band'] = policy['commission_band']
        after['employer_insurance'] = policy['employer_insurance']
        after['insurance_waived'] = policy['insurance_waived']
        if 'commission' not in overrides and 'commission' not in data:
            automatic['commission'] = Decimal(policy['commission'])
            after['commission_blocks'] = policy['commission_blocks']
        if 'insurance_deduction' not in overrides and previous_policy['insurance_deduction'] != policy['insurance_deduction']:
            automatic['insurance_deduction'] = Decimal(str(policy['insurance_deduction']))
        configured_base = Decimal(str(before['base_salary']))
        old_base = effective_base_salary(configured_base, previous_sales, currency='rial', first_month=first_month, policy=rules)
        new_base = effective_base_salary(configured_base, total_sales, currency='rial', first_month=first_month, policy=rules)
        if 'effective_base_salary' not in overrides and new_base != old_base:
            automatic['effective_base_salary'] = prorated_rials(
                new_base + Decimal(str(before.get('seniority_allowance', 0))),
                paid_days if first_month or before.get('prorated') else rules.get('month_days', 30),
                rules.get('month_days', 30),
            )
    rules = before.get('calculation_policy', {})
    if 'leave_taken_override_minutes' in data:
        if after.pop('leave_bonus_override_rials', None) is not None:
            changed['leave_bonus_override_rials'] = None
        manual = data['leave_taken_override_minutes']
        approved = before.get('automatic_used_leave_minutes', automatic_leave_minutes)
        used = approved if manual is None else manual
        billed = rounded_payroll_minutes(used)
        allowance = before.get('effective_leave_allowance_minutes')
        if allowance is None:
            month_days = rules.get('month_days', 30)
            allowance = prorated_leave_minutes(before.get('leave_allowance_minutes', rules.get('leave_minutes', 1200)),
                                               before.get('paid_days', month_days), month_days)
        rate = before.get('leave_hourly_rate_rials')
        if rate is None:
            rate = unused_leave_rate_rials(before.get('marital_status'), before.get('children_count', 0), rules)
        remaining = max(0, allowance - billed)
        leave = {
            'leave_taken_override_minutes': manual, 'automatic_used_leave_minutes': approved,
            'leave_override_reason': data['reason'] if manual is not None else '',
            'leave_calculation_mode': 'automatic' if manual is None else 'manual',
            'used_leave_minutes': used, 'used_leave_billed_minutes': billed,
            'effective_leave_allowance_minutes': allowance, 'unused_leave_minutes': remaining,
            'leave_hourly_rate_rials': str(rate),
        }
        after.update(leave)
        changed.update({key: value for key, value in leave.items() if before.get(key) != value})
        automatic['leave_bonus'] = unused_leave_bonus_rials(remaining, Decimal(rate))
        if 'leave_bonus' in overrides:
            overrides.remove('leave_bonus')
            changed['leave_bonus_calculation'] = 'automatic'
    if 'work_shortfall_minutes' in data:
        if after.pop('shortfall_override_rials', None) is not None:
            changed['shortfall_override_rials'] = None
        minutes = data['work_shortfall_minutes']
        billed = rounded_payroll_minutes(minutes)
        shortfall = {'work_shortfall_minutes': minutes, 'work_shortfall_billed_minutes': billed}
        after.update(shortfall)
        changed.update({key: value for key, value in shortfall.items() if before.get(key) != value})
        automatic['work_shortfall_deduction'] = (
            Decimal(billed) * rules.get('shortfall_hourly', 907500) / 60
        ).quantize(Decimal('1'))
        if 'work_shortfall_deduction' in overrides:
            overrides.remove('work_shortfall_deduction')
            changed['work_shortfall_calculation'] = 'automatic'
    amounts = {**automatic, **data}
    for key, direction in ADJUSTABLE_AMOUNTS.items():
        if key not in amounts:
            continue
        value = amounts[key]
        previous = Decimal(str(before.get(key, 0)))
        if value == previous:
            continue
        delta = value - previous
        net += direction * delta
        if key in ('commission', 'leave_bonus'):
            bonus += delta
        if key == 'effective_base_salary' and 'adjusted_base_salary' in before:
            after['adjusted_base_salary'] = str(Decimal(str(before['adjusted_base_salary'])) + delta)
        if key == 'commission' and key in data:
            after['commission_blocks'] = []
        after[key] = str(value)
        changed[key] = after[key]
        if key in data:
            overrides.add(key)
    if 'rewards' in data or 'bonus_amount' in data:
        previous_total = Decimal(str(before.get('extra_bonus', 0)))
        previous_rewards = before.get('rewards')
        if previous_rewards is None:
            previous_rewards = [{'title': 'پاداش ثبت‌شده قبلی', 'amount': int(previous_total)}] if previous_total else []
        rewards = data.get('rewards')
        if rewards is None:
            rewards = [*previous_rewards, {'title': data['bonus_title'], 'amount': data['bonus_amount']}]
        total = sum(item['amount'] for item in rewards)
        if rewards != previous_rewards or total != previous_total:
            after['rewards'] = rewards
            after['extra_bonus'] = str(total)
            net += total - previous_total
            bonus += total - previous_total
            changed['rewards'] = rewards
    if not changed:
        raise serializers.ValidationError('برای ذخیره، مقداری را تغییر دهید یا پاداشی اضافه کنید.')
    after['total_bonus'] = str(bonus)
    after['total_salary'] = after['preliminary_balance'] = str(net)
    original_net = metadata.get('recorded_net')
    if original_net is None:
        prior = before.get('commission_correction', {}).get('previous_net')
        original_net = prior.replace(',', '') if prior is not None else str(before['total_salary'])
    after['post_payment_adjustment'] = {
        'recorded_net': original_net, 'difference': str(net - Decimal(original_net)),
        'overrides': sorted(overrides),
    }
    slip = build_payslip(payment.worksheet.user, after)
    slip['post_payment_adjustment'] = {
        'recorded_net': formatted(original_net), 'difference': formatted(net - Decimal(original_net)),
    }
    after['generated_payslip'] = slip
    AuditLog.objects.create(
        actor=actor, action='payroll_paid_adjusted', object_type='payroll', object_id=str(payment.worksheet_id),
        metadata={'month': payment.worksheet.month, 'payment_revision': payment.revision,
                  'reason': data['reason'], 'changed': changed, 'previous_snapshot': before},
    )
    payment.snapshot = after
    payment.revision += 1
    payment.save(update_fields=['snapshot', 'revision', 'updated_at'])
