"""Payroll salary policy. Thresholds and rates are defined in rials."""
from decimal import Decimal, ROUND_HALF_UP

BASE_SALARY_RIALS = 5541850 * 30 + 30000000 + 22000000
CHILD_ALLOWANCE_RIALS = 16625550
MARRIAGE_ALLOWANCE_RIALS = 5000000
LABOR_BASE_RIALS = BASE_SALARY_RIALS
INSURANCE_RIALS = 16000000
PROGRESSIVE_BASE_RIALS = 150000000
MINIMUM_COMMISSION_SALES_RIALS = 500000000
ACADEMY_INSURANCE_THRESHOLD_RIALS = 1500000000
PROGRESSIVE_THRESHOLD_RIALS = 2300000000
SALES_BLOCK_RIALS = 500000000
BASE_SALARY_TOMANS = BASE_SALARY_RIALS // 10
CHILD_ALLOWANCE_TOMANS = CHILD_ALLOWANCE_RIALS // 10


def prorated_rials(monthly, paid_days, month_days=30):
    return (Decimal(monthly) * paid_days / month_days).quantize(Decimal('1'), rounding=ROUND_HALF_UP)


def family_allowance_rials(marital_status, children, paid_days, policy=None):
    p = policy or {}
    days = p.get('month_days', 30)
    return {
        'marital_allowance': prorated_rials(p.get('marriage', MARRIAGE_ALLOWANCE_RIALS) if marital_status == 'married' else 0, paid_days, days),
        'child_allowance': prorated_rials(min(children, p.get('child_cap', 2)) * p.get('child', CHILD_ALLOWANCE_RIALS), paid_days, days),
    }


def family_allowance(user, paid_days=30, policy=None):
    from .profile_models import UserProfile
    profile = UserProfile.objects.filter(user=user).first()
    children = (profile.children_count or 0) if profile else 0
    status = profile.marital_status if profile else ''
    allowances = family_allowance_rials(status, children, paid_days, policy)
    return {'marital_status': status,
            **{key: value / 10 for key, value in allowances.items()},
            'marital_allowance_adjustment': 0,
            'children_count': children,
            'child_allowance_per_child': Decimal((policy or {}).get('child', CHILD_ALLOWANCE_RIALS)) / 10}


def sales_compensation(total_sales, *, currency='toman', first_month=False, paid_days=30, policy=None):
    factor = 1 if currency == 'rial' else 10
    sales = Decimal(total_sales) * factor
    if sales < 0:
        raise ValueError('Sales cannot be negative')
    p = policy or {}
    blocks = []
    if first_month:
        band, commission = 'first_month', sales * Decimal(p.get('first_percent', 10)) / 100
    elif sales < p.get('minimum_sales', MINIMUM_COMMISSION_SALES_RIALS):
        band, commission = 'below_50m', Decimal(0)
    elif sales < p.get('middle_sales', ACADEMY_INSURANCE_THRESHOLD_RIALS):
        band, commission = 'four_percent', sales * Decimal(p.get('lower_percent', 4)) / 100
    elif sales <= p.get('progressive_sales', PROGRESSIVE_THRESHOLD_RIALS):
        band, commission = 'six_percent', sales * Decimal(p.get('middle_percent', 6)) / 100
    else:
        band, commission = 'progressive', Decimal(0)
        remaining = sales
        block_size = p.get('block_size', SALES_BLOCK_RIALS)
        rates = (25000000, 35000000, 50000000, 50000000, 50000000)
        # After ten rows, combine the rest at the same 20% rate.
        for index in range(1, 12):
            if not remaining:
                break
            portion = remaining if index == 11 else min(remaining, Decimal(block_size))
            rate = p.get(f'block_{min(index, 6)}', rates[index - 1] if index <= len(rates) else 100000000)
            # Price any partial block at that block’s own rate.
            amount = portion * rate / block_size
            blocks.append({'block': index, 'sales': int(portion / factor), 'commission': str(amount / factor)})
            commission += amount
            remaining -= portion
    premium = prorated_rials(p.get('insurance', INSURANCE_RIALS), paid_days, p.get('month_days', 30))
    academy = band == 'six_percent' and p.get('academy_insurance', True)
    waived = (first_month and p.get('first_month_waiver', True)) or academy or (band == 'progressive' and p.get('progressive_waiver', True))
    return {'commission': str((commission.quantize(Decimal('.01'), rounding=ROUND_HALF_UP) / factor)),
            'commission_band': band, 'commission_blocks': blocks,
            'employer_insurance': premium / factor if academy else 0,
            'insurance_deduction': 0 if waived else premium / factor,
            'insurance_waived': waived}


def effective_base_salary(configured_base, total_sales, *, currency='toman', first_month=False, policy=None):
    factor = 1 if currency == 'rial' else 10
    sales = total_sales * factor
    p = policy or {}
    if not first_month:
        if sales > p.get('progressive_sales', PROGRESSIVE_THRESHOLD_RIALS):
            return p.get('progressive_base', PROGRESSIVE_BASE_RIALS) // factor
        if p.get('minimum_sales', MINIMUM_COMMISSION_SALES_RIALS) <= sales < p.get('middle_sales', ACADEMY_INSURANCE_THRESHOLD_RIALS):
            return p.get('labor_base', LABOR_BASE_RIALS) // factor
    return configured_base
