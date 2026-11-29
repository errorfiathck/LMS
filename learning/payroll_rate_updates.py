"""Audited shortfall-rate refresh for unpaid issued payroll only."""
import copy
from decimal import Decimal
from django.db import transaction
from .models import PayrollPayment,AuditLog
from .payroll_payslips import build_payslip
from .payroll_time import rounded_payroll_minutes

SHORTFALL_HOURLY_RIALS=907500

@transaction.atomic
def refresh_unpaid_shortfall_rate():
    updated=0
    for pay in PayrollPayment.objects.select_for_update().filter(completed_at__isnull=True).select_related('worksheet__user').order_by('pk'):
        before=copy.deepcopy(pay.snapshot)
        if 'total_salary' not in before:continue
        if before.get('currency','rial')!='rial':raise ValueError('Unexpected issued payroll currency')
        minutes=Decimal(str(before.get('work_shortfall_minutes',pay.worksheet.work_shortfall_minutes)))
        if not minutes.is_finite() or minutes!=minutes.to_integral_value() or not 0<=minutes<=44640:raise ValueError('Invalid issued shortfall minutes')
        deduction=Decimal(rounded_payroll_minutes(int(minutes)))*SHORTFALL_HOURLY_RIALS/60
        previous=Decimal(str(before.get('work_shortfall_deduction',0)))
        if deduction==previous:continue
        row=pay.worksheet
        was_current=before.get('revision')==row.revision
        row.revision+=1;row.save(update_fields=['revision','updated_at'])
        after=copy.deepcopy(before)
        after['work_shortfall_billed_minutes']=rounded_payroll_minutes(int(minutes))
        after['work_shortfall_deduction']=str(deduction)
        after['total_salary']=str(Decimal(str(before['total_salary']))-deduction+previous)
        after['preliminary_balance']=after['total_salary']
        if was_current:after['revision']=row.revision
        after['generated_payslip']=build_payslip(row.user,after)
        pay.snapshot=after;pay.revision+=1;pay.save(update_fields=['snapshot','revision','updated_at'])
        AuditLog.objects.create(action='payroll_shortfall_rate_updated',object_type='payroll',object_id=str(row.pk),metadata={'hourly_rate_rials':SHORTFALL_HOURLY_RIALS,'previous_snapshot':before,'payment_revision':pay.revision,'worksheet_revision':row.revision})
        updated+=1
    return updated
