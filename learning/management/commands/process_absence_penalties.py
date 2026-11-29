from datetime import datetime, time, timedelta

from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from learning.attendance_penalties import TZ, day_events
from learning.attendance_report import current_policy
from learning.models import ClockIdentity
from learning.personnel_models import PersonnelRecord as Record


class Command(BaseCommand):
    help = 'Issue one absence fine after each Tehran workday closes.'

    def handle(self, **options):
        now = timezone.now().astimezone(TZ)
        policy = current_policy()
        if not policy.absence_effective_date or not policy.absence_penalty_tomans:
            return
        last = now.date() if now.time() >= time(18, 10) else now.date()-timedelta(days=1)
        day = policy.absence_effective_date
        issued = 0
        while day <= last:
            from learning.attendance_holidays import is_holiday
            if is_holiday(day):
                day += timedelta(days=1)
                continue
            start = datetime.combine(day, time.min, TZ)
            end = start + timedelta(days=1)
            events = list(day_events(day))
            # A day with no device intake cannot establish who was absent.
            if not events:
                day += timedelta(days=1)
                continue
            mappings = {(m.source,m.serial_number,m.enrollid):m.user_id for m in ClockIdentity.objects.all()}
            present = {e.user_id or mappings.get((e.source,e.serial_number,e.enrollid)) for e in events}
            users = get_user_model().objects.filter(is_active=True,date_joined__lt=end,clockidentity__isnull=False).exclude(
                pk__in=policy.absence_exempt_users.values('pk')).distinct()
            for user in users:
                if user.pk in present:
                    continue
                with transaction.atomic():
                    from learning.leave_requests import locked_policy
                    locked_policy()
                    get_user_model().objects.select_for_update().get(pk=user.pk)
                    from learning.attendance_suspension import suspended_user_ids
                    if is_holiday(day) or user.pk in suspended_user_ids(day):
                        continue
                    if Record.objects.filter(user=user,kind='leave',archived_at__isnull=True,
                            status__in=['pending','approved'],occurred_at__lt=end,ended_at__gt=start).exists():
                        continue
                    if Record.objects.filter(user=user,kind='attendance',archived_at__isnull=True,
                            status__in=['active','approved','closed'],occurred_at__lt=end,ended_at__gt=start).exists():
                        continue
                    _, created = Record.objects.get_or_create(source='attendance_absence',
                        external_id=f'{user.pk}:{day}',defaults={
                            'user':user,'kind':'penalty','title':'جریمه غیبت بدون مرخصی',
                            'occurred_at':datetime.combine(day,time(18),TZ),
                            'amount_minor':policy.absence_penalty_tomans*100,
                            'details':f'غیبت در تاریخ {day} بدون ثبت مرخصی.',
                        })
                    issued += created
            day += timedelta(days=1)
        self.stdout.write(f'Absence fines created: {issued}')
