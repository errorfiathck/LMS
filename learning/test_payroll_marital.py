from decimal import Decimal
from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .profile_models import UserProfile
from .payroll_payslips import build_payslip
from .payroll_compensation import prorated_rials

class MaritalPayrollTests(TestCase):
 def test_eligibility_currency_and_payslip(self):
  admin=get_user_model().objects.create_superuser(username='marital-admin')
  user=get_user_model().objects.create_user(username='marital-member')
  client=APIClient();client.force_authenticate(admin)
  url=f'/api/admin/personnel/payroll/{user.pk}/?month=1405/09&currency=rial'
  missing=client.get(url).data
  profile=UserProfile.objects.create(user=user,marital_status='married')
  married=client.get(url).data
  self.assertEqual(Decimal(married['total_salary'])-Decimal(missing['total_salary'])-Decimal(married['leave_bonus'])+Decimal(missing['leave_bonus']),prorated_rials(5000000,married['paid_days']))
  for status in ['single','']:
   profile.marital_status=status;profile.save()
   data=client.get(url).data
   self.assertEqual(Decimal(data['total_salary']),Decimal(missing['total_salary']))
   self.assertEqual(Decimal(data['marital_allowance']),0)
   slip=build_payslip(user,data)
   self.assertEqual(Decimal(next(r['amount'] for r in slip['benefits'] if r['key']=='marriage')),0)
   self.assertEqual(Decimal(slip['total_benefits'])-Decimal(slip['total_deductions']),Decimal(data['total_salary']))
   legacy=client.get(url.replace('&currency=rial','')).data
   self.assertEqual(Decimal(legacy['total_salary'])*10,Decimal(data['total_salary']))
  self.assertEqual(Decimal(build_payslip(user,married)['net']),Decimal(married['total_salary']))
