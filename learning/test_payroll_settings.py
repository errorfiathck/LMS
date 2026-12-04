from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import AuditLog, PayrollPayment
from .payroll import bounds
from .payroll_settings import DEFAULTS
from .personnel_models import AdminAccess
from .profile_models import UserProfile


class PayrollSettingsTests(TestCase):
    def test_settings_are_month_scoped_and_completed_pay_remains_issued(self):
        users = get_user_model()
        admin = users.objects.create_superuser(username='policy-admin')
        _, start, _ = bounds('1405/09')
        employee = users.objects.create_user(username='policy-employee', date_joined=start - timedelta(days=1))
        UserProfile.objects.update_or_create(user=employee, defaults={'marital_status':'married','children_count':3})
        client = APIClient()
        client.force_authenticate(admin)
        settings = '/api/admin/personnel/payroll/settings/?month=1405/09'
        sheet = f'/api/admin/personnel/payroll/{employee.pk}/?month=1405/09&currency=rial'
        payload = {**DEFAULTS, 'revision':0, 'base':200000000, 'labor_base':190000000,
                   'month_days':28,'marriage':4200000,'child':14000000,'child_cap':1,
                   'lower_percent':5,'insurance':14000000,'leave_minutes':840,'shortfall_hourly':600000}
        self.assertEqual(client.patch(settings,payload,format='json').status_code,200)
        self.assertEqual(client.patch(settings,payload,format='json').status_code,409)
        self.assertEqual(client.get(settings.replace('1405/09','1405/10')).data['values'], DEFAULTS)
        self.assertEqual(AuditLog.objects.filter(action='payroll_policy_updated').count(), 1)
        result = client.patch(sheet, {'revision':0,'ai_sales':600000000,'working_days_override':14,
                                     'work_shortfall_minutes':60}, format='json')
        self.assertEqual(result.status_code,200,result.data)
        for key, value in {'base_salary':200000000,'effective_base_salary':95000000,
                           'marital_allowance':2100000,'child_allowance':7000000,'commission':30000000,
                           'insurance_deduction':7000000,'work_shortfall_deduction':600000,
                           'effective_leave_allowance_minutes':420}.items():
            self.assertEqual(Decimal(result.data[key]),value,key)
        pay = PayrollPayment.objects.get()
        pay.completed_at = timezone.now()
        pay.save(update_fields=['completed_at'])
        payload.update(revision=1, lower_percent=9)
        self.assertEqual(client.patch(settings,payload,format='json').status_code,200)
        self.assertEqual(Decimal(client.get(sheet).data['commission']),30000000)
        reader = users.objects.create_user(username='policy-reader',is_staff=True)
        AdminAccess.objects.create(user=reader,grants={'payroll':'read'})
        client.force_authenticate(reader)
        self.assertEqual(client.patch(settings,payload,format='json').status_code,403)

    def test_explicit_completed_refresh_is_month_scoped_and_preserves_receipts(self):
        from .models import PayrollMonth
        from .payroll import details,rial_response
        from .payroll_payslips import build_payslip
        import json
        from django.core.serializers.json import DjangoJSONEncoder
        admin=get_user_model().objects.create_superuser(username='policy-reissuer')
        month,start,end=bounds('1405/09')
        employee=get_user_model().objects.create_user(username='policy-paid',date_joined=start-timedelta(days=2))
        row=PayrollMonth.objects.create(user=employee,month=month,base_salary=DEFAULTS['base']//10,ai_sales=60000000,work_shortfall_minutes=60)
        snapshot=json.loads(json.dumps(rial_response(details(employee,month,start,end)),cls=DjangoJSONEncoder));snapshot['generated_payslip']=build_payslip(employee,snapshot)
        pay=PayrollPayment.objects.create(worksheet=row,snapshot=snapshot,completed_at=timezone.now(),receipt={'key':'old','name':'receipt.pdf','mime':'application/pdf'})
        stamp=pay.completed_at;receipt=pay.receipt
        client=APIClient();client.force_authenticate(admin)
        url='/api/admin/personnel/payroll/settings/?month='+month
        data={**DEFAULTS,'revision':0,'lower_percent':5,'shortfall_hourly':600000,'base':200000000,'apply_completed':True}
        response=client.patch(url,data,format='json');self.assertEqual(response.status_code,200,response.data)
        pay.refresh_from_db();row.refresh_from_db()
        self.assertEqual(pay.receipt,receipt);self.assertEqual(pay.completed_at,stamp)
        self.assertEqual(Decimal(pay.snapshot['commission']),30000000)
        self.assertEqual(Decimal(pay.snapshot['work_shortfall_deduction']),600000)
        self.assertEqual(pay.snapshot['post_payment_adjustment']['recorded_net'],snapshot['total_salary'])
        self.assertEqual(row.base_salary,20000000)
        self.assertTrue(AuditLog.objects.filter(action='payroll_policy_reissued').exists())
        before=pay.snapshot
        self.assertEqual(client.patch(url,data,format='json').status_code,409)
        pay.refresh_from_db();self.assertEqual(pay.snapshot,before)
