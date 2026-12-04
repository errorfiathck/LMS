from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .models import PayrollMonth,PayrollPayment,AuditLog
from .personnel_models import PersonnelRecord,AdminAccess
from .payroll import bounds
from datetime import timedelta
from decimal import Decimal

class PayrollLeaveOverrideTests(TestCase):
 def setUp(self):
  self.admin=get_user_model().objects.create_superuser(username='leave-pay-admin')
  self.user=get_user_model().objects.create_user(username='leave-pay-member')
  self.client=APIClient();self.client.force_authenticate(self.admin)
  self.url=f'/api/admin/personnel/payroll/{self.user.pk}/?month=1405/08&currency=rial'
  _,start,_=bounds('1405/08')
  self.record=PersonnelRecord.objects.create(user=self.user,kind='leave',title='Approved leave',status='approved',occurred_at=start+timedelta(hours=10),ended_at=start+timedelta(hours=11),minutes=60)
 def test_override_zero_and_restore_automatic_with_audit(self):
  before=self.client.get(self.url).data
  self.assertEqual(before['automatic_used_leave_minutes'],60)
  response=self.client.patch(self.url,{'revision':0,'leave_taken_override_minutes':240,'leave_override_reason':'Missing leave'},format='json')
  self.assertEqual(response.status_code,200,response.data);data=response.data
  self.assertEqual(data['automatic_used_leave_minutes'],60);self.assertEqual(data['used_leave_minutes'],240)
  self.assertEqual(data['unused_leave_minutes'],960);self.assertEqual(Decimal(data['leave_bonus']),11020000)
  self.assertEqual(data['leave_calculation_mode'],'manual')
  row=PayrollMonth.objects.get(user=self.user);self.assertEqual(row.leave_taken_override_minutes,240) # Minutes must never be currency-converted.
  self.assertEqual(PersonnelRecord.objects.filter(user=self.user,kind='leave').count(),1)
  self.record.refresh_from_db();self.assertEqual(self.record.minutes,60)
  self.assertEqual(AuditLog.objects.filter(action='payroll_updated').latest('id').metadata['previous_leave_override']['minutes'],None)
  response=self.client.patch(self.url,{'revision':1,'leave_taken_override_minutes':0},format='json')
  self.assertEqual(response.data['used_leave_minutes'],0);self.assertEqual(Decimal(response.data['leave_bonus']),13775000)
  response=self.client.patch(self.url,{'revision':2,'leave_taken_override_minutes':None},format='json')
  self.assertEqual(response.data['used_leave_minutes'],60);self.assertEqual(response.data['leave_calculation_mode'],'automatic');self.assertEqual(response.data['leave_override_reason'],'')
 def test_validation_month_isolation_and_over_allowance(self):
  for amount in [-1,44641,1.5,'bad']:
   self.assertEqual(self.client.patch(self.url,{'revision':0,'leave_taken_override_minutes':amount,'leave_override_reason':'Reason'},format='json').status_code,400)
  self.assertEqual(self.client.patch(self.url,{'revision':0,'leave_taken_override_minutes':20},format='json').status_code,400)
  result=self.client.patch(self.url,{'revision':0,'leave_taken_override_minutes':1500,'leave_override_reason':'Correction'},format='json')
  self.assertEqual(result.status_code,200,result.data);self.assertEqual(result.data['unused_leave_minutes'],0);self.assertEqual(Decimal(result.data['leave_bonus']),0)
  other=self.client.get(self.url.replace('1405/08','1405/09')).data;self.assertIsNone(other['leave_taken_override_minutes'])
  self.assertEqual(self.client.patch(self.url,{'revision':0,'leave_taken_override_minutes':10,'leave_override_reason':'Stale'},format='json').status_code,409)
 def test_permission_and_payslip_regeneration(self):
  result=self.client.patch(self.url,{'revision':0,'leave_taken_override_minutes':240,'leave_override_reason':'Correction'},format='json');self.assertEqual(result.status_code,200)
  pay=PayrollPayment.objects.get(worksheet__user=self.user)
  self.assertEqual(Decimal(pay.snapshot['leave_bonus']),11020000)
  self.assertEqual(pay.snapshot['used_leave_minutes'],240)
  original_net=pay.snapshot['total_salary']
  updated=self.client.patch(self.url,{'revision':1,'leave_taken_override_minutes':480},format='json');self.assertEqual(updated.status_code,200)
  room=f'/api/admin/personnel/payroll/{self.user.pk}/payment/?month=1405/08'
  data=self.client.get(room).data;self.assertTrue(data['stale']);self.assertEqual(data['snapshot']['total_salary'],original_net)
  generated=self.client.post(room.replace('/payment/','/payment/generate/'),{'revision':pay.revision,'worksheet_revision':2},format='json')
  self.assertEqual(generated.status_code,200,generated.data);self.assertEqual(generated.data['snapshot']['used_leave_minutes'],480)
  self.assertEqual(Decimal(generated.data['snapshot']['total_salary']),Decimal(updated.data['total_salary']))
  reader=get_user_model().objects.create_user(username='leave-pay-reader',is_staff=True);AdminAccess.objects.create(user=reader,grants={'payroll':'read'})
  self.client.force_authenticate(reader);self.assertEqual(self.client.get(self.url).status_code,200)
  self.assertEqual(self.client.patch(self.url,{'revision':2,'leave_taken_override_minutes':0,'leave_override_reason':'Blocked'},format='json').status_code,403)
 def test_new_override_metadata_does_not_invalidate_unchanged_payslips(self):
  from .payroll import details,rial_response
  from .payroll_payslips import build_payslip
  month,start,end=bounds('1405/08')
  current=rial_response(details(self.user,month,start,end))
  previous={key:value for key,value in current.items() if key not in ['automatic_used_leave_minutes','leave_taken_override_minutes','leave_override_reason','leave_calculation_mode']}
  self.assertEqual(build_payslip(self.user,current)['source_fingerprint'],build_payslip(self.user,previous)['source_fingerprint'])
 def test_leave_and_lateness_invoice_inputs(self):
  for revision,minutes,billed,bonus in [(0,134,120,12397500),(1,136,150,Decimal('12053125.00'))]:
   response=self.client.patch(self.url,{'revision':revision,'leave_taken_override_minutes':minutes,'leave_override_reason':'Correction'},format='json')
   self.assertEqual(response.status_code,200,response.data)
   self.assertEqual(response.data['used_leave_minutes'],minutes)
   self.assertEqual(response.data['used_leave_billed_minutes'],billed)
   self.assertEqual(Decimal(response.data['leave_bonus']),bonus)
  for source,amount in [('attendance_leave_return',9200),('attendance_tardiness',32000),('manual',4600)]:
   PersonnelRecord.objects.create(user=self.user,kind='penalty',status='active',title=source,source=source,
    occurred_at=self.record.occurred_at,minutes=2,amount_minor=amount*100)
  data=self.client.get(self.url).data
  self.assertEqual(Decimal(data['penalties']),458000)
  self.assertEqual({r['title']:(r['late_minutes'],Decimal(r['amount'])) for r in data['penalty_records']},
   {'attendance_leave_return':(2,92000),'attendance_tardiness':(2,320000),'manual':(None,46000)})
 def test_leave_allowance_and_bonus_prorate_with_workdays(self):
  response=self.client.patch(self.url,{'revision':0,'working_days_override':19},format='json')
  self.assertEqual(response.status_code,200,response.data)
  self.assertEqual(response.data['effective_leave_allowance_minutes'],750)
  self.assertEqual(response.data['used_leave_billed_minutes'],60)
  self.assertEqual(response.data['unused_leave_minutes'],690)
  self.assertEqual(Decimal(response.data['leave_bonus']),Decimal('7920625.00'))
  response=self.client.patch(self.url,{'revision':1,'working_days_override':0},format='json')
  self.assertEqual(response.data['effective_leave_allowance_minutes'],0)
  self.assertEqual(Decimal(response.data['leave_bonus']),0)
 def test_hourly_rate_by_family_status_and_fractional_hour(self):
  from .profile_models import UserProfile
  profile,_=UserProfile.objects.get_or_create(user=self.user)
  self.client.patch(self.url,{'revision':0,'leave_allowance_minutes':90},format='json')
  for status,children,rate,bonus in [
   ('single',0,'688750','344375.00'),('married',0,'688750','344375.00'),
   ('single',1,'688750','344375.00'),('married',1,'688750','344375.00'),
   ('married',3,'688750','344375.00'),('single',2,'688750','344375.00'),
  ]:
   profile.marital_status=status;profile.children_count=children;profile.save()
   data=self.client.get(self.url).data
   self.assertEqual(data['unused_leave_minutes'],30)
   self.assertEqual(Decimal(data['leave_hourly_rate_rials']),Decimal(rate))
   self.assertEqual(Decimal(data['leave_bonus']),Decimal(bonus))
   legacy=self.client.get(self.url.replace('&currency=rial','')).data
   self.assertEqual(legacy['leave_bonus']*10,Decimal(bonus))

 def test_refresh_issued_leave_preserves_original_payment(self):
  from django.utils import timezone
  from .models import PayrollPayment
  from .payroll_leave_reconciliation import reconcile_unused_leave
  result=self.client.patch(self.url,{'revision':0,'working_days_override':19},format='json')
  self.assertEqual(result.status_code,200)
  pay=PayrollPayment.objects.get()
  expected=Decimal(result.data['total_salary'])
  snapshot=pay.snapshot
  delta=1000000
  for key in ('leave_bonus','total_bonus','total_salary'):
   snapshot[key]=str(Decimal(snapshot[key])+delta)
  pay.completed_at=timezone.now()
  pay.receipt={'name':'keep.pdf','key':'kept'}
  pay.save()
  self.assertEqual(reconcile_unused_leave(),1)
  self.assertEqual(reconcile_unused_leave(),0)
  pay.refresh_from_db()
  self.assertEqual(Decimal(pay.snapshot['generated_payslip']['net']),expected)
  self.assertEqual(Decimal(pay.snapshot['post_payment_adjustment']['difference']),-delta)
  self.assertEqual(pay.receipt['name'],'keep.pdf')
