from django.test import SimpleTestCase,TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .sheba import sheba_bank,SHEBA_BANKS
from .models import PayrollMonth,PayrollPayment

def example(code):
 bban=code+'0'*18+'1'
 check=98-int(bban+'182700')%97
 return f'IR{check:02}'+bban

class BankDetectionTests(SimpleTestCase):
 def test_known_codes_and_normalization(self):
  for code,name in SHEBA_BANKS.items():
   result=sheba_bank(example(code));self.assertEqual(result['name'],name);self.assertEqual(result['status'],'known')
  iban='IR160180000000147609313012'
  for value in [iban.lower(),iban[2:],'IR16 0180-0000 0014 7609 3130 12',iban.translate(str.maketrans('0123456789','۰۱۲۳۴۵۶۷۸۹')),iban.translate(str.maketrans('0123456789','٠١٢٣٤٥٦٧٨٩'))]:
   self.assertEqual(sheba_bank(value)['name'],'بانک تجارت')
 def test_invalid_checksum_and_unknown_never_guess(self):
  self.assertEqual(sheba_bank('IR170180000000147609313012')['status'],'invalid')
  self.assertEqual(sheba_bank('6037991234567890')['name'],'')
  self.assertEqual(sheba_bank(example('999'))['status'],'unknown')
  self.assertEqual(sheba_bank('')['status'],'empty')

class PaymentBankTests(TestCase):
 def setUp(self):
  self.admin=get_user_model().objects.create_superuser(username='bank-admin')
  self.user=get_user_model().objects.create_user(username='bank-member')
  self.row=PayrollMonth.objects.create(user=self.user,month='1405/09',revision=1)
  self.client=APIClient();self.client.force_authenticate(self.admin)
  self.url=f'/api/admin/personnel/payroll/{self.user.pk}/payment/?month=1405/09'
 def test_server_ignores_wrong_bank_and_updates_on_iban_change(self):
  iban=example('018')
  response=self.client.post(self.url,{'revision':0,'worksheet_revision':1,'account_holder':'Holder','iban':iban.translate(str.maketrans('0123456789','۰۱۲۳۴۵۶۷۸۹')),'bank_name':'Wrong bank'},format='json')
  self.assertEqual(response.status_code,200,response.data);self.assertEqual(response.data['bank_name'],'بانک تجارت')
  pay=PayrollPayment.objects.get(worksheet=self.row);self.assertEqual(pay.iban,iban);self.assertEqual(pay.bank_name,'بانک تجارت')
  response=self.client.post(self.url,{'revision':1,'worksheet_revision':1,'iban':example('012')},format='json')
  self.assertEqual(response.status_code,200,response.data);self.assertEqual(response.data['bank_name'],'بانک ملت')
  pay.refresh_from_db();self.assertEqual(pay.bank_name,'بانک ملت')
  self.assertIn('بانک ملت',self.client.get(response.data['generated_payslip']['url']).content.decode())
 def test_existing_wrong_bank_display_and_exports_use_verified_iban(self):
  from .payroll import details,rial_response,bounds
  from zipfile import ZipFile
  from io import BytesIO
  month,start,end=bounds(self.row.month)
  pay=PayrollPayment.objects.create(worksheet=self.row,iban=example('054'),bank_name='Wrong',snapshot=rial_response(details(self.user,month,start,end)))
  response=self.client.get(self.url);self.assertEqual(response.data['bank_name'],'بانک پارسیان')
  pay.refresh_from_db();self.assertEqual(pay.bank_name,'Wrong') # A read is not a write.
  exported=self.client.get(self.url.replace('/payment/','/payment/export/'))
  with ZipFile(BytesIO(exported.content)) as z:self.assertIn('بانک پارسیان',z.read('xl/worksheets/sheet1.xml').decode())
 def test_unknown_valid_code_cannot_finalize(self):
  response=self.client.post(self.url,{'revision':0,'worksheet_revision':1,'account_holder':'Holder','iban':example('999'),'bank_name':'Guess'},format='json')
  self.assertEqual(response.status_code,400)
  self.assertFalse(PayrollPayment.objects.exists())
 def test_sync_is_idempotent_and_preserves_snapshot_and_documents(self):
  from django.core.management import call_command
  from io import StringIO
  pay=PayrollPayment.objects.create(worksheet=self.row,iban=example('018'),bank_name='Wrong',snapshot={'total_salary':'1000'},receipt={'key':'receipt'},payslip={'key':'slip'},account_holder='Holder',notes='Note')
  call_command('sync_payroll_banks',stdout=StringIO());pay.refresh_from_db();self.assertEqual(pay.bank_name,'Wrong')
  call_command('sync_payroll_banks',apply=True,stdout=StringIO());pay.refresh_from_db()
  self.assertEqual(pay.bank_name,'بانک تجارت');self.assertEqual(pay.snapshot,{'total_salary':'1000'})
  self.assertEqual(pay.receipt,{'key':'receipt'});self.assertEqual(pay.payslip,{'key':'slip'});self.assertEqual(pay.notes,'Note')
  revision=pay.revision
  call_command('sync_payroll_banks',apply=True,stdout=StringIO());pay.refresh_from_db();self.assertEqual(pay.revision,revision)
