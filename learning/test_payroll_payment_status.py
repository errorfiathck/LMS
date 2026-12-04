from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .models import PayrollMonth,PayrollPayment
from .personnel_models import AdminAccess
class PaymentStatusTests(TestCase):
 def setUp(self):
  self.admin=get_user_model().objects.create_superuser(username='status-admin')
  self.user=get_user_model().objects.create_user(username='status-user')
  self.row=PayrollMonth.objects.create(user=self.user,month='1405/09',revision=1)
  self.client=APIClient();self.client.force_authenticate(self.admin)
  self.base=f'/api/admin/personnel/payroll/{self.user.pk}/payment/'
  response=self.client.post(self.base+'?month=1405/09',{'revision':0,'worksheet_revision':1,'account_holder':'Holder','iban':'IR160180000000147609313012'},format='json')
  self.assertEqual(response.status_code,200,response.data)
 def action(self,name,revision):return self.client.post(self.base+name+'/?month=1405/09',{'revision':revision,'worksheet_revision':1},format='json')
 def test_completion_requires_receipt_and_explicit_confirmation(self):
  self.assertEqual(self.action('complete',1).status_code,400)
  pay=PayrollPayment.objects.get(worksheet=self.row);pay.receipt={'key':'kept','name':'receipt.pdf'};pay.save()
  response=self.action('complete',1);self.assertEqual(response.status_code,200,response.data);self.assertEqual(response.data['payment_status'],'completed')
  pay.refresh_from_db();self.assertEqual(pay.completed_by,self.admin)
  self.assertEqual(self.client.patch(f'/api/admin/personnel/payroll/{self.user.pk}/?month=1405/09',{'revision':1},format='json').status_code,409)
  self.assertEqual(self.action('generate',2).status_code,409)
  self.assertEqual(self.action('reopen',1).status_code,409)
  self.assertEqual(self.action('reopen',2).data['payment_status'],'in_progress')
 def test_month_filter_and_permissions(self):
  pay=PayrollPayment.objects.get(worksheet=self.row);self.assertIsNone(pay.completed_at)
  list_url='/api/admin/personnel/payroll/?month=1405/09&payment_status='
  self.assertIn(self.user.pk,[r['id'] for r in self.client.get(list_url+'in_progress').data['results']])
  self.assertNotIn(self.user.pk,[r['id'] for r in self.client.get(list_url+'completed').data['results']])
  self.assertEqual(self.client.get(list_url+'invalid').status_code,400)
  pay.receipt={'key':'kept','name':'receipt.pdf'};pay.save();self.action('complete',1)
  self.assertEqual([r['id'] for r in self.client.get(list_url+'completed').data['results']],[self.user.pk])
  self.assertEqual(self.client.get(list_url.replace('1405/09','1405/08')+'completed').data['results'],[])
  reader=get_user_model().objects.create_user(username='status-reader',is_staff=True);AdminAccess.objects.create(user=reader,grants={'payroll':'read'})
  self.client.force_authenticate(reader);self.assertEqual(self.action('reopen',2).status_code,403)
 def test_old_unpaid_shortfall_requires_regeneration(self):
  self.row.work_shortfall_minutes=136;self.row.save(update_fields=['work_shortfall_minutes'])
  pay=PayrollPayment.objects.get(worksheet=self.row)
  pay.snapshot['work_shortfall_minutes']=136
  pay.snapshot['work_shortfall_deduction']='2057000'
  pay.receipt={'key':'kept','name':'receipt.pdf'}
  pay.save()
  self.assertTrue(self.client.get(self.base+'?month=1405/09').data['stale'])
  self.assertEqual(self.action('complete',1).status_code,409)
  updated=self.action('generate',1)
  self.assertEqual(updated.status_code,200,updated.data)
  self.assertFalse(updated.data['stale'])
  self.assertEqual(updated.data['snapshot']['work_shortfall_billed_minutes'],150)
  self.assertEqual(self.action('complete',2).status_code,200)
 def test_policy_change_requires_regeneration_without_worksheet_edit(self):
  pay=PayrollPayment.objects.get(worksheet=self.row)
  pay.snapshot['commission']='12345'
  pay.receipt={'key':'kept','name':'receipt.pdf'}
  pay.save()
  room=self.client.get(self.base+'?month=1405/09').data
  self.assertEqual(room['worksheet_revision'],pay.snapshot['revision'])
  self.assertTrue(room['stale'])
  self.assertEqual(self.action('complete',1).status_code,409)
  self.assertEqual(self.action('generate',1).status_code,200)
  self.assertEqual(self.action('complete',2).status_code,200)

 def test_paid_adjustment_reissues_payslip_and_keeps_original_transfer(self):
  from decimal import Decimal
  from .models import AuditLog

  pay=PayrollPayment.objects.get(worksheet=self.row)
  pay.receipt={'key':'kept','name':'receipt.pdf'}
  pay.save()
  self.assertEqual(self.action('complete',1).status_code,200)
  pay.refresh_from_db()
  original=pay.snapshot
  completed_at=pay.completed_at
  url=f'/api/admin/personnel/payroll/{self.user.pk}/?month=1405/09&currency=rial'
  payload={'paid_adjustment':{'payment_revision':pay.revision,'reason':'Approved correction',
    'bonus_amount':1000000,'bonus_title':'Performance','commission':'2500000.50'}}
  result=self.client.patch(url,payload,format='json')
  self.assertEqual(result.status_code,200,result.data)
  expected=Decimal(original['total_salary'])+3500000+Decimal('.50')-Decimal(original['commission'])
  self.assertEqual(Decimal(result.data['total_salary']),expected)
  self.assertEqual(Decimal(result.data['post_payment_difference']),expected-Decimal(original['total_salary']))
  self.assertNotIn('settled_commission_review',result.data)
  pay.refresh_from_db()
  self.assertEqual(pay.completed_at,completed_at)
  self.assertEqual(pay.receipt['name'],'receipt.pdf')
  self.assertEqual(AuditLog.objects.get(action='payroll_paid_adjusted').metadata['previous_snapshot'],original)
  self.assertEqual(self.client.patch(url,payload,format='json').status_code,409)
  self.assertFalse(self.client.get(self.base+'?month=1405/09').data['payslip_outdated'])
  for version in ('management','employee'):
   html=self.client.get(self.base+f'generated/?month=1405/09&version={version}')
   self.assertContains(html,pay.snapshot['generated_payslip']['net_formatted'])
   if version=='management':
    self.assertContains(html,'فیش اصلاحی')
    self.assertContains(html,'1,000,000')
    self.assertNotContains(html,'محل امضا و اثر انگشت')
   else:
    self.assertNotContains(html,'فیش اصلاحی پس از پرداخت')
    self.assertContains(html,'کل حقوق و مزایای خود را در تاریخ ………… بابت کارکرد')
    self.assertContains(html,'محل امضا و اثر انگشت')
  replacement={'paid_adjustment':{'payment_revision':pay.revision,'reason':'Change the existing bonus',
    'rewards':[{'title':'Revised performance bonus','amount':1750000}]}}
  result=self.client.patch(url,replacement,format='json')
  self.assertEqual(result.status_code,200,result.data)
  self.assertEqual(Decimal(result.data['total_salary']),expected+750000)
  self.assertEqual(result.data['rewards'],replacement['paid_adjustment']['rewards'])
  pay.refresh_from_db()
  removed={'paid_adjustment':{'payment_revision':pay.revision,'reason':'Remove the bonus','rewards':[]}}
  result=self.client.patch(url,removed,format='json')
  self.assertEqual(result.status_code,200,result.data)
  self.assertEqual(Decimal(result.data['total_salary']),expected-1000000)
  self.assertEqual(result.data['rewards'],[])
  pay.refresh_from_db()
  reader=get_user_model().objects.create_user(username='adjustment-reader',is_staff=True)
  AdminAccess.objects.create(user=reader,grants={'payroll':'read'})
  payload['paid_adjustment']['payment_revision']=pay.revision
  self.client.force_authenticate(reader)
  self.assertEqual(self.client.patch(url,payload,format='json').status_code,403)

 def test_completed_sales_edit_recalculates_progressive_pay(self):
  from datetime import timedelta
  from decimal import Decimal
  from .payroll import bounds

  _,start,_=bounds(self.row.month)
  self.user.date_joined=start-timedelta(days=1)
  self.user.save(update_fields=['date_joined'])
  self.row.ai_sales=24500000
  self.row.trading_sales=8980000
  self.row.save()
  self.assertEqual(self.action('generate',1).status_code,200)
  pay=PayrollPayment.objects.get(worksheet=self.row)
  pay.receipt={'key':'kept','name':'receipt.pdf'}
  pay.save()
  self.assertEqual(self.action('complete',2).status_code,200)
  pay.refresh_from_db()
  old=pay.snapshot
  completed=pay.completed_at
  url=f'/api/admin/personnel/payroll/{self.user.pk}/?month=1405/09&currency=rial'
  payload={'paid_adjustment':{'payment_revision':pay.revision,'reason':'Correct source sales','ai_sales':2710200000}}
  response=self.client.patch(url,payload,format='json')
  self.assertEqual(response.status_code,200,response.data)
  current=response.data
  for key,expected in [('ai_sales',2710200000),('trading_sales',89800000),('total_sales',2800000000),
                       ('commission',270000000),('effective_base_salary',150000000),('insurance_deduction',0)]:
   self.assertEqual(Decimal(str(current[key])),expected)
  net=Decimal(old['total_salary'])+270000000+150000000-Decimal(old['effective_base_salary'])+Decimal(str(old['insurance_deduction']))
  self.assertEqual(Decimal(current['total_salary']),net)
  self.assertEqual(len(current['commission_blocks']),6)
  self.assertNotIn('settled_commission_review',current)
  self.assertEqual(self.client.patch(url,payload,format='json').status_code,409)
  pay.refresh_from_db()
  self.assertEqual(pay.completed_at,completed)
  self.assertEqual(pay.receipt['name'],'receipt.pdf')
  self.assertEqual(Decimal(pay.snapshot['generated_payslip']['net']),net)
  for version in ('management','employee'):
   self.assertContains(self.client.get(self.base+f'generated/?month=1405/09&version={version}'),
                       pay.snapshot['generated_payslip']['net_formatted'])
  self.row.refresh_from_db()
  self.assertEqual(self.row.ai_sales,24500000)

 def test_paid_leave_and_shortfall_reissue_and_reset(self):
  from decimal import Decimal
  pay=PayrollPayment.objects.get(worksheet=self.row)
  pay.receipt={'key':'kept','name':'receipt.pdf'}
  pay.save()
  self.assertEqual(self.action('complete',1).status_code,200)
  pay.refresh_from_db()
  before=pay.snapshot
  completed_at=pay.completed_at
  endpoint=self.base.replace('payment/','')+'?month=1405/09&currency=rial'
  payload={'payment_revision':pay.revision,'reason':'Attendance correction',
           'leave_taken_override_minutes':136,'work_shortfall_minutes':134}
  response=self.client.patch(endpoint,{'paid_adjustment':payload},format='json')
  self.assertEqual(response.status_code,200,response.data)
  self.assertEqual(response.data['used_leave_billed_minutes'],150)
  self.assertEqual(response.data['work_shortfall_billed_minutes'],120)
  self.assertEqual(Decimal(response.data['work_shortfall_deduction']),1815000)
  pay.refresh_from_db()
  snapshot=pay.snapshot
  expected=Decimal(before['total_salary'])-Decimal('1721875')-Decimal('1815000')
  self.assertEqual(Decimal(snapshot['total_salary']),expected)
  self.assertEqual(Decimal(snapshot['generated_payslip']['net']),expected)
  self.assertEqual(pay.receipt['key'],'kept')
  self.assertEqual(pay.completed_at,completed_at)
  self.assertEqual(self.client.patch(endpoint,{'paid_adjustment':payload},format='json').status_code,409)
  self.row.refresh_from_db()
  self.assertIsNone(self.row.leave_taken_override_minutes)
  self.assertEqual(self.row.work_shortfall_minutes,0)
  reset={'payment_revision':pay.revision,'reason':'Restore automatic leave',
         'leave_taken_override_minutes':None,'work_shortfall_minutes':0}
  response=self.client.patch(endpoint,{'paid_adjustment':reset},format='json')
  self.assertEqual(response.status_code,200,response.data)
  self.assertIsNone(response.data['leave_taken_override_minutes'])
  self.assertEqual(Decimal(response.data['total_salary']),Decimal(before['total_salary']))

 def test_unpaid_leave_amount_overrides_accept_exact_rials_and_can_reset(self):
  from decimal import Decimal
  endpoint=self.base.replace('payment/','')+'?month=1405/09&currency=rial'
  before=self.client.get(endpoint).data
  response=self.client.patch(endpoint,{'revision':1,'leave_bonus_override_rials':3595760,
                                      'shortfall_override_rials':1255},format='json')
  self.assertEqual(response.status_code,200,response.data)
  self.assertEqual(Decimal(response.data['leave_bonus']),3595760)
  self.assertEqual(Decimal(response.data['work_shortfall_deduction']),1255)
  for version in ('management','employee'):
   slip=self.client.get(self.base+'generated/?month=1405/09&version='+version)
   self.assertContains(slip,'1,255')
  response=self.client.patch(endpoint,{'revision':2,'leave_bonus_override_rials':None,
                                      'shortfall_override_rials':None},format='json')
  self.assertEqual(response.status_code,200,response.data)
  self.assertEqual(Decimal(response.data['total_salary']),Decimal(before['total_salary']))
