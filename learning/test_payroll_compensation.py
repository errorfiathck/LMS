from datetime import timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from .models import PayrollMonth, PayrollPayment
from .payroll import bounds
from .payroll_compensation import BASE_SALARY_TOMANS, family_allowance, sales_compensation
from .profile_models import UserProfile


class FamilyAllowanceTests(TestCase):
    def test_exact_rial_conversion_and_children(self):
        user = get_user_model().objects.create_user(username='family-test')
        self.assertEqual(BASE_SALARY_TOMANS, 21825550)
        self.assertEqual(family_allowance(user)['child_allowance'], 0)
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.marital_status = 'married'
        profile.children_count = 2
        profile.save()
        allowance = family_allowance(user)
        self.assertEqual(allowance['child_allowance'], 3325110)
        self.assertEqual(allowance['marital_allowance'], 500000)
        for count, payable in [(0, 0), (1, 1662555), (2, 3325110), (4, 3325110)]:
            profile.children_count = count
            profile.save(update_fields=['children_count'])
            data = family_allowance(user)
            self.assertEqual(data['children_count'], count)
            self.assertEqual(data['child_allowance'], payable)



class SalesCompensationTests(TestCase):
    def setUp(self):
        self.month, self.start, self.end = bounds('1405/09')
        self.admin = get_user_model().objects.create_superuser(username='commission-admin')
        self.user = get_user_model().objects.create_user(username='commission-user', date_joined=self.start-timedelta(days=1))
        self.client = APIClient()
        self.client.force_authenticate(self.admin)
        self.url = f'/api/admin/personnel/payroll/{self.user.pk}/?month={self.month}&currency=rial'

    def test_thresholds_and_partial_blocks(self):
        cases = [(149999990, 0), (499999990, 0), (500000000, 20000000), (1400000000, 56000000),
                 (1499999990, '59999999.60'),
                 (1500000000, 90000000), (2300000000, 138000000),
                 (2300000010, 190000001), (2500000000, 210000000), (2750000000, 260000000),
                 (2800000000, 270000000), (2999999990, 309999998), (3000000000, 310000000), (3500000000, 410000000), (3250000000, 360000000), (10000000000, 1710000000)]
        for sales, expected in cases:
            with self.subTest(sales=sales):
                rial = sales_compensation(sales, currency='rial')
                toman = sales_compensation(sales // 10)
                self.assertEqual(Decimal(rial['commission']), Decimal(expected))
                self.assertEqual(Decimal(toman['commission']) * 10, Decimal(expected))

    def test_partial_sixth_block_is_prorated(self):
        data = sales_compensation(2800000000, currency='rial')
        blocks = data['commission_blocks']
        self.assertEqual(sum(Decimal(b['commission']) for b in blocks[:5]), 210000000)
        self.assertEqual(blocks[5]['sales'], 300000000)
        self.assertEqual(Decimal(blocks[5]['commission']), 60000000)

    def test_completed_commission_is_reconciled_using_issued_sales(self):
        row = PayrollMonth.objects.create(user=self.user, month=self.month, ai_sales=280000000)
        pay = PayrollPayment.objects.create(worksheet=row, completed_at=timezone.now(), snapshot={
            'total_sales': '2800000000', 'commission': '320000000.00',
            'total_salary': '470000000.00',
        })
        # The reconciliation must still use the sales on the issued record.
        PayrollMonth.objects.filter(pk=row.pk).update(ai_sales=300000000)
        for suffix, divisor in [('&currency=rial', 1), ('&currency=toman', 10)]:
            data = self.client.get(self.url.split('&currency=')[0] + suffix).data
            self.assertEqual(Decimal(data['commission']), Decimal(320000000) / divisor)
            self.assertEqual(Decimal(data['total_salary']), Decimal(470000000) / divisor)
            review = data['settled_commission_review']
            self.assertEqual(Decimal(review['policy_amount']), Decimal(270000000) / divisor)
            self.assertEqual(Decimal(review['issued_minus_policy']), Decimal(50000000) / divisor)
        pay.refresh_from_db()
        self.assertEqual(pay.snapshot['commission'], '320000000.00')
        pay.snapshot['commission'] = '270000000.00'
        pay.save(update_fields=['snapshot'])
        self.assertNotIn('settled_commission_review', self.client.get(self.url).data)

    def test_insurance_and_salary_boundaries(self):
        row = PayrollMonth.objects.create(user=self.user, month=self.month, working_days_override=15)
        for sales, base, commission, employee, employer in [
            (0, 109127750, 0, 8000000, 0), (500000000, 109127750, 20000000, 8000000, 0),
            (1499000000, 109127750, 59960000, 8000000, 0),
            (1500000000, 109127750, 90000000, 0, 8000000),
            (2300000000, 109127750, 138000000, 0, 8000000),
            (2300000010, 75000000, 190000001, 0, 0),
            (2500000000, 75000000, 210000000, 0, 0),
        ]:
            with self.subTest(sales=sales):
                PayrollMonth.objects.filter(pk=row.pk).update(ai_sales=sales//10)
                data = self.client.get(self.url).data
                self.assertEqual(Decimal(data['effective_base_salary']), base)
                self.assertEqual(Decimal(data['commission']), commission)
                self.assertEqual(Decimal(data['insurance_deduction']), employee)
                self.assertEqual(Decimal(data['employer_insurance']), employer)
                self.assertEqual(Decimal(data['total_salary']), base+commission+6887500-employee)

    def test_first_month_boundaries_and_overrides(self):
        self.user.date_joined = self.end-timedelta(days=15)
        self.user.save(update_fields=['date_joined'])
        row = PayrollMonth.objects.create(user=self.user, month=self.month, ai_sales=325000000)
        first = self.client.get(self.url).data
        self.assertTrue(first['first_month'])
        self.assertEqual(first['paid_days'], 15)
        self.assertEqual(Decimal(first['effective_base_salary']), 109127750)
        self.assertEqual(Decimal(first['commission']), 325000000)
        self.assertEqual(Decimal(first['insurance_deduction']), 0)
        self.assertEqual(Decimal(first['employer_insurance']), 0)
        row.working_days_override = 10
        row.save()
        self.assertEqual(Decimal(self.client.get(self.url).data['effective_base_salary']), 72751833)
        self.user.date_joined = self.start
        self.user.save(update_fields=['date_joined'])
        self.assertTrue(self.client.get(self.url).data['first_month'])
        self.assertFalse(self.client.get(self.url.replace(self.month, '1405/10')).data['first_month'])

    def test_rial_calculation_and_api_roundtrip(self):
        response = self.client.patch(self.url, {
            'revision': 0, 'base_salary': 218255500, 'ai_sales': 2000000000, 'trading_sales': 500000000,
            'extra_bonus': 70000000, 'leave_day_bonus': 5510000, 'additional_penalty': 2500000,
            'penalty_reason': 'Rial fine',
        }, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        data = response.data
        self.assertEqual(Decimal(data['total_salary']), 441275000)
        self.assertEqual(Decimal(data['penalty_records'][0]['amount']), 2500000)
        row = PayrollMonth.objects.get(user=self.user)
        self.assertEqual(row.base_salary, 21825550)
        self.assertEqual(row.ai_sales, 200000000)
        repeat = self.client.patch(self.url, {'revision': 1, 'base_salary': data['base_salary']}, format='json')
        self.assertEqual(repeat.data['total_salary'], data['total_salary'])

    def test_legacy_base_and_academy_insurance_are_reconciled(self):
        from .payroll_legacy_rates import reconcile_legacy_rates
        from .payroll_payslips import build_payslip

        row = PayrollMonth.objects.create(user=self.user, month=self.month, base_salary=22322550, ai_sales=194800000)
        self.client.patch(self.url, {'revision':0}, format='json')
        pay = PayrollPayment.objects.get(worksheet=row)
        s = pay.snapshot
        s.pop('first_month')
        s.update(employer_insurance=0, marital_status='single', marital_allowance_adjustment='5000000')
        s['total_salary'] = str(Decimal(s['total_salary'])-5000000)
        s['generated_payslip'] = build_payslip(self.user,s)
        pay.snapshot = s
        pay.completed_at = timezone.now()
        pay.receipt = {'key':'kept','name':'receipt.pdf'}
        pay.save()
        original = Decimal(s['total_salary'])
        self.assertEqual(reconcile_legacy_rates(), 1)
        self.assertEqual(reconcile_legacy_rates(expected_count=1, apply=True), 1)
        self.assertEqual(reconcile_legacy_rates(), 0)
        pay.refresh_from_db()
        row.refresh_from_db()
        self.assertEqual(row.base_salary, 21825550)
        self.assertEqual(pay.receipt['name'], 'receipt.pdf')
        data = self.client.get(self.url).data
        self.assertEqual(Decimal(data['total_salary']), original + 30000)
        self.assertEqual(Decimal(data['employer_insurance']), 16000000)
        self.assertEqual(Decimal(data['insurance_deduction']), 0)
        self.assertEqual(Decimal(data['marital_allowance_adjustment']), 0)
        self.assertEqual(Decimal(pay.snapshot['generated_payslip']['net']), Decimal(data['total_salary']))

    def test_family_allowances_follow_worked_days_and_both_payslips(self):
        from .payroll_legacy_rates import reconcile_legacy_rates
        from .payroll_payslips import employee_payslip, simple_payslip

        UserProfile.objects.update_or_create(user=self.user, defaults={'marital_status':'married','children_count':3})
        row = PayrollMonth.objects.create(user=self.user, month=self.month, working_days_override=19)
        data = self.client.patch(self.url, {'revision':0}, format='json').data
        self.assertEqual(Decimal(data['marital_allowance']), 3166667)
        self.assertEqual(Decimal(data['child_allowance']), 21059030)
        pay = PayrollPayment.objects.get(worksheet=row)
        current = pay.snapshot
        old = dict(current, marital_allowance='5000000', child_allowance='33251100')
        delta = Decimal(5000000+33251100-3166667-21059030)
        old['total_salary'] = str(Decimal(current['total_salary'])+delta)
        pay.snapshot = old
        pay.completed_at = timezone.now()
        pay.save()
        self.assertEqual(reconcile_legacy_rates(expected_count=1, apply=True),1)
        self.assertEqual(reconcile_legacy_rates(),0)
        pay.refresh_from_db()
        corrected = pay.snapshot
        self.assertEqual(Decimal(corrected['total_salary']),Decimal(current['total_salary']))
        for render in (simple_payslip,employee_payslip):
            lines = {line['key']:Decimal(line['amount']) for line in render(corrected['generated_payslip'],corrected)['simple_rows']}
            self.assertEqual(lines['marriage'],3166667)
            self.assertEqual(lines['children'],21059030)
