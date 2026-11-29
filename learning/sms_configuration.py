"""Server-only provider credential loading. Never return these values from APIs."""
from pathlib import Path
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.views.decorators.debug import sensitive_variables

@sensitive_variables("key")
def pishgam_api_key():
    key=settings.PISHGAM_SMS_API_KEY.strip()
    if not key:
        try:
            key=Path(settings.PISHGAM_SMS_API_KEY_FILE).read_text(encoding='utf-8').strip()
        except (OSError,UnicodeError):
            raise ImproperlyConfigured('Pishgam SMS API credential is not configured.') from None
    if not key or any(c.isspace() for c in key):
        raise ImproperlyConfigured('Pishgam SMS API credential is invalid.')
    return key
