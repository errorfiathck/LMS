from datetime import timedelta
from decimal import Decimal
from django.utils import timezone
from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .models import AuditLog,PayrollMonth,PayrollPayment
from .payroll_commission_corrections import correct_completed_commissions, reconcile_issued_sales_pay
from .profile_models import UserProfile
from .personnel_models import AdminAccess,PersonnelRecord
from .payroll import bounds
from .payroll_compensation import prorated_rials

class GeneratedPayslipTests(TestCase):
 def setUp(self):
  self.admin=get_user_model().objects.create_superuser(username='slip-admin')
  self.user=get_user_model().objects.create_user(username='slip-user',first_name='نمونه',last_name='آزمایشی')
  self.row=PayrollMonth.objects.create(user=self.user,month='1405/09',revision=2,ai_sales=100000000)
  self.url=f'/api/admin/personnel/payroll/{self.user.pk}/payment/'
  self.client=APIClient();self.client.force_authenticate(self.admin)
 def generate(self,revision=0):
  response=self.client.post(self.url+'generate/?month=1405/09',{'revision':revision,'worksheet_revision':self.row.revision},format='json')
  self.assertEqual(response.status_code,200,response.data)
  return response.data
 def test_completed_commission_correction_reissues_both_versions(self):
  _, start, _ = bounds(self.row.month)
  self.user.date_joined = start - timedelta(days=1)
  self.user.save(update_fields=['date_joined'])
  self.row.ai_sales = 280000000
  self.row.save(update_fields=['ai_sales'])
  self.generate()
  pay = PayrollPayment.objects.get(worksheet=self.row)
  pay.completed_at = timezone.now()
  pay.receipt = {'key':'private/kept.pdf', 'name':'kept.pdf', 'mime':'application/pdf'}
  correct_net = Decimal(pay.snapshot['total_salary'])
  for key in ('commission', 'total_salary', 'total_bonus'):
   pay.snapshot[key] = str(Decimal(pay.snapshot[key]) + 50000000)
  pay.save()
  self.assertEqual(correct_completed_commissions(self.row.month, expected_count=1), 1)
  pay.refresh_from_db()
  self.assertEqual(Decimal(pay.snapshot['commission']), 320000000)
  self.assertEqual(correct_completed_commissions(self.row.month, expected_count=1, apply=True), 1)
  pay.refresh_from_db()
  self.assertIsNotNone(pay.completed_at)
  self.assertEqual(pay.receipt['name'], 'kept.pdf')
  self.assertEqual(Decimal(pay.snapshot['total_salary']), correct_net)
  self.assertEqual(Decimal(pay.snapshot['commission']), 270000000)
  self.assertEqual(correct_completed_commissions(self.row.month, expected_count=0, apply=True), 0)
  original = AuditLog.objects.get(action='payroll_commission_payslip_corrected').metadata['previous_snapshot']
  self.assertEqual(Decimal(original['commission']), 320000000)
  for version in ('employee', 'management'):
   response = self.client.get(self.url+f'generated/?month={self.row.month}&version={version}')
   if version=='management':
    self.assertContains(response, 'خالص حقوق اصلاح‌شده')
    self.assertContains(response, 'فیش اصلاحی پورسانت')
    self.assertNotContains(response, 'محل امضا و اثر انگشت')
   else:
    self.assertContains(response,'خالص حقوق')
    self.assertContains(response,'محل امضا و اثر انگشت')
    self.assertNotContains(response,'فیش اصلاحی پورسانت')
  self.assertFalse(self.client.get(self.url+f'?month={self.row.month}').data['payslip_outdated'])

 def test_sales_policy_corrects_progressive_base_and_unpaid_commission(self):
  _, start, _ = bounds(self.row.month)
  self.user.date_joined = start - timedelta(days=1)
  self.user.save(update_fields=['date_joined'])
  self.row.ai_sales = 280000000
  self.row.save(update_fields=['ai_sales'])
  self.generate()
  pay = PayrollPayment.objects.get(worksheet=self.row)
  net = Decimal(pay.snapshot['total_salary'])
  for completed, fields, amount in (
   (True, ('effective_base_salary', 'adjusted_base_salary', 'total_salary'), 68255500),
   (False, ('commission', 'total_bonus', 'total_salary'), 50000000),
  ):
   with self.subTest(completed=completed):
    pay.snapshot.pop('commission_correction', None)
    pay.completed_at = timezone.now() if completed else None
    for key in fields:
     pay.snapshot[key] = str(Decimal(pay.snapshot[key]) + amount)
    pay.save()
    self.assertEqual(reconcile_issued_sales_pay(expected_count=1, apply=True), 1)
    pay.refresh_from_db()
    self.assertEqual(Decimal(pay.snapshot['total_salary']), net)
    self.assertEqual(Decimal(pay.snapshot['effective_base_salary']), 150000000)
    self.assertEqual(Decimal(pay.snapshot['commission']), 270000000)
    self.assertEqual(bool(pay.completed_at), completed)
    self.assertEqual(reconcile_issued_sales_pay(expected_count=0), 0)

 def test_components_reconcile_without_changing_salary(self):
  UserProfile.objects.create(user=self.user,marital_status="married")
  for sales in [100000000,250000000]:
   self.row.ai_sales=sales;self.row.save()
   revision=PayrollPayment.objects.filter(worksheet=self.row).values_list('revision',flat=True).first() or 0
   data=self.generate(revision);slip=data['generated_payslip']['data']
   amounts={r['key']:Decimal(r['amount']) for r in slip['benefits']}
   self.assertEqual(amounts['monthly_salary'],Decimal(data['snapshot']['effective_base_salary']))
   self.assertEqual(amounts['bonus'],Decimal(data['snapshot']['total_bonus']))
   self.assertEqual(amounts['marriage'],prorated_rials(5000000,data['snapshot']['paid_days']))
   self.assertEqual(Decimal(slip['total_benefits'])-Decimal(slip['total_deductions']),Decimal(data['snapshot']['total_salary']))
   self.assertEqual(Decimal(slip['net']),Decimal(data['snapshot']['total_salary']))
   self.row.refresh_from_db();self.assertEqual(self.row.base_salary,21825550)
   self.assertFalse(data['payslip_outdated'])
 def test_automatic_issue_after_first_save_and_regenerate_profile(self):
  self.client.patch(f'/api/admin/personnel/payroll/{self.user.pk}/?month=1405/09',{'revision':2},format='json')
  pay=PayrollPayment.objects.get(worksheet=self.row);self.assertIn('generated_payslip',pay.snapshot)
  self.row.refresh_from_db()
  profile,_=UserProfile.objects.get_or_create(user=self.user);profile.father_name='نام پدر';profile.children_count=2;profile.save()
  current=self.client.get(self.url+'?month=1405/09').data;self.assertTrue(current['payslip_outdated'])
  pay.receipt={'key':'private/kept.pdf','name':'kept.pdf','mime':'application/pdf'};pay.bank_name='بانک';pay.save()
  updated=self.generate(pay.revision);slip=updated['generated_payslip']['data']
  self.assertEqual(slip['father_name'],'نام پدر');self.assertEqual(slip['children_count'],2)
  self.assertEqual(Decimal(next(r['amount'] for r in slip['benefits'] if r['key']=='children')),prorated_rials(33251100,updated['snapshot']['paid_days']))
  self.assertEqual(updated['bank_name'],'');self.assertEqual(updated['receipt']['name'],'kept.pdf')
 def test_html_escaped_private_month_and_revision_guards(self):
  self.user.first_name='<script>alert(1)</script>';self.user.save()
  data=self.generate()
  response=self.client.get(data['generated_payslip']['url'])
  self.assertEqual(response.status_code,200)
  html=response.content.decode();self.assertIn('مبلغ کارکرد',html);self.assertNotIn('حقوق ثابت',html);self.assertIn('simple-list',html);self.assertIn('خالص پرداختی',html)
  self.assertNotIn('<script>alert(1)</script>',html);self.assertIn('&lt;script&gt;',html)
  self.assertIn("frame-ancestors 'self'",response['Content-Security-Policy'])
  self.assertIn('src="/assets/payslip-print-v1.js"',html)
  self.assertNotIn('addEventListener',html)
  for version in ('management','employee'):
   preview=self.client.get(self.url+f'generated/?month=1405/08&version={version}')
   self.assertContains(preview,'پیش‌نمایش')
  self.assertNotContains(preview,'محل امضا و اثر انگشت')
  self.assertFalse(PayrollMonth.objects.filter(user=self.user,month='1405/08').exists())
  self.assertEqual(self.client.post(self.url+'generate/?month=1405/09',{'revision':0,'worksheet_revision':2},format='json').status_code,409)
  reader=get_user_model().objects.create_user(username='slip-reader',is_staff=True);AdminAccess.objects.create(user=reader,grants={'payroll':'read'})
  self.client.force_authenticate(reader);self.assertEqual(self.client.get(data['generated_payslip']['url']).status_code,200)
  self.assertEqual(self.client.post(self.url+'generate/?month=1405/09',{'revision':1,'worksheet_revision':2},format='json').status_code,403)
  self.client.force_authenticate(self.user);self.assertEqual(self.client.get(data['generated_payslip']['url']).status_code,403)
 def test_fines_do_not_make_unchanged_fingerprint_stale(self):
  _,start,_=bounds('1405/09')
  PersonnelRecord.objects.create(user=self.user,kind='penalty',title='Fine',occurred_at=start,amount_minor=100000)
  data=self.generate();self.assertFalse(data['payslip_outdated'])
  self.assertFalse(self.client.get(self.url+'?month=1405/09').data['payslip_outdated'])
  self.assertEqual(self.client.get(self.url+'generate/?month=1405/09').status_code,405)
 def test_backfill_is_idempotent_and_preserves_existing_payments(self):
  from django.core.management import call_command
  from io import StringIO
  from .payroll import details,rial_response
  month,start,end=bounds(self.row.month)
  snapshot=rial_response(details(self.user,month,start,end))
  pay=PayrollPayment.objects.create(worksheet=self.row,snapshot=snapshot,bank_name='بانک',reference='kept',receipt={'name':'receipt.pdf','key':'kept.pdf','mime':'application/pdf'})
  call_command('generate_payroll_payslips',stdout=StringIO());pay.refresh_from_db();self.assertNotIn('generated_payslip',pay.snapshot)
  call_command('generate_payroll_payslips',apply=True,stdout=StringIO());pay.refresh_from_db();first=dict(pay.snapshot)
  self.assertEqual(pay.snapshot['total_salary'],snapshot['total_salary']);self.assertEqual(pay.reference,'kept')
  self.assertEqual(pay.receipt['key'],'kept.pdf');self.assertEqual(pay.bank_name,'بانک')
  revision=pay.revision
  call_command('generate_payroll_payslips',apply=True,stdout=StringIO());pay.refresh_from_db()
  self.assertEqual(pay.snapshot,first);self.assertEqual(pay.revision,revision)
 def test_requested_hours_words_and_receipt_text(self):
  profile,_=UserProfile.objects.get_or_create(user=self.user);profile.father_name='اصغر';profile.save()
  data=self.generate();slip=data['generated_payslip']['data']
  self.assertEqual(slip['standard_working_hours'],220)
  self.assertNotIn('base_reconciliation',{r['key'] for r in slip['benefits']+slip['deductions']})
  self.assertEqual(next(r['amount'] for r in slip['deductions'] if r['key']=='hours_shortfall'),'0')
  self.assertIn('نمونه آزمایشی، فرزند اصغر',slip['acknowledgment'])
  self.assertIn('در تاریخ …………',slip['acknowledgment'])
  self.assertIn('حق هر گونه اعتراض',slip['acknowledgment'])
  html=self.client.get(data['generated_payslip']['url']).content.decode()
  self.assertNotIn('تطبیق با حقوق',html)
  self.assertIn('محل امضا و اثر انگشت',html);self.assertIn(slip['net_words'],html)
 def test_persian_amount_words(self):
  from .persian_amounts import rial_words
  cases={0:'صفر ریال',11:'یازده ریال',220:'دویست و بیست ریال',1000:'یک هزار ریال',1000000:'یک میلیون ریال',352457380:'سیصد و پنجاه و دو میلیون و چهارصد و پنجاه و هفت هزار و سیصد و هشتاد ریال',-21:'منفی بیست و یک ریال','12.50':'دوازده ریال و پنجاه صدم ریال'}
  for amount,expected in cases.items():self.assertEqual(rial_words(amount),expected)
 def test_template_upgrade_preserves_net_bank_and_receipt(self):
  from django.core.management import call_command
  from io import StringIO
  self.generate();pay=PayrollPayment.objects.get(worksheet=self.row)
  pay.snapshot['generated_payslip']['template_version']=1;pay.bank_name='بانک';pay.receipt={'key':'kept','name':'receipt','mime':'image/png'};pay.save()
  original_net=pay.snapshot['total_salary'];revision=pay.revision
  call_command('generate_payroll_payslips',apply=True,upgrade_template=True,stdout=StringIO())
  pay.refresh_from_db();self.assertEqual(pay.snapshot['generated_payslip']['template_version'],4)
  self.assertEqual(pay.snapshot['total_salary'],original_net);self.assertEqual(pay.bank_name,'بانک');self.assertEqual(pay.receipt['key'],'kept')
  self.assertEqual(pay.revision,revision+1)
  call_command('generate_payroll_payslips',apply=True,upgrade_template=True,stdout=StringIO())
  pay.refresh_from_db();self.assertEqual(pay.revision,revision+1)

 def test_detailed_receipt_keeps_standard_and_escapes_notes(self):
  self.generate()
  pay=PayrollPayment.objects.get(worksheet=self.row)
  pay.notes='<script>alert(1)</script>';pay.save()
  standard=self.client.get(self.url+'generated/?month=1405/09')
  detailed=self.client.get(self.url+'generated/?month=1405/09&detailed=1')
  self.assertEqual(detailed.status_code,200)
  self.assertContains(detailed,'ریز محاسبات و اطلاعات پرداخت')
  self.assertNotContains(standard,'ریز محاسبات و اطلاعات پرداخت')
  self.assertContains(detailed,'&lt;script&gt;alert(1)&lt;/script&gt;')
  pay.refresh_from_db();self.assertEqual(pay.notes,'<script>alert(1)</script>')

 def test_simple_vertical_rows_reconcile_and_do_not_modify_issued_snapshot(self):
  from .payroll_payslips import simple_payslip
  import copy
  data=self.generate();pay=PayrollPayment.objects.get(worksheet=self.row);before=copy.deepcopy(pay.snapshot)
  simple=simple_payslip(before['generated_payslip'],before)
  rows={r['key']:Decimal(r['amount']) for r in simple['simple_rows']}
  self.assertGreaterEqual(len(rows),8)
  self.assertNotIn('bonus',rows)
  self.assertNotIn('fixed',rows)
  self.assertNotIn('historical_adjustment',rows)
  self.assertEqual(rows['earned']+rows.get('children',0)-rows.get('marriage_adjustment',0)+rows['commission']+rows.get('manual_rewards',0)+rows.get('unused_leave',0),rows['gross'])
  self.assertEqual(rows['earned'],Decimal(before['effective_base_salary']))
  self.assertEqual(rows['deductions_total'],rows['penalties']+rows['insurance']+rows['shortfall'])
  self.assertEqual(rows['gross']-rows['deductions_total'],rows['net'])
  self.assertEqual(rows['net'],Decimal(before['total_salary']))
  self.client.get(data['generated_payslip']['url']);pay.refresh_from_db();self.assertEqual(pay.snapshot,before)
  waived=simple_payslip({},dict(before,insurance_waived=True,insurance_deduction=0))
  self.assertIn('بخشوده',next(r['note'] for r in waived['simple_rows'] if r['key']=='insurance'))
  gift=simple_payslip({},dict(before,insurance_waived=False,insurance_deduction=0,employer_insurance=16000000))
  self.assertIn('هدیه',next(r['note'] for r in gift['simple_rows'] if r['key']=='insurance'))

 def test_workdays_amount_and_commission_are_shown_separately(self):
  self.row.working_days_override=12;self.row.work_shortfall_minutes=60;self.row.save()
  data=self.generate();rows={r['key']:r for r in data['generated_payslip']['data']['simple_rows']}
  self.assertEqual(Decimal(rows['workdays']['amount']),12)
  self.assertEqual(rows['workdays']['unit'],'روز')
  from .payroll_payslips import formatted
  self.assertIn(formatted(data['snapshot']['effective_base_salary']),rows['workdays']['amount_note'])
  self.assertEqual(Decimal(rows['commission']['amount']),Decimal(data['snapshot']['commission']))
  self.assertEqual(Decimal(rows['shortfall']['amount']),907500)
  html=self.client.get(data['generated_payslip']['url']).content.decode()
  self.assertIn('روزهای کارکرد',html);self.assertIn('پورسانت فروش',html);self.assertIn('مبلغ کارکرد:',html)
 def test_employee_version_cap_net_and_management_unchanged(self):
  profile=UserProfile.objects.create(user=self.user,marital_status='married',children_count=3)
  data=self.generate();pay=PayrollPayment.objects.get(worksheet=self.row)
  import copy
  from .payroll_payslips import employee_payslip,simple_payslip
  before=copy.deepcopy(pay.snapshot)
  management=simple_payslip(before['generated_payslip'],before)
  slip=employee_payslip(before['generated_payslip'],before)
  rows={r['key']:Decimal(r['amount']) for r in slip['simple_rows']}
  self.assertEqual(rows['base'],166255500);self.assertEqual(rows['marriage'],prorated_rials(5000000,before['paid_days']))
  self.assertEqual(rows['children'],prorated_rials(33251100,before['paid_days']))
  self.assertEqual(rows['subtotal']+rows.get('adjustment',0),rows['net'])
  self.assertEqual(rows['net'],Decimal(before['total_salary']))
  for count,expected in [(0,0),(1,16625550),(2,33251100),(5,33251100)]:
   changed=dict(before,children_count=count,marital_status='single')
   del changed['child_allowance'],changed['marital_allowance']
   result={r['key']:Decimal(r['amount']) for r in employee_payslip({},changed)['simple_rows']}
   self.assertEqual(result['children'],expected);self.assertEqual(result['marriage'],0)
  response=self.client.get(self.url+'generated/?month=1405/09&version=employee')
  self.assertEqual(response.status_code,200)
  self.assertContains(response,'نسخه پرسنل');self.assertContains(response,'نسخه مدیریت')
  self.assertNotContains(response,'شروع محاسبه:')
  self.assertEqual(self.client.get(self.url+'generated/?month=1405/09&version=bad').status_code,400)
  pay.refresh_from_db();self.assertEqual(pay.snapshot,before)
  self.assertEqual(simple_payslip(before['generated_payslip'],before),management)

 def test_management_draft_uses_current_workdays_and_family_allowances(self):
  self.user.date_joined=bounds('1405/09')[1]
  self.user.save(update_fields=['date_joined'])
  profile=UserProfile.objects.create(user=self.user,marital_status='single')
  data=self.generate()
  payment=PayrollPayment.objects.get(worksheet=self.row)
  original=payment.snapshot
  profile.marital_status='married';profile.children_count=3;profile.save()
  self.row.working_days_override=19
  self.row.work_shortfall_minutes=60
  self.row.save()
  url=data['generated_payslip']['url']
  draft=self.client.get(url+'&detailed=1').content.decode()
  self.assertIn('class="draft-notice"',draft)
  self.assertIn('21,059,030',draft)
  self.assertIn('simple-row marriage addition',draft)
  self.assertIn('simple-row unused_leave addition',draft)
  self.assertIn('simple-row shortfall deduction',draft)
  self.assertIn('ماه اول همکاری',draft)
  self.assertNotIn('محل امضا و اثر انگشت',draft)
  issued=self.client.get(url+'&issued=1').content.decode()
  self.assertNotIn('21,059,030',issued)
  self.assertNotIn('class="draft-notice"',issued)
  self.assertIn('محل امضا و اثر انگشت',issued)
  payment.refresh_from_db()
  self.assertEqual(payment.snapshot,original)
  from django.utils import timezone
  payment.completed_at=timezone.now();payment.save(update_fields=['completed_at'])
  completed=self.client.get(url).content.decode()
  self.assertNotIn('33,251,100',completed)
  self.assertIn('محل امضا و اثر انگشت',completed)
 def test_employee_waived_insurance_offset_and_compact_labels(self):
  self.row.ai_sales=200000000;self.row.working_days_override=30;self.row.save()
  self.generate();pay=PayrollPayment.objects.get(worksheet=self.row)
  before=pay.snapshot.copy()
  response=self.client.get(self.url+'generated/?month=1405/09&version=employee')
  self.assertEqual(response.status_code,200)
  self.assertContains(response,'پاداش مدیریت');self.assertContains(response,'16,000,000')
  self.assertContains(response,'خالص حقوق');self.assertContains(response,'محل امضا و اثر انگشت')
  self.assertNotContains(response,'خالص حقوق اصلاح‌شده')
  self.assertNotContains(response,'class="words"')
  self.assertContains(response,'size:A5 landscape')
  pay.refresh_from_db();self.assertEqual(pay.snapshot,before)

 def test_staff_insurance_follows_monthly_policy_and_preserves_issued_net(self):
  self.user.date_joined=bounds('1405/09')[1]
  self.user.save(update_fields=['date_joined'])
  self.row.working_days_override=15
  self.row.save()
  self.generate()
  payment=PayrollPayment.objects.get(worksheet=self.row)
  before=payment.snapshot
  policy_url='/api/admin/personnel/payroll/settings/?month=1405/09'
  values=self.client.get(policy_url).data['values']
  url=self.url+'generated/?month=1405/09&version=employee'
  first=self.client.patch(policy_url,{**values,'insurance':20000000,'revision':0},format='json')
  self.assertEqual(first.status_code,200,first.data)
  self.assertContains(self.client.get(url),"حق بیمه</span><b class='number'>10,000,000")
  self.assertContains(self.client.get(url+'&issued=1'),"حق بیمه</span><b class='number'>8,000,000")
  payment.refresh_from_db()
  self.assertEqual(payment.snapshot,before)
  payment.completed_at=timezone.now()
  payment.save(update_fields=['completed_at'])
  self.assertContains(self.client.get(url),"حق بیمه</span><b class='number'>8,000,000")
  updated=self.client.patch(policy_url,{**values,'insurance':24000000,'revision':1,'apply_completed':True},format='json')
  self.assertEqual(updated.status_code,200,updated.data)
  self.assertContains(self.client.get(url),"حق بیمه</span><b class='number'>12,000,000")
  payment.refresh_from_db()
  self.assertEqual(Decimal(payment.snapshot['total_salary']),Decimal(before['total_salary']))
  self.assertEqual(Decimal(payment.snapshot['insurance_deduction']),0)

 def test_employee_salary_advance_deduction_is_visible_without_mutating_net(self):
  self.generate();pay=PayrollPayment.objects.get(worksheet=self.row)
  pay.snapshot['salary_advance']='12500000';pay.save()
  before=pay.snapshot.copy()
  response=self.client.get(self.url+'generated/?month=1405/09&version=employee')
  self.assertContains(response,'مساعده');self.assertContains(response,'12,500,000')
  pay.refresh_from_db();self.assertEqual(pay.snapshot,before)

 def test_employee_print_separates_commission_reward_and_reconciliation(self):
  self.generate()
  payment=PayrollPayment.objects.get(worksheet=self.row)
  payment.snapshot.update(commission='12345678',extra_bonus='7654321',leave_bonus='3456789',
                          insurance_waived=True,insurance_deduction='0',paid_days=30,
                          calculation_policy={'insurance':15277885,'month_days':30})
  payment.save(update_fields=['snapshot'])
  before=payment.snapshot.copy()
  page=self.client.get(self.url+'generated/?month=1405/09&version=employee&issued=1')
  for label,amount in [('پورسانت فروش','12,345,678'),('پاداش مدیریت','26,388,995')]:
   self.assertContains(page,f"{label}</span><b class='number'>{amount}</b>")
  self.assertNotContains(page,'پاداش مرخصی استفاده‌نشده')
  self.assertNotContains(page,'جبران حق بیمه')
  self.assertContains(page,before['generated_payslip']['net_formatted'])
  payment.refresh_from_db()
  self.assertEqual(payment.snapshot,before)
