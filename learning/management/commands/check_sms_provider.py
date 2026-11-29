"""Read-only IPPanel connectivity/configuration check; never sends SMS."""
from urllib.parse import urlencode
from django.conf import settings
from django.core.management.base import BaseCommand,CommandError
from django.core.exceptions import ImproperlyConfigured
from learning.ippanel import api_request,SMSDeliveryError

class Command(BaseCommand):
    help='Verify the configured IPPanel sender and approved OTP pattern without sending SMS.'
    def handle(self,*args,**options):
        if not settings.IPPANEL_SENDER or not settings.IPPANEL_OTP_PATTERN:
            raise CommandError('Configure IPPANEL_SENDER and IPPANEL_OTP_PATTERN first.')
        try:
            patterns=api_request('/patterns?'+urlencode({'filter[code]':settings.IPPANEL_OTP_PATTERN,'per_page':10})).get('data')
            numbers=api_request('/number/numbers?page=1&per_page=100').get('data')
        except ImproperlyConfigured:
            raise CommandError('IPPanel credential is not configured.') from None
        except SMSDeliveryError as error:
            raise CommandError(f'IPPanel check failed ({error.reason}, HTTP {error.status or "unavailable"}). No SMS was sent.') from None
        if not isinstance(patterns,list) or not isinstance(numbers,list):
            raise CommandError('IPPanel returned an unexpected catalog response.')
        pattern=next((p for p in patterns if p.get('pattern_code')==settings.IPPANEL_OTP_PATTERN),None)
        if not pattern or pattern.get('pattern_status')!='active':
            raise CommandError('The configured OTP pattern is missing or not approved.')
        variables=[v.get('name') for v in (pattern.get('variable') or []) if isinstance(v,dict)]
        if variables!=[settings.IPPANEL_OTP_VARIABLE]:
            raise CommandError('The configured pattern must have exactly the configured OTP variable.')
        if not any(n.get('number')==settings.IPPANEL_SENDER for n in numbers):
            raise CommandError('The configured sender is not available in this account.')
        self.stdout.write(self.style.SUCCESS('IPPanel key, sender and approved OTP pattern verified. No SMS was sent.'))
