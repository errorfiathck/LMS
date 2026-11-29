"""Effective financial penalties after authorized personnel-ledger corrections.

Quiz attempts retain their original evidence. Archived ledger identities prevent
background deduplication from reissuing a penalty removed by a manager.
"""
from decimal import Decimal
from .personnel_models import PersonnelRecord


def effective_penalty_amounts(penalties):
    penalties=list(penalties)
    keys=[str(p.pk) for p in penalties]
    rows={row.external_id:row for row in PersonnelRecord.objects.filter(source='learning_penalty',external_id__in=keys)}
    amounts={}
    for penalty in penalties:
        row=rows.get(str(penalty.pk))
        amounts[penalty.pk]=(row.amount or Decimal(0)) if row and row.archived_at is None and row.status!='rejected' else Decimal(0) if row else Decimal(penalty.amount_tomans)
    return amounts


def effective_penalty_amount(penalty):
    return effective_penalty_amounts([penalty])[penalty.pk]
