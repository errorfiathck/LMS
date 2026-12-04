from .payroll_receipts import receipt_links
"""Monthly payroll worksheet using the confirmed salary and sales policy."""
from datetime import datetime,time,timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q,Sum
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from .models import PayrollMonth,PayrollPayment,ClockIdentity,AuditLog
from .personnel_models import PersonnelRecord,Team,TeamMembership
from .personnel import require
from .iranian_dates import parse_jalali,TEHRAN
from .payroll_settings import DEFAULTS, policy_values
from .payroll_time import rounded_payroll_minutes, prorated_leave_minutes, unused_leave_rate_rials, unused_leave_bonus_rials
from .payroll_compensation import family_allowance, sales_compensation, effective_base_salary, prorated_rials


def bounds(value):
    try:
        y,m=map(int,value.replace('-','/').split('/'))
    except (ValueError,AttributeError):raise serializers.ValidationError({'month':'ماه را به شکل 1405/08 وارد کنید.'})
    start=parse_jalali(f'{y}/{m}/01').replace(hour=0)
    end=parse_jalali(f'{y+1 if m==12 else y}/{1 if m==12 else m+1}/01').replace(hour=0)
    return f'{y:04}/{m:02}',start,end


class RewardInput(serializers.Serializer):
    title=serializers.CharField(max_length=200)
    amount=serializers.IntegerField(min_value=0,max_value=10000000000000)

class Input(serializers.ModelSerializer):
    rewards=RewardInput(many=True,required=False,max_length=100)
    leave_bonus_override_rials=serializers.IntegerField(min_value=0,max_value=10**13,required=False,allow_null=True)
    shortfall_override_rials=serializers.IntegerField(min_value=0,max_value=10**13,required=False,allow_null=True)
    revision=serializers.IntegerField(min_value=0)
    additional_penalty=serializers.IntegerField(min_value=0,max_value=1000000000000,default=0)
    penalty_reason=serializers.CharField(max_length=2000,allow_blank=True,default='')
    class Meta:
        model=PayrollMonth
        fields=['leave_bonus_override_rials','shortfall_override_rials','rewards','working_days_override','seniority_allowance','work_shortfall_minutes','revision','base_salary','ai_sales','trading_sales','extra_bonus','leave_allowance_minutes','leave_day_minutes','leave_day_bonus','leave_taken_override_minutes','leave_override_reason','notes','additional_penalty','penalty_reason']
        extra_kwargs={key:{'min_value':0,'max_value':1000000000000} for key in ['seniority_allowance','base_salary','ai_sales','trading_sales','extra_bonus','leave_day_bonus']}
        extra_kwargs.update({'working_days_override':{'min_value':0,'max_value':31,'allow_null':True,'required':False},'work_shortfall_minutes':{'min_value':0,'max_value':44640},'leave_day_minutes':{'min_value':1,'max_value':1440},'leave_allowance_minutes':{'min_value':0,'max_value':44640},'notes':{'max_length':10000},'leave_taken_override_minutes':{'min_value':0,'max_value':44640,'allow_null':True,'required':False},'leave_override_reason':{'max_length':2000}})
    def validate(self,data):
        if data.get('additional_penalty') and not data.get('penalty_reason','').strip():
            raise serializers.ValidationError({'penalty_reason':'علت جریمه افزوده‌شده را وارد کنید.'})
        override=data.get('leave_taken_override_minutes',getattr(self.instance,'leave_taken_override_minutes',None))
        reason=data.get('leave_override_reason',getattr(self.instance,'leave_override_reason','')).strip()
        if override is not None and not reason:
            raise serializers.ValidationError({'leave_override_reason':'علت اصلاح دستی مرخصی را وارد کنید.'})
        if 'leave_taken_override_minutes' in data and override is None:data['leave_override_reason']=''
        return data


def records(user,start,end):
    return PersonnelRecord.objects.filter(user=user,occurred_at__gte=start,occurred_at__lt=end,archived_at__isnull=True).exclude(status__in=['pending','rejected'])


def details(user,month,start,end,policy=None):
    policy = policy if policy is not None else policy_values(month)
    row=PayrollMonth.objects.filter(user=user,month=month).first() or PayrollMonth(user=user,month=month,base_salary=policy['base']//10,seniority_allowance=Decimal(policy['seniority'])/10,leave_allowance_minutes=policy['leave_minutes'])
    fines=list(records(user,start,end).filter(kind='penalty').order_by('occurred_at'))
    penalty_minor=sum(r.amount_minor or 0 for r in fines)
    leaves=PersonnelRecord.objects.filter(user=user,kind='leave',archived_at__isnull=True,status__in=['approved','closed'],occurred_at__lt=end,ended_at__gt=start).select_related('user')
    from .leave_requests import used_leave_minutes,is_cancelled
    # Existing leave accounting credits early returns and cancelled approvals.
    usable=[r for r in leaves if r.status=='approved' or r.reference.startswith('cancelled_approved:')]
    used=0
    for r in usable:
        consumed=used_leave_minutes([r])
        span=(r.ended_at-r.occurred_at).total_seconds()
        overlap=max(0,(min(end,r.ended_at)-max(start,r.occurred_at)).total_seconds())
        used += round(consumed*overlap/span) if span>0 else 0
    automatic_used=max(0,used)
    used=row.leave_taken_override_minutes if row.leave_taken_override_minutes is not None else automatic_used
    joined=user.date_joined.astimezone(TEHRAN).date()
    first_month=start.date()<=joined<end.date()
    month_days = policy['month_days']
    automatic_paid_days=min(month_days,(end.date()-joined).days) if first_month else month_days
    from .attendance_suspension import suspension_days
    suspended_days=suspension_days(user,max(start.date(),joined),end.date())
    automatic_paid_days=max(0,automatic_paid_days-suspended_days)
    paid_days=row.working_days_override if row.working_days_override is not None else automatic_paid_days
    prorated=first_month or suspended_days>0 or row.working_days_override is not None
    leave_allowance=prorated_leave_minutes(row.leave_allowance_minutes,paid_days,month_days)
    remaining=max(0,leave_allowance-rounded_payroll_minutes(used))
    family=family_allowance(user, paid_days, policy)
    hourly_leave_rate=unused_leave_rate_rials(family['marital_status'],family['children_count'], policy)
    leave_bonus=(Decimal(row.leave_bonus_override_rials) if row.leave_bonus_override_rials is not None
                 else unused_leave_bonus_rials(remaining,hourly_leave_rate))/10
    from .attendance_penalties import day_events,can_clock_in,SOURCE,RETURN_SOURCE
    from .attendance_holidays import is_holiday
    from .leave_state import cancellation_end
    from .attendance_report import current_policy
    attendance_policy=current_policy();late=[]
    links=Q(user_id=user.pk)
    for link in ClockIdentity.objects.filter(user=user):
        links|=Q(user__isnull=True,source=link.source,serial_number=link.serial_number,enrollid=link.enrollid)
    day=start.date()
    while day<end.date():
        event=day_events(day).filter(links).first()
        if event and not is_holiday(day):
            entry=event.effective_at.astimezone(TEHRAN)
            from .attendance_schedule import hours
            shift=datetime.combine(day,hours(attendance_policy,day,user)[0],TEHRAN)
            seconds=max(0,int((entry-shift).total_seconds()))
            if can_clock_in(entry) and seconds>=attendance_policy.late_threshold_minutes*60 and seconds>0:
                covered_until=shift
                for r in sorted(usable,key=lambda r:r.occurred_at):
                    leave_end=cancellation_end(r.ended_at,r.reference,r.updated_at) if r.status=='closed' else r.ended_at
                    if r.occurred_at<=covered_until and leave_end>covered_until:covered_until=leave_end
                covered=covered_until>=entry
                late.append({'day':day.isoformat(),'entry':entry.isoformat(),'minutes':seconds//60,'with_leave':covered})
        day+=timedelta(days=1)
    try:iban=user.personal_profile.bank_account
    except AttributeError:
        from .profile_models import UserProfile
        iban=UserProfile.objects.filter(user=user).values_list('bank_account',flat=True).first() or ''
    from .sheba import sheba_bank
    bank_name=sheba_bank(iban)['name']
    sales=row.ai_sales+row.trading_sales
    compensation=sales_compensation(sales,first_month=first_month,paid_days=paid_days,policy=policy)
    fixed_base=effective_base_salary(row.base_salary,sales,first_month=first_month,policy=policy)
    monthly_base=fixed_base+Decimal(row.seniority_allowance).normalize()
    effective_base=prorated_rials(monthly_base*10,paid_days,month_days)/10 if prorated else Decimal(monthly_base)
    adjusted_base=effective_base+family['child_allowance']+family['marital_allowance']
    extra_bonus = row.extra_bonus
    if row.rewards is not None:
        # Item amounts are stored in rials. The legacy scalar stores whole tomans.
        extra_bonus = Decimal(sum(item['amount'] for item in row.rewards)) / 10
    total_bonus = extra_bonus + Decimal(leave_bonus) + Decimal(compensation['commission'])
    shortfall=(Decimal(rounded_payroll_minutes(row.work_shortfall_minutes))*Decimal(policy['shortfall_hourly'])/60).quantize(Decimal('1'))/10
    if row.shortfall_override_rials is not None:
        shortfall=Decimal(row.shortfall_override_rials)/10
    total_salary=adjusted_base+total_bonus-Decimal(penalty_minor)/100-Decimal(compensation['insurance_deduction'])-shortfall
    values={key:getattr(row,key) for key in Input.Meta.fields if hasattr(row,key)}
    for key in ('leave_bonus_override_rials','shortfall_override_rials'):
        if values[key] is None:del values[key]
    values['extra_bonus'] = extra_bonus
    return {**values,**family,**compensation,'calculation_policy':policy,'first_month':first_month,'suspended_days':suspended_days,'automatic_paid_days':automatic_paid_days,'prorated':prorated,'paid_days':paid_days,'registration_date':joined.isoformat(),'work_shortfall_deduction':str(shortfall),'effective_base_salary':effective_base,'adjusted_base_salary':adjusted_base,'id':user.pk,'name':user.get_full_name() or user.username,'phone':user.username,'active':user.is_active,'month':month,
        'saved':bool(row.pk),'iban':iban,'bank_name':bank_name,'teams':list(Team.objects.filter(memberships__user=user,memberships__ended_at__isnull=True,deleted_at__isnull=True).values_list('name',flat=True).distinct()),
        'penalties':str(Decimal(penalty_minor)/100),'penalty_records':[{'id':str(r.pk),'title':r.title,'reason':r.details,'amount':str(r.amount or 0),'date':r.occurred_at,
            'late_minutes':r.minutes if r.source in {SOURCE,RETURN_SOURCE} else None} for r in fines],
        'total_sales':row.ai_sales+row.trading_sales,'automatic_used_leave_minutes':automatic_used,'leave_calculation_mode':'manual' if row.leave_taken_override_minutes is not None else 'automatic','used_leave_minutes':used,'effective_leave_allowance_minutes':leave_allowance,'unused_leave_minutes':remaining,'leave_hourly_rate_rials':str(hourly_leave_rate),'leave_bonus':leave_bonus,
        'total_bonus':str(total_bonus),'total_salary':str(total_salary),'preliminary_balance':str(total_salary),
        'work_shortfall_billed_minutes':rounded_payroll_minutes(row.work_shortfall_minutes),
        'used_leave_billed_minutes':rounded_payroll_minutes(used),'formula_pending':False,'lateness':late,'late_with_leave':sum(r['with_leave'] for r in late),'late_without_leave':sum(not r['with_leave'] for r in late)}


MONEY_FIELDS={'marital_allowance','marital_allowance_adjustment','seniority_allowance','work_shortfall_deduction','effective_base_salary','insurance_deduction','base_salary','ai_sales','trading_sales','extra_bonus','leave_day_bonus','additional_penalty',
    'penalties','child_allowance_per_child','child_allowance','adjusted_base_salary','total_sales',
    'leave_bonus','total_bonus','preliminary_balance','total_salary','commission','employer_insurance'}


def rial_response(data):
    result=dict(data)
    for key in MONEY_FIELDS & result.keys():
        amount=Decimal(str(result[key]))*10
        result[key]=str(int(amount)) if key=='seniority_allowance' else str(amount)
    result['currency']='rial'
    if 'results' in result:
        result['results']=[rial_response(row) for row in result['results']]
    if 'penalty_records' in result:
        result['penalty_records']=[{**row,'amount':str(Decimal(row['amount'])*10)} for row in result['penalty_records']]
    if 'total_sales' in result:
        # Use the same policy and workday inputs for both API currencies.
        result.update(sales_compensation(Decimal(result['total_sales']),currency='rial',
            first_month=result['first_month'],paid_days=result['paid_days'],policy=result.get('calculation_policy')))
        result['adjusted_base_salary']=str(Decimal(result['effective_base_salary'])+Decimal(result['child_allowance'])+Decimal(result['marital_allowance']))
        result['total_bonus']=str(Decimal(result['extra_bonus'])+Decimal(result['leave_bonus'])+Decimal(result['commission']))
        result['total_salary']=str(Decimal(result['adjusted_base_salary'])+Decimal(result['total_bonus'])-Decimal(result['penalties'])-Decimal(result['insurance_deduction'])-Decimal(result.get('work_shortfall_deduction',0)))
        result['preliminary_balance']=result['total_salary']
    return result


def settled_display(data,pay,currency):
    """Keep settled financial figures identical to the issued payment snapshot."""
    if not pay or not pay.completed_at:return data
    result=dict(data)
    fields=MONEY_FIELDS|{'first_month','work_shortfall_minutes','paid_days','working_days_override','prorated','rewards','commission_band','commission_blocks','insurance_waived','children_count','marital_status','used_leave_minutes','unused_leave_minutes','leave_taken_override_minutes','leave_override_reason','automatic_used_leave_minutes','leave_calculation_mode'}
    for key in fields & pay.snapshot.keys():
        value=pay.snapshot[key]
        if currency=='toman' and key in MONEY_FIELDS:value=str(Decimal(str(value))/10)
        elif currency=='toman' and key=='commission_blocks':value=[{**item,'sales':str(Decimal(str(item['sales']))/10),'commission':str(Decimal(str(item['commission']))/10)} for item in value]
        result[key]=value
    snapshot = pay.snapshot
    result['calculation_policy'] = snapshot.get('calculation_policy', DEFAULTS)
    result['paid_adjustment_revision'] = pay.revision
    adjustment = snapshot.get('post_payment_adjustment')
    if adjustment:
        factor = 1 if currency == 'rial' else 10
        result['post_payment_difference'] = str(Decimal(adjustment['difference']) / factor)
    if {'total_sales', 'commission'} <= snapshot.keys() and 'commission' not in (adjustment or {}).get('overrides', []):
        policy_commission = Decimal(sales_compensation(
            Decimal(str(snapshot['total_sales'])), currency='rial',
            first_month=result['first_month'], policy=result['calculation_policy'],
        )['commission'])
        issued_commission = Decimal(str(snapshot['commission']))
        if policy_commission != issued_commission:
            factor = 1 if currency == 'rial' else 10
            result['settled_commission_review'] = {
                'policy_amount': str(policy_commission / factor),
                'issued_minus_policy': str((issued_commission - policy_commission) / factor),
            }
    for billed,raw in [('work_shortfall_billed_minutes','work_shortfall_minutes'),('used_leave_billed_minutes','used_leave_minutes')]:
        result[billed]=pay.snapshot.get(billed,result[raw])
    result['effective_leave_allowance_minutes']=pay.snapshot.get(
        'effective_leave_allowance_minutes',pay.snapshot.get('leave_allowance_minutes',result['leave_allowance_minutes']))
    result['leave_hourly_rate_rials']=pay.snapshot.get('leave_hourly_rate_rials')
    # Older snapshots have the issued records without attendance metadata.
    current_records={item['id']:item for item in data.get('penalty_records',[])}
    if 'penalty_records' in pay.snapshot:
        issued_records=[]
        for item in pay.snapshot['penalty_records']:
            record=dict(item)
            if 'late_minutes' not in record:
                record['late_minutes']=current_records.get(record['id'],{}).get('late_minutes')
            if currency=='toman':record['amount']=str(Decimal(record['amount'])/10)
            issued_records.append(record)
        result['penalty_records']=issued_records
    elif Decimal(str(result['penalties']))!=Decimal(str(data['penalties'])):
        result['penalty_records']=[]
    return result


@api_view(['GET','PATCH'])
@permission_classes([IsAdminUser])
@transaction.atomic
def payroll(request,user_id=None):
    require(request,'payroll',request.method=='PATCH')
    currency=request.query_params.get('currency','toman')
    if currency not in ['toman','rial']:raise serializers.ValidationError('واحد پول معتبر نیست.')
    def respond(data,pay=None):return Response(settled_display(rial_response(data) if currency=='rial' else data,pay,currency))
    month,start,end=bounds(request.query_params.get('month',''))
    policy = policy_values(month)
    if user_id is None:
        users=get_user_model().objects.all().order_by('first_name','last_name','pk')
        status=request.query_params.get('status','active')
        if status not in ['all','active','terminated']:raise serializers.ValidationError('وضعیت معتبر نیست.')
        if status!='all':users=users.filter(is_active=status=='active')
        search=request.query_params.get('search','').strip()
        for term in search.split():
            users=users.filter(Q(first_name__icontains=term)|Q(last_name__icontains=term)|Q(username__icontains=term))
        team=request.query_params.get('team','')
        if team:
            try:team=int(team)
            except ValueError:raise serializers.ValidationError('تیم معتبر نیست.')
            users=users.filter(team_memberships__team_id=team,team_memberships__ended_at__isnull=True)
        payment_status=request.query_params.get('payment_status','all')
        if payment_status not in ['all','completed','in_progress','not_started']:raise serializers.ValidationError('وضعیت پرداخت معتبر نیست.')
        completed_ids=PayrollPayment.objects.filter(worksheet__month=month,completed_at__isnull=False).values_list('worksheet__user_id',flat=True)
        started_ids=PayrollMonth.objects.filter(month=month).values_list('user_id',flat=True)
        if payment_status=='completed':users=users.filter(pk__in=completed_ids)
        elif payment_status=='in_progress':users=users.filter(pk__in=started_ids).exclude(pk__in=completed_ids)
        elif payment_status=='not_started':users=users.exclude(pk__in=started_ids)
        users=list(users.distinct())
        completed=set(completed_ids)
        teams={}
        for member in TeamMembership.objects.filter(user__in=users,ended_at__isnull=True,team__deleted_at__isnull=True).select_related('team'):teams.setdefault(member.user_id,[]).append(member.team.name)
        saved={r.user_id:r for r in PayrollMonth.objects.filter(month=month,user__in=users)}
        totals={r['user_id']:r['total'] for r in PersonnelRecord.objects.filter(user__in=users,kind='penalty',occurred_at__gte=start,occurred_at__lt=end,archived_at__isnull=True).exclude(status__in=['pending','rejected']).values('user_id').annotate(total=Sum('amount_minor'))}
        if request.query_params.get('table') == '1':
            payments={p.worksheet.user_id:p for p in PayrollPayment.objects.filter(worksheet__month=month,worksheet__user__in=users).select_related('worksheet')}
            results=[]
            for user in users:
                data=details(user,month,start,end,policy)
                pay=payments.get(user.pk)
                data['payment_status']='completed' if user.pk in completed else 'in_progress' if user.pk in saved else 'not_started'
                receipts=receipt_links(pay,user.pk,month)
                data['payment']={'payment_status':data['payment_status'],'iban':pay.iban if pay else data['iban'],'bank_name':pay.bank_name if pay else data['bank_name'],'receipts':receipts,'receipt':receipts[0] if receipts else None}
                data=rial_response(data) if currency=='rial' else data
                results.append(settled_display(data,pay,currency))
            return Response({'month':month,'can_edit':request._personnel_grants.get('payroll')=='write','teams':list(Team.objects.filter(deleted_at__isnull=True).values('id','name')),'results':results})
        return respond({'month':month,'can_edit':request._personnel_grants.get('payroll')=='write','teams':list(Team.objects.filter(deleted_at__isnull=True).values('id','name')),
            'results':[{'id':u.pk,'name':u.get_full_name() or u.username,'phone':u.username,'active':u.is_active,'teams':teams.get(u.pk,[]),'base_salary':saved[u.pk].base_salary if u.pk in saved else policy['base']//10,'penalties':str(Decimal(totals.get(u.pk) or 0)/100),'saved':u.pk in saved,'payment_status':'completed' if u.pk in completed else 'in_progress' if u.pk in saved else 'not_started'} for u in users]})
    user=get_object_or_404(get_user_model().objects.select_for_update(),pk=user_id)
    if request.method == 'PATCH' and 'paid_adjustment' in request.data:
        from .payroll_paid_adjustments import PaidAdjustmentInput, adjust_paid_snapshot

        if currency != 'rial' or set(request.data) != {'paid_adjustment'}:
            raise serializers.ValidationError('اصلاح پرداخت باید به ریال و جدا از ویرایش کاربرگ ارسال شود.')
        form = PaidAdjustmentInput(data=request.data['paid_adjustment'])
        form.is_valid(raise_exception=True)
        row = get_object_or_404(PayrollMonth.objects.select_for_update(), user=user, month=month)
        pay = PayrollPayment.objects.select_for_update().filter(worksheet=row, completed_at__isnull=False).first()
        if pay is None or pay.revision != form.validated_data['payment_revision']:
            return Response({'detail':'وضعیت پرداخت تغییر کرده است؛ کاربرگ را بازخوانی کنید.'}, status=409)
        current = details(user, month, start, end)
        adjust_paid_snapshot(pay, form.validated_data, request.user, first_month=current['first_month'],
                             automatic_leave_minutes=current['automatic_used_leave_minutes'])
        return respond(current, pay)
    if request.method=='PATCH':
        if PayrollPayment.objects.filter(worksheet__user=user,worksheet__month=month,completed_at__isnull=False).exists():return Response({'detail':'پرداخت این ماه تکمیل شده است؛ برای ویرایش، ابتدا در اتاق پرداخت آن را بازگشایی کنید.'},status=409)
        row,_=PayrollMonth.objects.get_or_create(user=user,month=month,defaults={'base_salary':policy['base']//10,'seniority_allowance':Decimal(policy['seniority'])/10,'leave_allowance_minutes':policy['leave_minutes']})
        payload=request.data.copy()
        if currency=='rial':
            for key in MONEY_FIELDS & payload.keys():
                try:
                    amount=Decimal(str(payload[key]))
                    step = 1 if key=='seniority_allowance' else 10
                    if not amount.is_finite() or amount<0 or amount%step:raise ValueError()
                    payload[key]=amount/10 if step==1 else int(amount/10)
                except (ValueError, ArithmeticError):
                    message = 'مبلغ سنوات باید عدد صحیح ریالی باشد.' if key=='seniority_allowance' else 'مبلغ ریالی باید مضرب ۱۰ ریال باشد.'
                    raise serializers.ValidationError({key:message})
        form=Input(row,data=payload,partial=True);form.is_valid(raise_exception=True)
        data=dict(form.validated_data)
        if data.pop('revision',None)!=row.revision:return Response({'detail':'پرونده تغییر کرده است؛ بازخوانی کنید.'},status=409)
        if 'rewards' in data:data['extra_bonus']=sum(item['amount'] for item in data['rewards'])//10
        elif row.rewards is not None and 'extra_bonus' in data:raise serializers.ValidationError('پاداش را از فهرست پاداش‌ها ویرایش کنید.')
        additional=data.pop('additional_penalty',0);reason=data.pop('penalty_reason','')
        previous_leave_override={'minutes':row.leave_taken_override_minutes,'reason':row.leave_override_reason}
        for key,value in data.items():setattr(row,key,value)
        row.revision+=1;row.save()
        if additional:
            PersonnelRecord.objects.create(user=user,kind='penalty',title='جریمه افزوده در کاربرگ حقوق',details=reason,amount_minor=additional*100,
                occurred_at=end-timedelta(seconds=1),status='active',source='payroll_manual',external_id=f'{row.pk}:{row.revision}',created_by=request.user)
        AuditLog.objects.create(actor=request.user,action='payroll_updated',object_type='payroll',object_id=str(row.pk),metadata={'user':user.pk,'month':month,'changed_fields':list(data),'additional_penalty':additional,'previous_leave_override':previous_leave_override,'leave_override':{'minutes':row.leave_taken_override_minutes,'reason':row.leave_override_reason}})
    final=details(user,month,start,end,policy)
    if request.method=='PATCH':
        from .payroll_payslips import build_payslip
        from .sheba import sheba_bank
        from django.core.serializers.json import DjangoJSONEncoder
        import json
        pay,created=PayrollPayment.objects.get_or_create(worksheet=row,defaults={'account_holder':final['name'],'iban':final['iban'],'bank_name':sheba_bank(final['iban'])['name']})
        if created:
            snapshot=json.loads(json.dumps(rial_response(final),cls=DjangoJSONEncoder))
            snapshot['generated_payslip']=build_payslip(user,snapshot)
            pay.snapshot=snapshot;pay.revision=1;pay.save()
            AuditLog.objects.create(actor=request.user,action='payroll_payslip_generated',object_type='payroll',object_id=str(row.pk),metadata={'month':month,'revision':1,'automatic':True})
    settled=PayrollPayment.objects.filter(worksheet__user=user,worksheet__month=month,completed_at__isnull=False).first()
    return respond(final,settled)


@api_view(['GET'])
@permission_classes([IsAdminUser])
def months(request,user_id):
    """Index actual saved worksheets, without creating or duplicating ledger rows."""
    require(request,'payroll')
    get_object_or_404(get_user_model(),pk=user_id)
    from .sheba import sheba_bank
    rows=PayrollMonth.objects.filter(user_id=user_id).select_related('payment').order_by('-month')
    results=[]
    for row in rows:
        try:pay=row.payment
        except PayrollMonth.payment.RelatedObjectDoesNotExist:pay=None
        snapshot=pay.snapshot if pay else {}
        results.append({'month':row.month,'revision':row.revision,'updated_at':row.updated_at,
            'payment_status':'completed' if pay and pay.completed_at else 'in_progress','issued':bool(snapshot.get('generated_payslip')),'receipt':bool(pay and pay.receipt),
            'uploaded_payslip':bool(pay and pay.payslip),'net':snapshot.get('total_salary'),
            'stale':bool(pay and snapshot.get('revision')!=row.revision),
            'bank_name':sheba_bank(pay.iban)['name'] if pay else ''})
    return Response({'results':results,'can_edit':request._personnel_grants.get('payroll')=='write'},headers={'Cache-Control':'private, no-store'})
