"""Audited progressive commission refresh for unpaid issued payroll only."""
import copy
from decimal import Decimal
from django.db import transaction
from .models import PayrollPayment,AuditLog
from .payroll_payslips import build_payslip

@transaction.atomic
def refresh_unpaid_progressive():
    updated=0
    for pay in PayrollPayment.objects.select_for_update().filter(completed_at__isnull=True).select_related('worksheet__user').order_by('pk'):
        before=copy.deepcopy(pay.snapshot)
        if 'total_salary' not in before:continue
        if before.get('currency','rial')!='rial':raise ValueError('Unexpected issued payroll currency')
        from .payroll_compensation import sales_compensation,PROGRESSIVE_BASE_RIALS
        policy=sales_compensation(Decimal(str(before.get('ai_sales',0)))+Decimal(str(before.get('trading_sales',0))),currency='rial',first_month=before.get('first_month',False),paid_days=before.get('paid_days',30))
        if policy['commission_band']!='progressive':continue
        from decimal import ROUND_HALF_UP
        days=Decimal(str(before.get('paid_days',30))) if before.get('prorated') else Decimal(30)
        if not days.is_finite() or not 0<=days<=31:raise ValueError('Invalid paid days')
        base=((Decimal(PROGRESSIVE_BASE_RIALS)+Decimal(str(before.get('seniority_allowance',0))))*days/30).quantize(Decimal('1'),rounding=ROUND_HALF_UP)
        previous_base=Decimal(str(before['effective_base_salary']))
        previous_commission=Decimal(str(before.get('commission',0)))
        commission=Decimal(policy['commission'])
        if base==previous_base and commission==previous_commission and before.get('commission_blocks')==policy['commission_blocks']:continue
        row=pay.worksheet
        was_current=before.get('revision')==row.revision
        row.revision+=1;row.save(update_fields=['revision','updated_at'])
        after=copy.deepcopy(before)
        after['effective_base_salary']=str(base)
        after['adjusted_base_salary']=str(base+Decimal(str(before.get('child_allowance',0)))-Decimal(str(before.get('marital_allowance_adjustment',0)))+Decimal(str(before.get('marital_allowance',0) if 'first_month' in before else 0)))
        after['commission']=policy['commission'];after['commission_blocks']=policy['commission_blocks']
        after['total_bonus']=str(Decimal(str(before['total_bonus']))+commission-previous_commission)
        after['total_salary']=str(Decimal(str(before['total_salary']))+base-previous_base+commission-previous_commission)
        after['preliminary_balance']=after['total_salary']
        if was_current:after['revision']=row.revision
        after['generated_payslip']=build_payslip(row.user,after)
        pay.snapshot=after;pay.revision+=1;pay.save(update_fields=['snapshot','revision','updated_at'])
        AuditLog.objects.create(action='payroll_progressive_corrected',object_type='payroll',object_id=str(row.pk),metadata={'progressive_fixed_rials':PROGRESSIVE_BASE_RIALS,'previous_snapshot':before,'payment_revision':pay.revision,'worksheet_revision':row.revision})
        updated+=1
    return updated
