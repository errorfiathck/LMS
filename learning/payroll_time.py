from decimal import Decimal, ROUND_HALF_UP

UNUSED_LEAVE_HOURLY_RIALS = 13775000 // 20


def rounded_payroll_minutes(minutes):
    """Round the monthly total to the nearest half-hour, with ties rounded up."""
    return ((minutes + 15) // 30) * 30


def prorated_leave_minutes(monthly_minutes, paid_days, month_days=30):
    """Prorate a full 30-day allowance and round partial months to half-hours."""
    if paid_days >= month_days:
        return monthly_minutes
    step = month_days * 30
    half_hours = (monthly_minutes * paid_days + step // 2) // step
    return min(monthly_minutes, half_hours * 30)


def unused_leave_rate_rials(marital_status, children_count, policy=None):
    p = policy or {}
    if children_count >= 2:
        return Decimal(p.get('leave_two_children', UNUSED_LEAVE_HOURLY_RIALS))
    if marital_status == 'married':
        if children_count == 1:
            return Decimal(p.get('leave_one_child', UNUSED_LEAVE_HOURLY_RIALS))
        return Decimal(p.get('leave_married', UNUSED_LEAVE_HOURLY_RIALS))
    return Decimal(p.get('leave_single', UNUSED_LEAVE_HOURLY_RIALS))


def unused_leave_bonus_rials(unused_minutes, hourly_rate):
    return (hourly_rate * unused_minutes / 60).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
