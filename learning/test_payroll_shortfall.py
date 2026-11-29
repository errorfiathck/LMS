from .test_payroll_leave_override import PayrollLeaveOverrideTests
from decimal import Decimal
class ShortfallTests(PayrollLeaveOverrideTests):
 def test_shortfall(self):
  before=self.client.get(self.url).data
  for revision,minutes,amount in [(0,60,907500),(1,90,1361250),(2,240,3630000),(3,1,0),(4,134,1815000),(5,135,2268750),(6,136,2268750),(7,0,0)]:
   r=self.client.patch(self.url,{'revision':revision,'work_shortfall_minutes':minutes},format='json')
   self.assertEqual(r.status_code,200,r.data)
   self.assertEqual(Decimal(r.data['work_shortfall_deduction']),amount)
   self.assertEqual(Decimal(before['total_salary'])-Decimal(r.data['total_salary']),amount)
  for v in [-1,44641,1.5]:
   self.assertEqual(self.client.patch(self.url,{'revision':8,'work_shortfall_minutes':v},format='json').status_code,400)

 def test_completed_payment_keeps_issued_rate_and_net(self):
  from .models import PayrollMonth,PayrollPayment
  from django.utils import timezone
  import copy
  self.client.patch(self.url,{'revision':0,'work_shortfall_minutes':60},format='json')
  row=PayrollMonth.objects.get(user=self.user);pay=PayrollPayment.objects.get(worksheet=row)
  # A completed payment issued using the previous hourly rate.
  pay.snapshot['work_shortfall_deduction']='692732'
  pay.snapshot['total_salary']=str(Decimal(pay.snapshot['total_salary'])+907500-692732)
  pay.snapshot['preliminary_balance']=pay.snapshot['total_salary']
  pay.completed_at=timezone.now();pay.save();before=copy.deepcopy(pay.snapshot)
  displayed=self.client.get(self.url).data
  self.assertEqual(Decimal(displayed['work_shortfall_deduction']),692732)
  self.assertEqual(displayed['total_salary'],before['total_salary'])
  batch=self.client.get('/api/admin/personnel/payroll/?month=1405/08&currency=rial&table=1').data
  item=next(r for r in batch['results'] if r['id']==self.user.pk)
  self.assertEqual(item['total_salary'],before['total_salary'])
  self.assertEqual(Decimal(item['work_shortfall_deduction']),692732)
  pay.refresh_from_db();self.assertEqual(pay.snapshot,before)
