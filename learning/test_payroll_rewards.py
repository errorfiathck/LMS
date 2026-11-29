from .test_payroll_leave_override import PayrollLeaveOverrideTests
from decimal import Decimal
class RewardsTests(PayrollLeaveOverrideTests):
 def test_rewards_sum_edit_remove(self):
  before=self.client.get(self.url).data
  r=self.client.patch(self.url,{'revision':0,'rewards':[{'title':'First','amount':1000000},{'title':'Second','amount':2000000}]},format='json')
  self.assertEqual(r.status_code,200,r.data);self.assertEqual(Decimal(r.data['extra_bonus']),3000000)
  self.assertEqual(Decimal(r.data['total_salary'])-Decimal(before['total_salary']),3000000)
  r=self.client.patch(self.url,{'revision':1,'rewards':[]},format='json');self.assertEqual(r.status_code,200);self.assertEqual(Decimal(r.data['extra_bonus']),0)
  r=self.client.patch(self.url,{'revision':2,'rewards':[{'title':'','amount':-10}]},format='json');self.assertEqual(r.status_code,400)

 def test_single_rial_amount_survives_worksheet_save_and_issue(self):
  from .models import PayrollPayment
  before=self.client.get(self.url).data
  rewards=[{'title':'Performance','amount':20896484}]
  response=self.client.patch(self.url,{'revision':0,'rewards':rewards},format='json')
  self.assertEqual(response.status_code,200,response.data)
  self.assertEqual(Decimal(response.data['extra_bonus']),20896484)
  net=Decimal(before['total_salary'])+20896484
  self.assertEqual(Decimal(response.data['total_salary']),net)
  self.assertEqual(self.client.get(self.url).data['rewards'],rewards)
  self.assertEqual(Decimal(self.client.get(self.url.replace('currency=rial','currency=toman')).data['extra_bonus']),
                   Decimal('2089648.4'))
  snapshot=PayrollPayment.objects.get().snapshot
  self.assertEqual(Decimal(snapshot['total_salary']),net)
  self.assertEqual(Decimal(snapshot['generated_payslip']['net']),net)
