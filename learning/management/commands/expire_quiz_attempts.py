import time
from datetime import timedelta
from django.db.models import Q
from django.core.management.base import BaseCommand
from django.utils import timezone
from django.db import close_old_connections
from learning.models import QuizAttempt
from learning.quiz_flow import ABSENCE_GRACE_SECONDS, DISCONNECT_TOLERANCE_SECONDS, expire_attempt

class Command(BaseCommand):
    help='Finalize expired timed quizzes, including when the learner is offline.'
    def add_arguments(self,parser):
        parser.add_argument('--loop',action='store_true')
        parser.add_argument('--interval',type=int,default=5)
    def handle(self,*args,**options):
        try:
            while True:
                if options['loop']:close_old_connections()
                count=0
                try:
                    now = timezone.now()
                    away_cutoff = now - timedelta(seconds=ABSENCE_GRACE_SECONDS)
                    disconnect_cutoff = away_cutoff - timedelta(seconds=DISCONNECT_TOLERANCE_SECONDS)
                    due = (
                        Q(expires_at__lte=now)
                        | Q(away_since__lt=away_cutoff)
                        | Q(away_since__isnull=True, last_seen_at__lt=disconnect_cutoff)
                    )
                    ids = list(QuizAttempt.objects.filter(due, finished_at__isnull=True, resume_seconds__isnull=True).values_list('pk', flat=True)[:500])
                    count=sum(expire_attempt(pk) for pk in ids)
                    if count:self.stdout.write(f'Finalized {count} expired quizzes.')
                except Exception:
                    if not options['loop']:raise
                    self.stderr.write('Quiz deadline processing unavailable; will retry.')
                if not options['loop']:return
                time.sleep(max(1,options['interval']))
        except KeyboardInterrupt:return
