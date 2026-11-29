from django.core.management.base import BaseCommand
from learning.daily_stage_targets import process

class Command(BaseCommand):
    help = 'Evaluate elapsed Tehran days and issue deduplicated daily script milestone fines.'
    def handle(self, **options):
        self.stdout.write(f'Daily stage target fines issued: {process()}')
