import time
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from learning.attendance_recovery import process_next

class Command(BaseCommand):
    help='Process audited attendance-history recovery jobs outside web workers.'
    def add_arguments(self,parser):
        parser.add_argument('--loop',action='store_true')
        parser.add_argument('--interval',type=int,default=3)
    def handle(self,**options):
        while True:
            close_old_connections()
            process_next()
            if not options['loop']:return
            time.sleep(max(1,options['interval']))
