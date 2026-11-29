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
