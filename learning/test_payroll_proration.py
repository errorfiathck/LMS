from .test_payroll_leave_override import PayrollLeaveOverrideTests
from .payroll import bounds
from decimal import Decimal
from datetime import timedelta
class ProrationTests(PayrollLeaveOverrideTests):
 def test_midmonth_and_fullmonth(self):
  _,start,end=bounds('1405/08')
  self.user.date_joined=start+timedelta(days=15);self.user.save()
  r=self.client.patch(self.url,{'revision':0,'seniority_allowance':3000000},format='json')
  self.assertEqual(r.status_code,200,r.data)
  self.assertTrue(r.data['prorated']);self.assertEqual(r.data['paid_days'],15)
  self.assertEqual(Decimal(r.data['effective_base_salary']),110627750)
  self.user.date_joined=start;self.user.save()
  r=self.client.get(self.url)
  self.assertTrue(r.data['first_month'])
  self.assertEqual(Decimal(r.data['effective_base_salary']),221255500)
 def test_manual_days_zero_restore_and_validation(self):
  r=self.client.patch(self.url,{'revision':0,'working_days_override':10},format='json')
  self.assertEqual(r.status_code,200,r.data);self.assertEqual(r.data['paid_days'],10)
  self.assertEqual(Decimal(r.data['effective_base_salary']),Decimal(72751833))
  r=self.client.patch(self.url,{'revision':1,'working_days_override':0},format='json')
  self.assertEqual(r.status_code,200,r.data);self.assertEqual(Decimal(r.data['effective_base_salary']),0)
  r=self.client.patch(self.url,{'revision':2,'working_days_override':None},format='json')
  self.assertEqual(r.status_code,200,r.data);self.assertIsNone(r.data['working_days_override'])
  for days in [-1,32,1.5]:self.assertEqual(self.client.patch(self.url,{'revision':3,'working_days_override':days},format='json').status_code,400)
