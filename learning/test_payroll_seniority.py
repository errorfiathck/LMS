from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import PayrollMonth, PayrollPayment
from .payroll_payslips import employee_payslip, simple_payslip


class MonthlySeniorityTests(TestCase):
    def test_settings_prorate_preserve_overrides_and_reissue_on_request(self):
        users = get_user_model().objects
        admin = users.create_superuser(username='seniority-admin')
        inherited = users.create_user(username='seniority-inherited')
        custom = users.create_user(username='seniority-custom')
        paid = users.create_user(username='seniority-paid')
        month = '?month=1405/09'
        base = '/api/admin/personnel/payroll/'
        client = APIClient()
        client.force_authenticate(admin)

        def worksheet(user, **values):
            return client.patch(f'{base}{user.pk}/{month}&currency=rial', {
                'revision': 0, 'working_days_override': 15, **values,
            }, format='json').data

        before = worksheet(inherited)
        worksheet(custom, seniority_allowance=1234007)
        worksheet(paid)
        payment = PayrollPayment.objects.get(worksheet__user=paid)
        payment.completed_at = timezone.now()
        payment.receipt = {'key': 'kept', 'name': 'receipt.pdf'}
        payment.save()
        old_net = Decimal(payment.snapshot['total_salary'])
        endpoint = base + 'settings/' + month
        values = client.get(endpoint).data['values']
        for revision, amount, apply_completed in [(0, 5000000, False), (1, 13854625, True)]:
            response = client.patch(endpoint, {**values, 'seniority': amount,
                                               'revision': revision, 'apply_completed': apply_completed}, format='json')
            self.assertEqual(response.status_code, 200, response.data)
            current = client.get(f'{base}{inherited.pk}/{month}&currency=rial').data
            self.assertEqual(Decimal(current['effective_base_salary']) - Decimal(before['effective_base_salary']), (amount + 1) // 2)
            self.assertEqual(PayrollMonth.objects.get(user=custom).seniority_allowance, Decimal('123400.7'))
            payment.refresh_from_db()
            self.assertEqual(Decimal(payment.snapshot['total_salary']), old_net + ((amount + 1) // 2 if apply_completed else 0))
            self.assertEqual(payment.receipt['key'], 'kept')
        for render in (simple_payslip, employee_payslip):
            slip = render(payment.snapshot['generated_payslip'], payment.snapshot)
            self.assertEqual(next(row['formatted'] for row in slip['simple_rows'] if row['key']=='seniority'), '6,927,313')
        new_user = users.create_user(username='seniority-new')
        self.assertEqual(Decimal(worksheet(new_user)['seniority_allowance']), 13854625)
