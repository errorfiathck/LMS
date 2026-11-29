import time
from django.core.management import call_command
from django.core.management.base import BaseCommand

class Command(BaseCommand):
    help='Process personnel SMS outbox continuously. Provider failures are retained for reconciliation.'
    def add_arguments(self,parser):parser.add_argument('--interval',type=int,default=15)
    def handle(self,*args,**options):
        try:
            while True:
                try:call_command('process_personnel_sms',limit=100,stdout=self.stdout)
                except Exception:
                    # Do not print provider credentials, message contents or phone numbers.
                    self.stderr.write('Personnel SMS processing unavailable; pending rows retained. Check server configuration/database.')
                time.sleep(max(5,options['interval']))
        except KeyboardInterrupt:return
