"""Internal cancellation markers retain the immutable decision time and human note."""
from datetime import datetime

CANCELLED_APPROVED='cancelled_approved:'
CANCELLED_PENDING='cancelled_pending:'

def cancellation_end(end,reference,fallback):
    value=reference.removeprefix(CANCELLED_APPROVED).split('|',1)[0]
    try:
        stamp=datetime.fromisoformat(value)
        if stamp.tzinfo is None:return min(end,fallback)
        return min(end,stamp)
    except ValueError:return min(end,fallback)

def cancellation_note(reference):
    if not reference.startswith((CANCELLED_APPROVED,CANCELLED_PENDING)):return reference
    value=reference.removeprefix(CANCELLED_APPROVED).removeprefix(CANCELLED_PENDING)
    return value.split('|',1)[1] if '|' in value else value
