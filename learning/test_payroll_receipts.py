from contextlib import closing
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from .models import PayrollMonth, PayrollPayment
from .personnel_models import AdminAccess


class PayrollReceiptTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.admin = users.create_superuser(username='receipt-admin')
        self.employee = users.create_user(username='receipt-employee')
        self.client = APIClient()
        self.client.force_authenticate(self.admin)
        self.base = f'/api/admin/personnel/payroll/{self.employee.pk}/payment/'
        self.month_query = '?month=1405%2F09'
        self.endpoint = self.base + 'receipts/' + self.month_query
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        override = self.settings(VIDEO_ROOT=directory.name)
        override.enable()
        self.addCleanup(override.disable)

    def upload(self, name):
        file = SimpleUploadedFile(name, b'%PDF-1.4\nexample', content_type='application/pdf')
        return self.client.post(self.endpoint, {'receipt': file}, format='multipart')

    def test_attach_view_and_remove_for_completed_payment(self):
        response = self.upload('first.pdf')
        self.assertEqual(response.status_code, 200, response.data)
        first, = response.data['receipts']
        pay = PayrollPayment.objects.get(worksheet__user=self.employee)
        self.assertIsNone(pay.completed_at)
        issued = pay.snapshot
        pay.iban = 'IR160180000000147609313012'
        pay.save(update_fields=['iban'])
        complete = self.client.post(self.base + 'complete/' + self.month_query, {
            'revision': pay.revision, 'worksheet_revision': pay.worksheet.revision,
        }, format='json')
        self.assertEqual(complete.status_code, 200, complete.data)

        response = self.upload('second.pdf')
        self.assertEqual(response.status_code, 200, response.data)
        retained, second = response.data['receipts']
        self.assertEqual(retained, first)
        for info in response.data['receipts']:
            with closing(self.client.get(info['url'])) as file_response:
                self.assertEqual(file_response.status_code, 200)
                self.assertEqual(file_response['Content-Type'], 'application/pdf')
                self.assertEqual(b''.join(file_response.streaming_content), b'%PDF-1.4\nexample')

        removed = self.client.delete(self.endpoint + '&receipt=' + first['id'])
        self.assertEqual(removed.data['receipts'], [second])
        self.assertEqual(self.client.get(first['url']).status_code, 404)
        self.assertEqual(self.client.get(self.base + 'receipt/' + self.month_query + '&v=' + first['id'][:12]).status_code, 404)
        self.assertEqual(self.client.get(second['url']).status_code, 200)

        pay.refresh_from_db()
        self.assertIsNotNone(pay.completed_at)
        self.assertEqual(pay.snapshot, issued)
        self.assertEqual(pay.receipt['name'], 'second.pdf')

    def test_read_grant_can_preview_but_cannot_change_receipts(self):
        receipt, = self.upload('private.pdf').data['receipts']
        reader = get_user_model().objects.create_user(username='receipt-reader', is_staff=True)
        AdminAccess.objects.create(user=reader, grants={'payroll': 'read'})
        self.client.force_authenticate(reader)
        self.assertEqual(self.client.get(receipt['url']).status_code, 200)
        self.assertEqual(self.client.delete(self.endpoint + '&receipt=' + receipt['id']).status_code, 403)
        self.assertEqual(self.upload('blocked.pdf').status_code, 403)
        self.client.force_authenticate(self.employee)
        self.assertEqual(self.client.get(receipt['url']).status_code, 403)

    def test_draft_versions_are_read_only_before_payment(self):
        for version in ('management', 'employee'):
            page = self.client.get(self.base + 'generated/' + self.month_query + '&version=' + version)
            self.assertContains(page, 'پیش‌نمایش')
        self.assertNotContains(page, 'محل امضا و اثر انگشت')
        self.assertFalse(PayrollMonth.objects.filter(user=self.employee).exists())
        self.assertFalse(PayrollPayment.objects.filter(worksheet__user=self.employee).exists())
