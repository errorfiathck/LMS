"""Correct unpaid attendance fines produced by the former default formula."""
from django.db import transaction
from django.utils import timezone

from .attendance_penalties import SOURCE
from .fine_notifications import sync_fine_alert
from .iranian_dates import jalali_string
from .models import AuditLog, PayrollPayment
from .personnel_models import PersonnelRecord

# The previous formula was used with both thresholds before flat-rate billing.
LEGACY_THRESHOLDS_MINUTES = (7, 8)
LEGACY_BASE_TOMANS = 32000
RATE_TOMANS = 4600
MANUAL_ACTIONS = ('fine_edit', 'fine_waive', 'fine_delete', 'personnel_record_updated')


@transaction.atomic
def correct_unpaid_tardiness(*, apply=False):
    completed = set(PayrollPayment.objects.filter(completed_at__isnull=False)
                    .values_list('worksheet__user_id', 'worksheet__month'))
    adjusted = set(AuditLog.objects.filter(action__in=MANUAL_ACTIONS).values_list('object_id', flat=True))
    fines = PersonnelRecord.objects.select_for_update().filter(
        source=SOURCE, kind='penalty', archived_at__isnull=True, minutes__gte=min(LEGACY_THRESHOLDS_MINUTES),
        reference__startswith='delay_seconds:',
    ).exclude(status__in=('pending', 'rejected')).order_by('pk')
    corrected = 0
    for fine in fines:
        month = jalali_string(fine.occurred_at)[:7]
        if (fine.user_id, month) in completed or str(fine.pk) in adjusted:
            continue
        seconds = fine.reference.removeprefix('delay_seconds:')
        if not seconds.isascii() or not seconds.isdecimal() or int(seconds) // 60 != fine.minutes:
            continue
        previous = fine.amount_minor
        thresholds = (
            threshold for threshold in LEGACY_THRESHOLDS_MINUTES
            if fine.minutes >= threshold
            and previous == (LEGACY_BASE_TOMANS + (fine.minutes - threshold) * RATE_TOMANS) * 100
        )
        threshold = next(thresholds, None)
        if threshold is None:
            continue
        corrected += 1
        if apply:
            amount = fine.minutes * RATE_TOMANS * 100
            PersonnelRecord.objects.filter(pk=fine.pk).update(amount_minor=amount, updated_at=timezone.now())
            fine.amount_minor = amount
            sync_fine_alert(fine, update_existing_only=True)
            AuditLog.objects.create(action='payroll_tardiness_rate_corrected', object_type='personnel_record',
                                    object_id=str(fine.pk), metadata={'month': month, 'minutes': fine.minutes, 'legacy_threshold_minutes': threshold,
                                    'before_minor': previous, 'after_minor': amount})
    return corrected
