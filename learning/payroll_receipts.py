"""Receipt metadata for monthly payroll, including existing single-file records."""
from hashlib import sha256
from urllib.parse import urlencode


def receipt_entries(payment):
    stored = payment.receipt if payment else {}
    if not stored:
        return []
    primary = {key: value for key, value in stored.items() if key != 'additional'}
    return [primary, *stored.get('additional', [])]


def store_receipt_entries(entries):
    if len(entries) <= 1:
        return entries[0] if entries else {}
    return {**entries[0], 'additional': entries[1:]}


def receipt_id(entry):
    return sha256(entry['key'].encode()).hexdigest()[:24]


def receipt_links(payment, user_id, month):
    endpoint = f'/api/admin/personnel/payroll/{user_id}/payment/receipt/'
    return [
        {'id': identifier, 'name': entry['name'], 'mime': entry.get('mime', ''),
         'url': endpoint + '?' + urlencode({'month': month, 'receipt': identifier})}
        for entry in receipt_entries(payment)
        for identifier in [receipt_id(entry)]
    ]
