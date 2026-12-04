"""Explicit, audited policy reissues preserving the original payment evidence."""
import json
from decimal import Decimal
from django.core.serializers.json import DjangoJSONEncoder
from .models import AuditLog
from .payroll_compensation import effective_base_salary, family_allowance_rials, prorated_rials, sales_compensation
from .payroll_time import prorated_leave_minutes, rounded_payroll_minutes, unused_leave_rate_rials, unused_leave_bonus_rials
from .payroll_payslips import build_payslip


def refresh_paid_policy(pay, policy, actor):
    before=pay.snapshot
    after=dict(before)
    old=before.get('calculation_policy', {})
    number=lambda key, default=0: Decimal(str(before.get(key, default)))
    days=before.get('paid_days', old.get('month_days',30))
    if not before.get('prorated') and before.get('working_days_override') is None:
        days=policy['month_days']
    configured=number('base_salary')
    if configured==old.get('base',218255500):configured=Decimal(policy['base'])
    allowance=before.get('leave_allowance_minutes',old.get('leave_minutes',1200))
    if allowance==old.get('leave_minutes',1200):allowance=policy['leave_minutes']
    overrides=set(before.get('post_payment_adjustment',{}).get('overrides',[]))
    compensation=sales_compensation(number('total_sales'),currency='rial',first_month=before.get('first_month',False),paid_days=days,policy=policy)
    base=effective_base_salary(configured,number('total_sales'),currency='rial',first_month=before.get('first_month',False),policy=policy)
    seniority=number('seniority_allowance')
    if seniority==old.get('seniority',0):
        seniority=Decimal(policy['seniority'])
    base=prorated_rials(base+seniority,days,policy['month_days'])
    family=family_allowance_rials(before.get('marital_status',''),before.get('children_count',0),days,policy)
    leave=prorated_leave_minutes(allowance,days,policy['month_days'])
    remaining=max(0,leave-rounded_payroll_minutes(before.get('used_leave_minutes',0)))
    rate=unused_leave_rate_rials(before.get('marital_status',''),before.get('children_count',0),policy)
    calculated={**compensation,**family,'effective_base_salary':base,
        'leave_bonus':unused_leave_bonus_rials(remaining,rate),
        'work_shortfall_deduction':(Decimal(rounded_payroll_minutes(before.get('work_shortfall_minutes',0)))*policy['shortfall_hourly']/60).quantize(Decimal('1'))}
    for field,amount in [('leave_bonus_override_rials','leave_bonus'),('shortfall_override_rials','work_shortfall_deduction')]:
        if before.get(field) is not None:
            calculated[amount]=Decimal(str(before[field]))
    for key,value in calculated.items():
        if key not in overrides:after[key]=value
    after.update(calculation_policy=policy,base_salary=configured,seniority_allowance=seniority,paid_days=days,
        leave_allowance_minutes=allowance,effective_leave_allowance_minutes=leave,
        unused_leave_minutes=remaining,leave_hourly_rate_rials=str(rate),child_allowance_per_child=policy['child'])
    after['adjusted_base_salary']=sum(Decimal(str(after.get(k,0))) for k in ['effective_base_salary','child_allowance','marital_allowance'])
    after['total_bonus']=sum(Decimal(str(after.get(k,0))) for k in ['extra_bonus','commission','leave_bonus'])
    after['total_salary']=after['preliminary_balance']=after['adjusted_base_salary']+after['total_bonus']-sum(Decimal(str(after.get(k,0))) for k in ['penalties','insurance_deduction','work_shortfall_deduction','salary_advance'])
    prior=before.get('post_payment_adjustment',{})
    original=prior.get('recorded_net',before.get('commission_correction',{}).get('previous_net',before['total_salary']))
    original=str(original).replace(',','')
    after['post_payment_adjustment']={**prior,'recorded_net':original,'difference':str(after['total_salary']-Decimal(original)), 'overrides':sorted(overrides),'reason':'به‌روزرسانی تنظیمات حقوق و دستمزد'}
    after=json.loads(json.dumps(after,cls=DjangoJSONEncoder))
    after['generated_payslip']=build_payslip(pay.worksheet.user,after)
    AuditLog.objects.create(actor=actor,action='payroll_policy_reissued',object_type='payroll',object_id=str(pay.worksheet_id),metadata={'month':pay.worksheet.month,'previous_snapshot':before,'payment_revision':pay.revision})
    pay.snapshot=after;pay.revision+=1
    pay.save(update_fields=['snapshot','revision','updated_at'])
