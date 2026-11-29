"""Audited insurance refresh for unpaid issued payroll only."""
import copy
from decimal import Decimal
from django.db import transaction
from .models import PayrollPayment,AuditLog
from .payroll_payslips import build_payslip

@transaction.atomic
def refresh_unpaid_insurance():
    updated=0
    for pay in PayrollPayment.objects.select_for_update().filter(completed_at__isnull=True).select_related('worksheet__user').order_by('pk'):
        before=copy.deepcopy(pay.snapshot)
        if 'total_salary' not in before:continue
        if before.get('currency','rial')!='rial':raise ValueError('Unexpected issued payroll currency')
        from .payroll_compensation import sales_compensation, ACADEMY_INSURANCE_THRESHOLD_RIALS
        policy=sales_compensation(Decimal(str(before.get('ai_sales',0)))+Decimal(str(before.get('trading_sales',0))),currency='rial',first_month=before.get('first_month',False),paid_days=before.get('paid_days',30))
        deduction=Decimal(str(policy['insurance_deduction']))
        previous=Decimal(str(before.get('insurance_deduction',0)))
        if deduction==previous and before.get('insurance_waived')==policy['insurance_waived']:continue
        row=pay.worksheet
        was_current=before.get('revision')==row.revision
        row.revision+=1;row.save(update_fields=['revision','updated_at'])
        after=copy.deepcopy(before)
        after['insurance_deduction']=int(deduction)
        after['insurance_waived']=policy['insurance_waived']
        after['employer_insurance']=int(policy['employer_insurance'])
        after['total_salary']=str(Decimal(str(before['total_salary']))-deduction+previous)
        after['preliminary_balance']=after['total_salary']
        if was_current:after['revision']=row.revision
        after['generated_payslip']=build_payslip(row.user,after)
        pay.snapshot=after;pay.revision+=1;pay.save(update_fields=['snapshot','revision','updated_at'])
        AuditLog.objects.create(action='payroll_insurance_waiver_updated',object_type='payroll',object_id=str(row.pk),metadata={'waiver_sales_threshold_rials':ACADEMY_INSURANCE_THRESHOLD_RIALS,'previous_snapshot':before,'payment_revision':pay.revision,'worksheet_revision':row.revision})
        updated+=1
    return updated
