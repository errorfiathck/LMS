import tempfile
from io import BytesIO
from zipfile import ZipFile
from django.test import TestCase, override_settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient
from .models import PayrollMonth,PayrollPayment
from .personnel_models import AdminAccess

class PaymentRoomTests(TestCase):
 def setUp(self):
  self.admin=get_user_model().objects.create_superuser(username='payment-admin')
  self.user=get_user_model().objects.create_user(username='09121112233',first_name='Test')
  self.row=PayrollMonth.objects.create(user=self.user,month='1405/09',revision=1)
  self.client=APIClient();self.client.force_authenticate(self.admin)
  self.url=f'/api/admin/personnel/payroll/{self.user.pk}/payment/?month=1405/09'
  self.payload={'revision':0,'worksheet_revision':1,'account_holder':'Test Person','bank_name':'Bank','iban':'IR160180000000147609313012'}
 def test_previews_unsaved_month_without_issuing_payment(self):
  url=self.url.replace('1405/09','1405/08')
  response=self.client.get(url)
  self.assertEqual(response.status_code,200,response.data)
  self.assertEqual(response.data['payment_status'],'not_started')
  self.assertFalse(response.data['issued'])
  self.assertFalse(PayrollMonth.objects.filter(user=self.user,month='1405/08').exists())
  self.assertEqual(self.client.post(url,self.payload,format='multipart').status_code,404)
  self.assertFalse(self.client.get(self.url).data['issued'])
 def test_save_snapshot_export_and_month_isolation(self):
  response=self.client.post(self.url,self.payload,format='multipart');self.assertEqual(response.status_code,200,response.data)
  self.assertTrue(response.data['issued']);self.assertEqual(response.data['snapshot']['month'],'1405/09')
  original=response.data['snapshot']['total_salary']
  self.row.extra_bonus=100;self.row.revision+=1;self.row.save()
  response=self.client.get(self.url);self.assertTrue(response.data['stale']);self.assertEqual(response.data['snapshot']['total_salary'],original)
  self.assertEqual(self.client.post(self.url,self.payload,format='multipart').status_code,409)
  response=self.client.get(self.url.replace('/payment/','/payment/export/'))
  self.assertEqual(response.status_code,200)
  with ZipFile(BytesIO(response.content)) as z:
   xml=z.read('xl/worksheets/sheet1.xml').decode();self.assertIn('IR160180000000147609313012',xml);self.assertIn('1405/09',xml);self.assertIn('خالص پرداختی',xml)
 def test_documents_and_permissions(self):
  with tempfile.TemporaryDirectory() as root,override_settings(VIDEO_ROOT=root):
   bad={**self.payload,'receipt':SimpleUploadedFile('bad.pdf',b'bad',content_type='application/pdf')}
   self.assertEqual(self.client.post(self.url,bad,format='multipart').status_code,400)
   self.assertEqual(PayrollPayment.objects.count(),0)
   data={**self.payload,'receipt':SimpleUploadedFile('receipt.pdf',b'%PDF-1.4\nreceipt',content_type='application/pdf')}
   response=self.client.post(self.url,data,format='multipart');self.assertEqual(response.status_code,200,response.data)
   url=response.data['receipt']['url'];self.assertEqual(self.client.get(url).status_code,200)
   reader=get_user_model().objects.create_user(username='reader',is_staff=True);AdminAccess.objects.create(user=reader,grants={'payroll':'read'})
   self.client.force_authenticate(reader);self.assertEqual(self.client.get(url).status_code,200);self.assertEqual(self.client.post(self.url,self.payload).status_code,403)
   self.client.force_authenticate(self.user);self.assertEqual(self.client.get(url).status_code,403)
 def test_invalid_iban_and_automatic_bank(self):
  self.assertEqual(self.client.post(self.url,{**self.payload,'iban':'IR123'},format='multipart').status_code,400)
  response=self.client.post(self.url,{**self.payload,'bank_name':''},format='multipart')
  self.assertEqual(response.status_code,200,response.data);self.assertEqual(response.data['bank_name'],'بانک تجارت')
 def test_reissue_retains_documents_and_previous_snapshot(self):
  with tempfile.TemporaryDirectory() as root,override_settings(VIDEO_ROOT=root):
   payload={**self.payload,'receipt':SimpleUploadedFile('receipt.pdf',b'%PDF-1.4\nreceipt',content_type='application/pdf')}
   initial=self.client.post(self.url,payload,format='multipart').data
   self.assertEqual(initial['payment_status'],'completed')
   reopened=self.client.post(self.url.replace('/payment/','/payment/reopen/'),{'revision':1,'worksheet_revision':1},format='json')
   self.assertEqual(reopened.status_code,200,reopened.data)
   self.row.extra_bonus=500;self.row.revision=2;self.row.save()
   new=self.client.post(self.url,{**self.payload,'revision':2,'worksheet_revision':2,'notes':'=not a formula'},format='multipart')
   self.assertEqual(new.status_code,200,new.data);self.assertEqual(new.data['receipt'],initial['receipt']);self.assertFalse(new.data['stale'])
   from .models import AuditLog
   audit=AuditLog.objects.filter(action='payroll_payment_saved').latest('id')
   self.assertEqual(audit.metadata['previous']['snapshot']['total_salary'],initial['snapshot']['total_salary'])
   result=self.client.get(self.url.replace('/payment/','/payment/export/'))
   from xml.etree import ElementTree
   with ZipFile(BytesIO(result.content)) as z:
    for name in z.namelist():ElementTree.fromstring(z.read(name))
    self.assertNotIn(b'<f>',z.read('xl/worksheets/sheet1.xml'))
 def test_saved_flag_after_worksheet_save(self):
  endpoint=f'/api/admin/personnel/payroll/{self.user.pk}/?month=1405/08'
  self.assertFalse(self.client.get(endpoint).data['saved'])
  self.assertTrue(self.client.patch(endpoint,{'revision':0},format='json').data['saved'])

 def test_receipt_upload_completes_atomically_and_is_visible_in_batch(self):
  with tempfile.TemporaryDirectory() as root,override_settings(VIDEO_ROOT=root):
   upload=SimpleUploadedFile('receipt.pdf',b'%PDF-1.4\nreceipt',content_type='application/pdf')
   result=self.client.post(self.url,{**self.payload,'receipt':upload},format='multipart')
   self.assertEqual(result.status_code,200,result.data)
   self.assertEqual(result.data['payment_status'],'completed')
   pay=PayrollPayment.objects.get(worksheet=self.row)
   self.assertIsNotNone(pay.completed_at);self.assertEqual(pay.completed_by,self.admin)
   self.assertIn('generated_payslip',pay.snapshot)
   self.assertEqual(self.client.get(result.data['receipt']['url']).status_code,200)
   self.assertEqual(self.client.get(result.data['generated_payslip']['url']).status_code,200)
   batch=self.client.get('/api/admin/personnel/payroll/?month=1405/09&currency=rial&table=1&payment_status=completed').data
   item=next(r for r in batch['results'] if r['id']==self.user.pk)
   self.assertEqual(item['payment']['payment_status'],'completed')
   self.assertEqual(item['payment']['receipt']['url'],result.data['receipt']['url'])
   self.assertEqual(self.client.patch(f'/api/admin/personnel/payroll/{self.user.pk}/?month=1405/09',{'revision':1},format='json').status_code,409)
 def test_completed_receipt_replacement_preserves_financial_snapshot(self):
  from .models import AuditLog
  with tempfile.TemporaryDirectory() as root,override_settings(VIDEO_ROOT=root):
   initial=self.client.post(self.url,{**self.payload,'receipt':SimpleUploadedFile('old.pdf',b'%PDF-1.4\nold',content_type='application/pdf')},format='multipart').data
   pay=PayrollPayment.objects.get();before=pay.snapshot;stamp=pay.completed_at
   self.row.extra_bonus=999999;self.row.save()
   replacement=self.client.post(self.url,{'revision':pay.revision,'worksheet_revision':1,'receipt':SimpleUploadedFile('new.pdf',b'%PDF-1.4\nnew',content_type='application/pdf')},format='multipart')
   self.assertEqual(replacement.status_code,200,replacement.data)
   pay.refresh_from_db();self.assertEqual(pay.snapshot,before);self.assertEqual(pay.completed_at,stamp)
   self.assertNotEqual(initial['receipt']['url'],replacement.data['receipt']['url'])
   self.assertEqual(pay.receipt['name'],'new.pdf')
   self.assertTrue(AuditLog.objects.filter(action='payroll_receipt_replaced').exists())
   self.assertEqual(self.client.post(self.url,{'revision':pay.revision,'worksheet_revision':1,'notes':'change'},format='multipart').status_code,409)
   self.assertEqual(self.client.post(self.url,{'revision':1,'worksheet_revision':1,'receipt':SimpleUploadedFile('new.pdf',b'%PDF-1.4\nnew',content_type='application/pdf')},format='multipart').status_code,409)
