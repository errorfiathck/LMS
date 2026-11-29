from pathlib import Path
from django.conf import settings
from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from learning.models import AuditLog, DirectMessage, OTPChallenge
from learning.phones import normalize_phone_number

class Command(BaseCommand):
    help = 'Permanently remove every account and associated user data, and create a single OTP administrator. Training content is retained.'
    def add_arguments(self, parser):
        parser.add_argument('--confirm-delete', action='store_true')
        parser.add_argument('--phone', required=True)
        parser.add_argument('--first-name', required=True)
        parser.add_argument('--last-name', required=True)
    def handle(self, *args, **options):
        if not options['confirm_delete']:
            raise CommandError('Explicit --confirm-delete is required. This deletes every user, including administrators.')
        phone=normalize_phone_number(options['phone'])
        if not phone or not options['first_name'].strip() or not options['last_name'].strip():
            raise CommandError('A valid phone number and full name are required.')
        # Message attachments contain user communications; course/script media are training content.
        media=list(DirectMessage.objects.exclude(audio_storage_key='').values_list('audio_storage_key',flat=True))
        removed=get_user_model().objects.count()
        if connection.vendor=='sqlite':
            with connection.cursor() as cursor: cursor.execute('PRAGMA secure_delete=ON')
        with transaction.atomic():
            Session.objects.all().delete()
            OTPChallenge.objects.all().delete()
            LogEntry.objects.all().delete()
            AuditLog.objects.all().delete()
            from learning.models import MemberBulkAction
            MemberBulkAction.objects.all().delete()
            get_user_model().objects.all().delete()
            user=get_user_model().objects.create_superuser(username=phone,password=None,first_name=options['first_name'].strip(),last_name=options['last_name'].strip(),is_active=True)
        root=Path(settings.VIDEO_ROOT).resolve()
        for key in media:
            path=(root/key).resolve()
            if root in path.parents and path.is_file(): path.unlink()
        credentials=Path(settings.BASE_DIR)/'.local-credentials.txt'
        credentials.unlink(missing_ok=True)
        if connection.vendor=='sqlite':
            with connection.cursor() as cursor:
                cursor.execute('VACUUM')
                cursor.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        self.stdout.write(self.style.SUCCESS(f'Removed {removed} accounts and associated user records. Created only administrator: {user.get_full_name()} ({phone}). Password disabled; use OTP.'))
