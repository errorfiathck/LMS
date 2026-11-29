from decimal import Decimal, ROUND_HALF_UP


def rounded_payroll_minutes(minutes):
    """Round the monthly total to the nearest half-hour, with ties rounded up."""
    return ((minutes + 15) // 30) * 30


def prorated_leave_minutes(monthly_minutes, paid_days):
    """Prorate a full 30-day allowance and round partial months to half-hours."""
    if paid_days >= 30:
        return monthly_minutes
    half_hours = (monthly_minutes * paid_days + 450) // 900
    return min(monthly_minutes, half_hours * 30)


def unused_leave_rate_rials(marital_status, children_count):
    if children_count >= 2:
        return Decimal('1068777')
    if marital_status == 'married' and children_count == 1:
        return Decimal('1020337')
    return Decimal('930231') if marital_status == 'married' else Decimal('909397')


def unused_leave_bonus_rials(unused_minutes, hourly_rate):
    return (hourly_rate * unused_minutes / 60).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
