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


def prorated_rials(monthly, paid_days):
    return (Decimal(monthly) * paid_days / 30).quantize(Decimal('1'), rounding=ROUND_HALF_UP)


def family_allowance(user):
    from .profile_models import UserProfile
    profile = UserProfile.objects.filter(user=user).first()
    children = (profile.children_count or 0) if profile else 0
    status = profile.marital_status if profile else ''
    return {'marital_status': status,
            'marital_allowance': MARRIAGE_ALLOWANCE_RIALS // 10 if status == 'married' else 0,
            'marital_allowance_adjustment': 0,
            'children_count': children,
            'child_allowance_per_child': CHILD_ALLOWANCE_TOMANS,
            'child_allowance': min(children, 2) * CHILD_ALLOWANCE_TOMANS}


def sales_compensation(total_sales, *, currency='toman', first_month=False, paid_days=30):
    factor = 1 if currency == 'rial' else 10
    sales = Decimal(total_sales) * factor
    if sales < 0:
        raise ValueError('Sales cannot be negative')
    blocks = []
    if first_month:
        band, commission = 'first_month', sales * Decimal('.10')
    elif sales < MINIMUM_COMMISSION_SALES_RIALS:
        band, commission = 'below_50m', Decimal(0)
    elif sales < ACADEMY_INSURANCE_THRESHOLD_RIALS:
        band, commission = 'four_percent', sales * Decimal('.04')
    elif sales <= PROGRESSIVE_THRESHOLD_RIALS:
        band, commission = 'six_percent', sales * Decimal('.06')
    else:
        band, commission = 'progressive', Decimal(0)
        remaining = sales
        rates = (25000000, 35000000, 50000000, 50000000, 50000000)
        # After ten rows, combine the rest at the same 20% rate.
        for index in range(1, 12):
            if not remaining:
                break
            portion = remaining if index == 11 else min(remaining, Decimal(SALES_BLOCK_RIALS))
            rate = rates[index - 1] if index <= len(rates) else 100000000
            # Price any partial block at that block’s own rate.
            amount = portion * rate / SALES_BLOCK_RIALS
            blocks.append({'block': index, 'sales': int(portion / factor), 'commission': str(amount / factor)})
            commission += amount
            remaining -= portion
    premium = prorated_rials(INSURANCE_RIALS, paid_days)
    waived = first_month or sales >= ACADEMY_INSURANCE_THRESHOLD_RIALS
    return {'commission': str((commission.quantize(Decimal('.01'), rounding=ROUND_HALF_UP) / factor)),
            'commission_band': band, 'commission_blocks': blocks,
            'employer_insurance': premium / factor if band == 'six_percent' else 0,
            'insurance_deduction': 0 if waived else premium / factor,
            'insurance_waived': waived}


def effective_base_salary(configured_base, total_sales, *, currency='toman', first_month=False):
    factor = 1 if currency == 'rial' else 10
    sales = total_sales * factor
    if not first_month:
        if sales > PROGRESSIVE_THRESHOLD_RIALS:
            return PROGRESSIVE_BASE_RIALS // factor
        if MINIMUM_COMMISSION_SALES_RIALS <= sales < ACADEMY_INSURANCE_THRESHOLD_RIALS:
            return LABOR_BASE_RIALS // factor
    return configured_base
