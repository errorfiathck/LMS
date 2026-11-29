"""Explicit pre-personnel administrator capabilities for existing feature fixtures."""
from .access import LEGACY
from .personnel_models import AdminAccess

def grant_legacy_admin(user):
    AdminAccess.objects.update_or_create(user=user,defaults={'grants':LEGACY.copy()})
