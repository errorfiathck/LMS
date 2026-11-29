from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.utils.module_loading import import_string
from learning.personnel_models import SMSOutbox
from learning.phones import normalize_phone_number

class Command(BaseCommand):
    help='Deliver pending personnel SMS. Ambiguous deliveries are retained for manual reconciliation, never blindly retried.'
    def add_arguments(self,parser):parser.add_argument('--limit',type=int,default=100)
    def handle(self,*args,**options):
        if not settings.PERSONNEL_SMS_SENDER:raise CommandError('Configure PERSONNEL_SMS_SENDER before processing broadcasts.')
        sender=import_string(settings.PERSONNEL_SMS_SENDER)
        count=0
        for _ in range(max(0,min(options['limit'],1000))):
            with transaction.atomic():
                row=SMSOutbox.objects.select_for_update(of=('self',)).filter(status='pending').select_related('broadcast','user').order_by('pk').first()
                if not row:break
                if not row.user.is_active or normalize_phone_number(row.user.username)!=row.phone:
                    row.status='cancelled';row.error='recipient_changed';row.save();continue
                row.status='sending';row.attempts+=1;row.save(update_fields=['status','attempts'])
            try:
                row.broadcast.refresh_from_db(fields=['body','title','audience'])
                message = row.broadcast.body if row.broadcast.audience.get('purpose') in ('account_registration','fine_recorded','member_bulk_sms') else row.broadcast.title+'\n'+row.broadcast.body
                sender(row.phone,message)
            except Exception:
                # Timeout can occur after provider acceptance. No automatic retry.
                row.status='uncertain';row.error='provider_result_requires_review'
            else:row.status='sent';row.sent_at=timezone.now();row.error='';count+=1
            row.save(update_fields=['status','sent_at','error'])
        self.stdout.write(f'Sent {count} messages. Inspect uncertain/sending rows before any manual reconciliation.')
