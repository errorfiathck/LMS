from decimal import Decimal, InvalidOperation
import json

from django.contrib.auth import get_user_model
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response

from .models import AuditLog, PayrollMonth, PayrollPayment
from .payroll import bounds, details, rial_response, settled_display
from .payroll_payslips import build_payslip, formatted
from .personnel import require
from .personnel_models import PersonnelRecord


def reissue(payment, current, changes, actor):
    before = payment.snapshot
    if payment.completed_at:
        if 'generated_payslip' not in before:
            raise ValidationError('فیش صادرشده برای اصلاح در دسترس نیست.')
        shown = settled_display(current, payment, 'rial')
        lines = []
        delta = Decimal(0)
        for record in shown['penalty_records']:
            row = changes.get(record['id'])
            if row is None:
                lines.append(record)
                continue
            old_amount = Decimal(str(record['amount']))
            amount = Decimal(0) if row.archived_at else Decimal(row.amount_minor or 0) / 10
            delta += amount - old_amount
            if not row.archived_at:
                lines.append(dict(record, amount=str(amount), title=row.title, reason=row.details))
        net = Decimal(str(before['total_salary'])) - delta
        after = dict(before, penalty_records=lines, penalties=str(Decimal(str(before['penalties'])) + delta),
                     total_salary=str(net), preliminary_balance=str(net))
        adjustment = before.get('post_payment_adjustment', {})
        original = adjustment.get('recorded_net')
        if original is None:
            original = str(before.get('commission_correction', {}).get('previous_net', before['total_salary'])).replace(',', '')
        after['post_payment_adjustment'] = {**adjustment, 'recorded_net':original, 'difference':str(net-Decimal(original))}
    else:
        after = current
    after = json.loads(json.dumps(after, cls=DjangoJSONEncoder))
    slip = build_payslip(payment.worksheet.user, after)
    if payment.completed_at:
        slip['post_payment_adjustment'] = {key:formatted(value) for key,value in after['post_payment_adjustment'].items()
                                           if key in ('recorded_net','difference')}
        if 'commission_correction' in before['generated_payslip']:
            slip['commission_correction'] = before['generated_payslip']['commission_correction']
    after['generated_payslip'] = slip
    AuditLog.objects.create(actor=actor, action='payroll_fines_reissued', object_type='payroll',
                            object_id=str(payment.worksheet_id), metadata={'month':payment.worksheet.month,
                            'previous_snapshot':before,'payment_revision':payment.revision})
    payment.snapshot = after
    payment.revision += 1
    payment.save(update_fields=['snapshot','revision','updated_at'])


@api_view(['POST'])
@permission_classes([IsAdminUser])
@transaction.atomic
def manage(request, user_id):
    require(request,'payroll',True)
    user = get_object_or_404(get_user_model().objects.select_for_update(),pk=user_id)
    month,start,end = bounds(request.data.get('month',''))
    worksheet = PayrollMonth.objects.select_for_update().filter(user=user,month=month).first()
    payment = PayrollPayment.objects.select_for_update().filter(worksheet=worksheet).first() if worksheet else None
    action = request.data.get('action')
    if action not in ('waive','edit','delete'):
        raise ValidationError('عملیات معتبر نیست.')
    record_id = request.data.get('record_id')
    reason = str(request.data.get('reason') or '').strip()
    if not reason and record_id and action in ('delete','waive'):
        reason = 'حذف جریمه توسط مدیر' if action=='delete' else 'بخشودگی کامل توسط مدیر'
    if not reason or len(reason)>2000:
        raise ValidationError('علت تغییر را وارد کنید (حداکثر ۲۰۰۰ نویسه).')
    query = PersonnelRecord.objects.select_for_update().filter(
        user=user,kind='penalty',archived_at__isnull=True,occurred_at__gte=start,occurred_at__lt=end,
    ).exclude(status__in=['pending','rejected'])
    if record_id:
        try:
            query = query.filter(pk=record_id)
        except (ValueError, TypeError):
            raise ValidationError('شناسه جریمه معتبر نیست.')
    rows = list(query.order_by('occurred_at','pk'))
    total = sum(row.amount_minor or 0 for row in rows)
    previous = rial_response(details(user,month,start,end)) if payment and payment.completed_at else None
    if not rows:
        return Response({'detail':'جریمه تغییر کرده است؛ کاربرگ را بازخوانی کنید.'},status=409)
    # Completed rows display the issued amount, which can differ from the live offense.
    expected = str(request.data.get('expected_total_minor'))
    acceptable = {str(total)}
    if previous is not None and record_id:
        issued = settled_display(previous,payment,'rial')['penalty_records']
        acceptable.update(str(int(Decimal(str(item['amount']))*10)) for item in issued if item['id']==str(record_id))
    if expected not in acceptable:
        return Response({'detail':'فهرست تغییر کرده است؛ بازخوانی کنید.'},status=409)
    if action!='waive' and len(rows)!=1:
        raise ValidationError('یک جریمه انتخاب کنید.')
    full = action=='waive' and bool(record_id) and 'amount' not in request.data
    try:
        amount = Decimal(str(request.data.get('amount',0)))
        if not amount.is_finite() or not 0<=amount<=10**13 or amount*10%1:
            raise ValueError()
        minor = total if full else int(amount*10)
    except (InvalidOperation,ValueError):
        raise ValidationError('مبلغ ریالی معتبر وارد کنید.')
    if action=='waive' and not full and not 0<minor<=total:
        raise ValidationError('مبلغ بخشودگی باید بیشتر از صفر و حداکثر مانده باشد.')
    remaining = minor
    for row in rows:
        before = row.amount_minor or 0
        if action=='delete':
            row.archived_at=timezone.now()
        elif action=='edit':
            row.amount_minor=minor
        else:
            cut=min(before,remaining)
            row.amount_minor=before-cut
            remaining-=cut
            if full:
                row.archived_at=timezone.now()
        row.save(update_fields=['amount_minor','archived_at','updated_at'])
        AuditLog.objects.create(actor=request.user,action='fine_'+action,object_type='personnel_record',
                                object_id=str(row.pk),metadata={'before_minor':before,'after_minor':row.amount_minor,
                                                              'reason':reason,'month':month})
    if payment and payment.snapshot:
        # Use pre-edit records for historical snapshots which did not store itemized offenses.
        current = previous if previous is not None else rial_response(details(user,month,start,end))
        reissue(payment,current,{str(row.pk):row for row in rows},request.user)
    return Response({'detail':'تغییرات ثبت شد.'})
