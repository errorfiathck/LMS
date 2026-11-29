from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .models import PayrollMonth,PayrollPayment
from .personnel_models import AdminAccess
class PayrollMonthIndexTests(TestCase):
 def test_month_index_is_private_sorted_and_read_only(self):
  admin=get_user_model().objects.create_superuser(username='month-admin')
  user=get_user_model().objects.create_user(username='month-user')
  other=get_user_model().objects.create_user(username='month-other')
  older=PayrollMonth.objects.create(user=user,month='1405/08',revision=2)
  PayrollMonth.objects.create(user=user,month='1405/09')
  PayrollMonth.objects.create(user=other,month='1405/07')
  PayrollPayment.objects.create(worksheet=older,iban='IR160180000000147609313012',snapshot={'revision':1,'total_salary':'123456','generated_payslip':{'template_version':2}},receipt={'name':'receipt.pdf'})
  client=APIClient();client.force_authenticate(admin)
  url=f'/api/admin/personnel/payroll/{user.pk}/months/'
  response=client.get(url);self.assertEqual(response.status_code,200,response.data)
  self.assertEqual([r['month'] for r in response.data['results']],['1405/09','1405/08'])
  row=response.data['results'][1];self.assertTrue(row['receipt']);self.assertTrue(row['issued']);self.assertTrue(row['stale']);self.assertEqual(row['bank_name'],'بانک تجارت')
  self.assertEqual(PayrollMonth.objects.count(),3);self.assertEqual(PayrollPayment.objects.count(),1)
  reader=get_user_model().objects.create_user(username='month-reader',is_staff=True);AdminAccess.objects.create(user=reader,grants={'payroll':'read'})
  client.force_authenticate(reader);self.assertFalse(client.get(url).data['can_edit'])
  client.force_authenticate(user);self.assertEqual(client.get(url).status_code,403)
  client.force_authenticate(other);self.assertEqual(client.get(url).status_code,403)
