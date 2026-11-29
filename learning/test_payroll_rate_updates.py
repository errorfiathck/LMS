import copy
from decimal import Decimal
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient
from .models import PayrollMonth,PayrollPayment,AuditLog
from .payroll_rate_updates import refresh_unpaid_shortfall_rate
from .payroll_payslips import build_payslip

class ShortfallRateRefreshTests(TestCase):
 def setUp(self):
  self.admin=get_user_model().objects.create_superuser(username='rate-refresh-admin')
  self.client=APIClient();self.client.force_authenticate(self.admin)
 def legacy_payment(self,name,completed=False,stale=False):
  user=get_user_model().objects.create_user(username=name)
  response=self.client.patch(f'/api/admin/personnel/payroll/{user.pk}/?month=1405/09&currency=rial',{'revision':0,'work_shortfall_minutes':90},format='json')
  self.assertEqual(response.status_code,200,response.data)
  row=PayrollMonth.objects.get(user=user);pay=PayrollPayment.objects.get(worksheet=row)
  snapshot=copy.deepcopy(pay.snapshot);snapshot['work_shortfall_deduction']='1039098'
  snapshot['total_salary']=str(Decimal(snapshot['total_salary'])+1361250-1039098)
  snapshot['preliminary_balance']=snapshot['total_salary'];snapshot['generated_payslip']=build_payslip(user,snapshot)
  pay.snapshot=snapshot;pay.reference='preserved';pay.receipt={'name':'kept.pdf','key':'kept'}
  if completed:pay.completed_at=timezone.now();pay.completed_by=self.admin
  pay.save()
  if stale:row.revision+=1;row.save()
  return row,pay
 def test_refresh_is_exact_audited_idempotent_and_preserves_completed(self):
  row,pay=self.legacy_payment('unpaid-rate')
  _,completed=self.legacy_payment('completed-rate',completed=True)
  _,stale=self.legacy_payment('stale-rate',stale=True)
  completed_before=copy.deepcopy(completed.snapshot);old_net=Decimal(pay.snapshot['total_salary'])
  self.assertEqual(refresh_unpaid_shortfall_rate(),2)
  pay.refresh_from_db();row.refresh_from_db();completed.refresh_from_db();stale.refresh_from_db()
  self.assertEqual(Decimal(pay.snapshot['work_shortfall_deduction']),1361250)
  self.assertEqual(old_net-Decimal(pay.snapshot['total_salary']),322152)
  self.assertEqual(pay.snapshot['revision'],row.revision)
  self.assertEqual(pay.reference,'preserved');self.assertEqual(pay.receipt['key'],'kept');self.assertIsNone(pay.completed_at)
  self.assertEqual(completed.snapshot,completed_before)
  self.assertNotEqual(stale.snapshot['revision'],stale.worksheet.revision)
  self.assertEqual(AuditLog.objects.filter(action='payroll_shortfall_rate_updated').count(),2)
  self.assertEqual(refresh_unpaid_shortfall_rate(),0)
 def test_invalid_snapshot_rolls_back_the_whole_refresh(self):
  _,pay=self.legacy_payment('valid-rate');_,invalid=self.legacy_payment('invalid-rate')
  before=copy.deepcopy(pay.snapshot);invalid.snapshot['work_shortfall_minutes']=-1;invalid.save()
  with self.assertRaises(ValueError):refresh_unpaid_shortfall_rate()
  pay.refresh_from_db();self.assertEqual(pay.snapshot,before)
  self.assertFalse(AuditLog.objects.filter(action='payroll_shortfall_rate_updated').exists())
 def test_insurance_refresh_preserves_receipts_and_completed_history(self):
  from .payroll_insurance_updates import refresh_unpaid_insurance
  row,pay=self.legacy_payment('insurance-unpaid')
  _,completed=self.legacy_payment('insurance-complete',completed=True)
  for item in [pay,completed]:
   item.snapshot['ai_sales']=1948000000
   item.snapshot['trading_sales']=0
   previous_insurance=Decimal(str(item.snapshot['insurance_deduction']))
   item.snapshot['total_salary']=str(Decimal(item.snapshot['total_salary'])+previous_insurance-16000000)
   item.snapshot['insurance_deduction']=16000000
   item.snapshot['insurance_waived']=False
   item.save()
  old=Decimal(pay.snapshot['total_salary']);history=copy.deepcopy(completed.snapshot)
  self.assertEqual(refresh_unpaid_insurance(),1)
  pay.refresh_from_db();completed.refresh_from_db()
  self.assertEqual(pay.snapshot['insurance_deduction'],0)
  self.assertTrue(pay.snapshot['insurance_waived'])
  self.assertEqual(Decimal(pay.snapshot['total_salary']),old+16000000)
  self.assertEqual(pay.receipt['key'],'kept')
  self.assertEqual(completed.snapshot,history)
  self.assertEqual(refresh_unpaid_insurance(),0)
 def test_progressive_refresh_corrects_base_and_preserves_completed(self):
  from .payroll_progressive_updates import refresh_unpaid_progressive
  _,pay=self.legacy_payment('progressive-unpaid')
  _,completed=self.legacy_payment('progressive-completed',completed=True)
  for item in [pay,completed]:
   item.snapshot.update(first_month=False,ai_sales=5000000000,trading_sales=0,prorated=True,paid_days=15,seniority_allowance=0,effective_base_salary='111612750',commission='760000000',commission_blocks=[])
   snap=item.snapshot
   snap['total_bonus']=str(Decimal(str(snap['extra_bonus']))+Decimal(str(snap['leave_bonus']))+Decimal(snap['commission']))
   snap['total_salary']=str(Decimal(snap['effective_base_salary'])+Decimal(str(snap['child_allowance']))-Decimal(str(snap['marital_allowance_adjustment']))+Decimal(snap['total_bonus'])-Decimal(str(snap['penalties']))-Decimal(str(snap['insurance_deduction']))-Decimal(snap['work_shortfall_deduction']))
   item.save()
  old=Decimal(pay.snapshot['total_salary']);history=copy.deepcopy(completed.snapshot)
  self.assertEqual(refresh_unpaid_progressive(),1)
  pay.refresh_from_db();completed.refresh_from_db()
  self.assertEqual(Decimal(pay.snapshot['effective_base_salary']),75000000)
  self.assertEqual(Decimal(pay.snapshot['total_salary']),old+75000000-111612750+Decimal(pay.snapshot['commission'])-760000000)
  self.assertEqual(len(pay.snapshot['commission_blocks']),10)
  self.assertEqual(completed.snapshot,history)
  self.assertEqual(refresh_unpaid_progressive(),0)
