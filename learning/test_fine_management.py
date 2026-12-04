from .test_payroll_leave_override import PayrollLeaveOverrideTests
from .personnel_models import PersonnelRecord
class FineManagementTests(PayrollLeaveOverrideTests):
 def test_waive_and_conflict(self):
  fine=PersonnelRecord.objects.create(user=self.user,kind='penalty',title='Fine',amount_minor=10000,occurred_at=self.record.occurred_at)
  url=f'/api/admin/personnel/payroll/{self.user.pk}/fines/manage/'
  body={'month':'1405/08','action':'waive','amount':400,'expected_total_minor':'10000','reason':'Approved waiver'}
  r=self.client.post(url,body,format='json');self.assertEqual(r.status_code,200,r.data)
  fine.refresh_from_db();self.assertEqual(fine.amount_minor,6000)
  self.assertEqual(self.client.post(url,body,format='json').status_code,409)
  body.update(amount=600,expected_total_minor='6000');self.assertEqual(self.client.post(url,body,format='json').status_code,200)
  fine.refresh_from_db();self.assertEqual(fine.amount_minor,0)
 def test_edit_archive_and_access(self):
  fine=PersonnelRecord.objects.create(user=self.user,kind='penalty',title='Fine',amount_minor=10000,occurred_at=self.record.occurred_at)
  url=f'/api/admin/personnel/payroll/{self.user.pk}/fines/manage/'
  body={'month':'1405/08','record_id':str(fine.pk),'action':'edit','amount':250,'expected_total_minor':'10000','reason':'Correction'}
  self.client.force_authenticate(self.user);self.assertEqual(self.client.post(url,body,format='json').status_code,403)
  self.client.force_authenticate(self.admin);self.assertEqual(self.client.post(url,body,format='json').status_code,200)
  fine.refresh_from_db();self.assertEqual(fine.amount_minor,2500)
  body.update(action='delete',expected_total_minor='2500');self.assertEqual(self.client.post(url,body,format='json').status_code,200)
  fine.refresh_from_db();self.assertIsNotNone(fine.archived_at)

 def test_completed_offense_actions_regenerate_net_without_reopening(self):
  from decimal import Decimal
  from django.utils import timezone
  from .models import PayrollPayment

  fines=[PersonnelRecord.objects.create(user=self.user,kind='penalty',title=title,amount_minor=10000,
          occurred_at=self.record.occurred_at) for title in ('Edit','Forgive','Delete')]
  saved=self.client.patch(self.url,{'revision':0},format='json')
  self.assertEqual(saved.status_code,200,saved.data)
  pay=PayrollPayment.objects.get()
  stamp=timezone.now()
  pay.completed_at=stamp
  pay.receipt={'name':'kept.pdf','key':'kept'}
  pay.save()
  net=Decimal(pay.snapshot['total_salary'])
  url=f'/api/admin/personnel/payroll/{self.user.pk}/fines/manage/'
  base={'month':'1405/08','expected_total_minor':'10000'}
  for fine, action, fields in zip(fines,('edit','waive','delete'),({'reason':'Correction','amount':250},{},{})):
   payload={**base,'record_id':str(fine.pk),'action':action,**fields}
   response=self.client.post(url,payload,format='json')
   self.assertEqual(response.status_code,200,response.data)
   self.assertEqual(self.client.post(url,payload,format='json').status_code,409)
  data=self.client.get(self.url).data
  self.assertEqual(Decimal(data['total_salary']),net+2750)
  self.assertEqual([line['id'] for line in data['penalty_records']],[str(fines[0].pk)])
  pay.refresh_from_db()
  self.assertEqual(pay.completed_at,stamp)
  self.assertEqual(pay.receipt['name'],'kept.pdf')
  self.assertEqual(Decimal(pay.snapshot['generated_payslip']['net']),net+2750)
