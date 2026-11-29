from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import AuditLog, PayrollMonth, PayrollPayment
from .payroll import bounds
from .payroll_tardiness_updates import correct_unpaid_tardiness
from .personnel_models import PersonnelRecord, SMSOutbox


class TardinessCorrectionTests(TestCase):
    def test_repairs_only_matching_unpaid_automatic_fines_and_is_idempotent(self):
        month, start, _ = bounds('1405/08')
        user = get_user_model().objects.create_user(username='late-pay-member')
        completed_user = get_user_model().objects.create_user(username='late-paid-member')
        admin = get_user_model().objects.create_superuser(username='late-pay-admin')
        completed_sheet = PayrollMonth.objects.create(user=completed_user, month=month)
        PayrollPayment.objects.create(worksheet=completed_sheet, completed_at=timezone.now())
        fines = [PersonnelRecord.objects.create(
            user=owner, kind='penalty', title='Late entry', source='attendance_tardiness',
            occurred_at=start+timedelta(days=index), minutes=10, reference='delay_seconds:640',
            amount_minor=4120000 if index==4 else 4580000,
        ) for index, owner in enumerate((user, user, completed_user, user), 1)]
        AuditLog.objects.create(action='fine_edit', object_type='personnel_record', object_id=str(fines[1].pk))
        # A record with a different historical amount stays untouched.
        custom = PersonnelRecord.objects.create(
            user=user, kind='penalty', title='Custom historical amount', source='attendance_tardiness',
            occurred_at=start+timedelta(days=5), minutes=10, reference='delay_seconds:640', amount_minor=4200000,
        )
        notifications = SMSOutbox.objects.count()

        self.assertEqual(correct_unpaid_tardiness(), 2)
        self.assertEqual(correct_unpaid_tardiness(apply=True), 2)
        self.assertEqual(correct_unpaid_tardiness(apply=True), 0)
        for fine in fines:
            fine.refresh_from_db()
        self.assertEqual([fine.amount_minor for fine in fines], [4600000, 4580000, 4580000, 4600000])
        custom.refresh_from_db()
        self.assertEqual(custom.amount_minor, 4200000)
        self.assertEqual(SMSOutbox.objects.count(), notifications)
        self.assertEqual(AuditLog.objects.filter(action='payroll_tardiness_rate_corrected').count(), 2)

        client = APIClient()
        client.force_authenticate(admin)
        result = client.get(f'/api/admin/personnel/payroll/{user.pk}/?month={month}&currency=rial').data
        self.assertEqual(Decimal(result['penalties']), 1798000)
        self.assertEqual([Decimal(record['amount']) for record in result['penalty_records']], [460000, 458000, 460000, 420000])
