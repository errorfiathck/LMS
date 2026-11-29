from datetime import date

from django.core.management.base import BaseCommand
from django.db import transaction

from learning.attendance_penalties import day_events, issue_fines, timely_receipt


class Command(BaseCommand):
    help = 'Preview or issue missing fines for verified live punches on a Tehran date.'

    def add_arguments(self, parser):
        parser.add_argument('day', type=date.fromisoformat)
        parser.add_argument('--apply', action='store_true')

    def handle(self, day, apply, **options):
        with transaction.atomic():
            eligible = [
                event for event in day_events(day).filter(attendance_at__isnull=False, user__isnull=False)
                # Recovery can restore attendance_at to a historical occurrence.
                # Freshness must use the immutable server receipt, not that restored time.
                if timely_receipt(event, event.received_at)
            ]
            due, created = issue_fines(day, eligible, apply=apply)
        self.stdout.write(f'{day}: {len(eligible)} verified live scans, {due} qualifying fines, {created} newly recorded.')
