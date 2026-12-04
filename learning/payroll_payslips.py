"""Presentation-only payslips: supplied components reconcile to the saved ledger."""
from decimal import Decimal
import hashlib
import json
from django.utils import timezone
from django.core.serializers.json import DjangoJSONEncoder
from .profile_models import UserProfile
from .iranian_dates import TEHRAN, jalali_string

from .persian_amounts import rial_words
from .payroll_settings import DEFAULTS
from .payroll_compensation import prorated_rials

TEMPLATE_VERSION=4

def formatted(value):
    return format(Decimal(str(value)),',.2f').rstrip('0').rstrip('.') if Decimal(str(value))%1 else format(Decimal(str(value)),',.0f')

def earned_seniority(snapshot):
    policy=snapshot.get('calculation_policy', {})
    amount=Decimal(str(snapshot.get('seniority_allowance',0)))
    if snapshot.get('prorated'):
        return prorated_rials(amount,snapshot['paid_days'],policy.get('month_days',30))
    return amount


def build_payslip(user,snapshot,*,issued_at=None):
    """Never recalculate salary. Allocate display lines against saved Rial totals."""
    profile=UserProfile.objects.filter(user=user).first()
    if 'first_month' in snapshot:
        benefits=[
            ('monthly_salary','مبلغ کارکرد',Decimal(str(snapshot['effective_base_salary']))),
            ('marriage','حق تأهل',Decimal(str(snapshot['marital_allowance']))),
            ('children','حق اولاد',Decimal(str(snapshot['child_allowance']))),
            ('bonus','پورسانت و پاداش',Decimal(str(snapshot['total_bonus']))),
        ]
    else:
        base=Decimal(str(snapshot['effective_base_salary']))-Decimal(str(snapshot.get('marital_allowance_adjustment',0)))
        components=[('monthly_salary','حقوق ماهیانه',Decimal(166255500)),
                    ('housing','حق مسکن',Decimal(30000000)),
                    ('food','حق بن و خواربار',Decimal(22000000)),
                    ('marriage','حق تاهل',Decimal(str(snapshot.get('marital_allowance',5000000))))]
        if snapshot.get('prorated'):
            days=Decimal(snapshot['paid_days'])
            components=[('monthly_salary','حقوق ماهیانه · '+str(days)+' روز',Decimal(5541850)*days),('housing','حق مسکن', (Decimal(30000000)*days/30).quantize(Decimal('1'))),('food','حق بن و خواربار',(Decimal(22000000)*days/30).quantize(Decimal('1'))),('seniority','سنوات',(Decimal(5000000)*days/30).quantize(Decimal('1')))]
        else:
            components.append(('seniority','سنوات',Decimal(5000000)))
        if snapshot.get('prorated'):
            components.append(('marriage','حق تاهل',Decimal(str(snapshot.get('marital_allowance',0)))))
        seniority=next(value for key,_,value in components if key=='seniority')
        difference=base-sum(value for key,_,value in components if key!='seniority')
        benefits=components+[('children','حق اولاد',Decimal(str(snapshot['child_allowance']))),
                             ('bonus','پاداش',Decimal(str(snapshot['total_bonus']))-seniority+difference)]
    deductions=[('penalties','جرایم',Decimal(str(snapshot['penalties']))),
                ('insurance','حق بیمه',Decimal(str(snapshot['insurance_deduction'])))]
    # Absorb the presentation allocation in monthly salary, never in deductions.
    # Preserve the supplied salary display; allocate reconciliation to bonus only.
    deductions.append(('hours_shortfall','کسر کار · '+formatted(Decimal(str(snapshot.get('work_shortfall_billed_minutes',snapshot.get('work_shortfall_minutes',0))))/60)+' ساعت',Decimal(str(snapshot.get('work_shortfall_deduction',0)))))
    total_benefits=sum(value for _,_,value in benefits)
    total_deductions=sum(value for _,_,value in deductions)
    net=Decimal(str(snapshot['total_salary']))
    if total_benefits-total_deductions!=net:
        raise ValueError('Payslip does not reconcile with the saved worksheet')
    stamp=(issued_at or timezone.now()).astimezone(TEHRAN)
    def rows(values):return [{'key':key,'label':label,'amount':str(amount),'formatted':formatted(amount)} for key,label,amount in values]
    source={'snapshot':{k:v for k,v in snapshot.items() if k not in {'generated_payslip','leave_taken_override_minutes','leave_override_reason','automatic_used_leave_minutes','leave_calculation_mode','work_shortfall_billed_minutes','used_leave_billed_minutes','effective_leave_allowance_minutes'}},'profile':{key:getattr(profile,key,'') if profile else '' for key in ['father_name','birth_certificate_number','national_id']},'first_name':user.first_name,'last_name':user.last_name}
    if snapshot.get('calculation_policy', DEFAULTS) == DEFAULTS:
        source['snapshot'].pop('calculation_policy', None)
    if 'penalty_records' in source['snapshot']:
        source['snapshot']['penalty_records']=[{k:v for k,v in record.items() if k!='late_minutes'} for record in snapshot['penalty_records']]
    fingerprint=hashlib.sha256(json.dumps(source,sort_keys=True,cls=DjangoJSONEncoder,ensure_ascii=False).encode()).hexdigest()
    employee=user.get_full_name() or snapshot['name']
    father=profile.father_name if profile and profile.father_name else '…………'
    acknowledgment=f'اینجانب، {employee}، فرزند {father}، با امضای فرم مورد نظر تایید می نمایم که کل حقوق و مزایای خود را در تاریخ ………… بابت کارکرد در مجموعه آقای محمودی، طبق توافق و قانون کار اعم از حق مسکن، حق بن و خواربار، حق تاهل، حق اولاد و سنوات و مابقی را به صورت کامل دریافت نموده ام و با امضای این فرم حق هر گونه اعتراض را از خود سلب می نمایم.'
    return {'standard_working_hours':220,'net_words':rial_words(net),'acknowledgment':acknowledgment,'source_fingerprint':fingerprint,'template_version':TEMPLATE_VERSION,'month':snapshot['month'],'currency':'rial',
            'issued_at':stamp.isoformat(),'report_date':jalali_string(stamp),'report_time':stamp.strftime('%H:%M'),
            'personnel_number':str(user.pk),'first_name':user.first_name,'last_name':user.last_name,
            'name':snapshot['name'],'father_name':profile.father_name if profile else '',
            'birth_certificate_number':profile.birth_certificate_number if profile else '',
            'national_id':profile.national_id if profile else '',
            'teams':snapshot.get('teams',[]),'children_count':snapshot.get('children_count',0),
            'benefits':rows(benefits),'deductions':rows(deductions),
            'total_benefits':str(total_benefits),'total_deductions':str(total_deductions),
            'total_benefits_formatted':formatted(total_benefits),'total_deductions_formatted':formatted(total_deductions),
            'net':str(net),'net_formatted':formatted(net),
            'reconciled':True}

def simple_payslip(slip,snapshot):
    """Present the issued ledger vertically; never alter the stored payment."""
    def amount(key,default=0):return Decimal(str(snapshot.get(key,default)))
    net=amount('total_salary',slip.get('net',0))
    penalties=amount('penalties')
    insurance=amount('insurance_deduction')
    shortfall=amount('work_shortfall_deduction')
    gross=net+penalties+insurance+shortfall
    base=amount('effective_base_salary')
    commission=amount('commission')
    children=amount('child_allowance')
    marriage=amount('marital_allowance_adjustment')
    marriage_benefit=amount('marital_allowance') if 'first_month' in snapshot else Decimal(0)
    extra=amount('extra_bonus')
    leave=amount('leave_bonus')
    waived=snapshot.get('insurance_waived',False)
    gift=amount('employer_insurance')>0
    insurance_note='کسر از حقوق' if insurance else 'هدیه؛ پرداخت توسط کارفرما، بدون کسر' if gift else 'بخشوده شده؛ بدون کسر' if waived else 'بدون کسر'
    workdays_note='مبنای محاسبه مبلغ کارکرد'
    if snapshot.get('first_month'):
        workdays_note+=' · ماه اول همکاری'
    values=[('workdays','روزهای کارکرد',amount('paid_days',30),workdays_note,'')]
    seniority=earned_seniority(snapshot)
    balance=base-seniority
    values.append(('earned','۱. مبلغ کارکرد',balance,'شروع محاسبه: '+formatted(balance)+' ریال','addition' if balance>0 else ''))
    for key,label,value,sign in [('seniority','سنوات',seniority,1),('commission','پورسانت فروش',commission,1),('children','حق اولاد',children,1),('marriage','حق تأهل',marriage_benefit,1),('marriage_adjustment','تعدیل حق تأهل در فیش پیشین',marriage,-1),('manual_rewards','جمع اقلام تشویقی ثبت‌شده',extra,1),('unused_leave','مزایای مرخصی استفاده‌نشده',leave,1)]:
        if value or key=='commission':
            previous=balance;balance+=sign*value
            direction='addition' if sign>0 else 'deduction'
            if key=='unused_leave' and 'effective_leave_allowance_minutes' in snapshot:
                allowance=formatted(amount('effective_leave_allowance_minutes')/60)
                unused=formatted(amount('unused_leave_minutes')/60)
                prefix=f'مانده {unused} از {allowance} ساعت مجاز'
                if snapshot.get('leave_hourly_rate_rials') is not None:
                    prefix+=f' · هر ساعت {formatted(amount("leave_hourly_rate_rials"))} ریال'
                prefix+=' · '
            else:
                prefix=''
            values.append((key,label,value,prefix+formatted(previous)+(' + ' if sign>0 else ' − ')+formatted(value)+' = '+formatted(balance)+' ریال',direction if value else ''))
    # Historical snapshots may include adjustments absent from older detail fields.
    difference=gross-balance
    if difference:
        values.append(('historical_adjustment','تعدیل ثبت‌شده در نسخه صادرشده',abs(difference),formatted(balance)+(' + ' if difference>0 else ' − ')+formatted(abs(difference))+' = '+formatted(gross)+' ریال','addition' if difference>0 else 'deduction'))
    values.append(('gross','جمع پیش از کسورات',gross,'حاصل جمع محاسبات بالا',''))
    balance=gross
    for key,label,value,note in [('penalties','جریمه',penalties,''),('insurance','بیمه',insurance,insurance_note),('shortfall','کسورات مرخصی مازاد / کسر کار',shortfall,formatted(amount('work_shortfall_billed_minutes' if 'work_shortfall_billed_minutes' in snapshot else 'work_shortfall_minutes')/60)+' ساعت')]:
        previous=balance;balance-=value
        calculation=formatted(previous)+' − '+formatted(value)+' = '+formatted(balance)+' ریال'
        values.append((key,label,value,(note+' · ' if note else '')+calculation,'deduction' if value else ''))
    values.append(('deductions_total','جمع کسورات',gross-net,'جمع جریمه، بیمه و کسر کار','deduction' if gross>net else ''))
    values.append(('net','خالص پرداختی',net,'حاصل نهایی پس از تمام کسورات',''))
    return {**slip,'simple_rows':[{'key':key,'label':label,'amount':str(value),'formatted':formatted(value),'note':note,'direction':direction,'unit':'روز' if key=='workdays' else 'ریال','amount_note':('مبلغ کارکرد: '+formatted(base)+' ریال') if key=='workdays' else ''} for key,label,value,note,direction in values]}

def employee_payslip(slip,snapshot):
    """Employee presentation; retain the issued net and management ledger."""
    married=snapshot.get('marital_status')=='married'
    cap = snapshot.get('calculation_policy', {}).get('child_cap', 2)
    children=min(cap,max(0,int(snapshot.get('children_count',0) or 0)))
    values=[('base','حقوق پایه',166255500),('housing','حق مسکن',30000000),('food','حق بن و خواربار',22000000),('marriage','حق تأهل',Decimal(str(snapshot.get('marital_allowance',5000000 if married else 0)))),('seniority','سنوات',earned_seniority(snapshot) if 'seniority' in snapshot.get('calculation_policy',{}) or snapshot.get('seniority_allowance') not in (None,0,'0') else 5000000),('children','حق اولاد',Decimal(str(snapshot.get('child_allowance',16625550*children))))]
    subtotal=sum(value for _,_,value in values)
    net=Decimal(str(snapshot['total_salary']))
    adjustment=net-subtotal
    rows=[{'key':key,'label':label,'amount':str(value),'formatted':formatted(value),'note':('متأهل' if married else 'تعلق نمی‌گیرد') if key=='marriage' else f'{children} فرزند مشمول · حداکثر {cap} فرزند' if key=='children' else '', 'unit':'ریال','amount_note':''} for key,label,value in values]
    rows.append({'key':'subtotal','label':'جمع اقلام فوق','amount':str(subtotal),'formatted':formatted(subtotal),'unit':'ریال','note':'','amount_note':''})
    if adjustment:
        rows.append({'key':'adjustment','label':'خالص سایر مزایا و کسورات کاربرگ','amount':str(adjustment),'formatted':formatted(adjustment),'unit':'ریال','note':'شامل پورسانت، پاداش، اصلاح کارکرد و کسورات؛ برای رسیدن به خالص واقعی پرداخت','amount_note':''})
    rows.append({'key':'net','label':'مبلغ کل قابل پرداخت','amount':str(net),'formatted':formatted(net),'unit':'ریال','note':'خالص واقعی نسخه ذخیره‌شده','amount_note':''})
    return {**slip,'simple_rows':rows,'net_words':rial_words(net)}
