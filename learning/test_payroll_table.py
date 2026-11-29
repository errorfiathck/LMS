from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .profile_models import UserProfile
from .models import PayrollMonth,PayrollPayment

class PayrollTableTests(TestCase):
 def test_bank_and_values_available_without_creating_worksheet(self):
  admin=get_user_model().objects.create_superuser(username='table-admin')
  user=get_user_model().objects.create_user(username='table-member')
  UserProfile.objects.create(user=user,bank_account='IR160180000000147609313012',marital_status='married')
  client=APIClient();client.force_authenticate(admin)
  response=client.get(f'/api/admin/personnel/payroll/{user.pk}/?month=1405/09&currency=rial')
  self.assertEqual(response.status_code,200)
  self.assertIn('تجارت',response.data['bank_name'])
  for field in ['insurance_deduction','penalty_records','used_leave_minutes','late_with_leave','late_without_leave','paid_days','total_sales','total_salary','iban']:
   self.assertIn(field,response.data)
  self.assertFalse(PayrollMonth.objects.filter(user=user).exists())
  self.assertFalse(PayrollPayment.objects.filter(worksheet__user=user).exists())
 def test_batch_loads_every_filtered_row_and_matches_individual_calculations(self):
  admin=get_user_model().objects.create_superuser(username='table-bulk-admin')
  users=[get_user_model().objects.create_user(username=f'batch-{i}',first_name=f'Member {i}') for i in range(35)]
  client=APIClient();client.force_authenticate(admin)
  url='/api/admin/personnel/payroll/?month=1405/09&currency=rial&table=1&search=batch-'
  response=client.get(url)
  self.assertEqual(response.status_code,200)
  self.assertEqual(len(response.data['results']),35)
  for row in response.data['results']:
   self.assertIn('payment',row)
   self.assertIn('penalty_records',row)
   self.assertIn('revision',row)
  row=response.data['results'][0]
  individual=client.get(f'/api/admin/personnel/payroll/{row["id"]}/?month=1405/09&currency=rial').data
  for key in ['total_salary','penalties','insurance_deduction','paid_days','total_sales','marital_allowance_adjustment']:
   self.assertEqual(row[key],individual[key])
  self.assertEqual(PayrollMonth.objects.filter(user__in=users).count(),0)
  self.assertEqual(PayrollPayment.objects.filter(worksheet__user__in=users).count(),0)
