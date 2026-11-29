import time
from django.core.management.base import BaseCommand, CommandError
from learning.services import run_automation_rules

class Command(BaseCommand):
    help = "Evaluate enabled learning automation rules and create deduplicated in-app reminders."

    def add_arguments(self, parser):
        parser.add_argument("--interval", type=int, default=300, help="Seconds between evaluations; use --once for cron.")
        parser.add_argument("--once", action="store_true", help="Evaluate rules once and exit.")

    def handle(self, *args, **options):
        interval = options["interval"]
        if interval < 30:
            raise CommandError("--interval must be at least 30 seconds.")
        while True:
            from learning.profile_data import process_due_profiles
            penalties=process_due_profiles()
            if penalties:self.stdout.write(f"Recorded {penalties} profile completion penalty(s).")
            from django.core.management import call_command
            from datetime import timedelta
            from django.utils import timezone
            from learning.attendance_penalties import TZ
            today = timezone.now().astimezone(TZ).date()
            for day in (today - timedelta(days=1), today):
                call_command("reconcile_attendance_fines", day.isoformat(), "--apply", stdout=self.stdout)
            call_command("process_absence_penalties", stdout=self.stdout)
            from learning.missing_checkout import reconcile
            issued, cancelled = reconcile()
            if issued or cancelled:self.stdout.write(f'Missing checkout: {issued} issued, {cancelled} withdrawn.')
            created = run_automation_rules()
            self.stdout.write(self.style.SUCCESS(f"Created {created} notification(s).")) if created else self.stdout.write("No new notifications.")
            if options["once"]:
                return
            time.sleep(interval)
