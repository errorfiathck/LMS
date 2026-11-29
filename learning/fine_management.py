from decimal import Decimal, InvalidOperation
from django.db import transaction
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError
from .personnel import require
from .personnel_models import PersonnelRecord
from .models import PayrollPayment,AuditLog
from .payroll import bounds

@api_view(['POST'])
@permission_classes([IsAdminUser])
@transaction.atomic
def manage(request,user_id):
 require(request,'payroll',True)
 user=get_object_or_404(get_user_model().objects.select_for_update(),pk=user_id)
 month,start,end=bounds(request.data.get('month',''))
 if PayrollPayment.objects.filter(worksheet__user=user,worksheet__month=month,completed_at__isnull=False).exists():return Response({'detail':'ابتدا پرداخت تکمیل‌شده را بازگشایی کنید.'},status=409)
 reason=str(request.data.get('reason','')).strip()
 if not reason:raise ValidationError('علت تغییر را وارد کنید.')
 rows=PersonnelRecord.objects.select_for_update().filter(user=user,kind='penalty',archived_at__isnull=True,occurred_at__gte=start,occurred_at__lt=end).exclude(status__in=['pending','rejected'])
 if request.data.get('record_id'):rows=rows.filter(pk=request.data['record_id'])
 rows=list(rows.order_by('occurred_at','pk'))
 total=sum(r.amount_minor or 0 for r in rows)
 if str(total)!=str(request.data.get('expected_total_minor')):return Response({'detail':'فهرست تغییر کرده است؛ بازخوانی کنید.'},status=409)
 action=request.data.get('action')
 if action not in ['waive','edit','delete']:raise ValidationError('عملیات معتبر نیست.')
 try:
  amount=Decimal(str(request.data.get('amount',0)))
  if not amount.is_finite() or amount<0 or amount*10%1:raise ValueError()
  minor=int(amount*10)
 except (InvalidOperation,ValueError):raise ValidationError('مبلغ ریالی معتبر وارد کنید.')
 if action!='waive' and len(rows)!=1:raise ValidationError('یک جریمه انتخاب کنید.')
 if action=='waive' and (minor<=0 or minor>total):raise ValidationError('مبلغ بخشودگی باید بیشتر از صفر و حداکثر مانده باشد.')
 remaining=minor
 for row in rows:
  before=row.amount_minor or 0
  if action=='delete':row.archived_at=timezone.now()
  elif action=='edit':row.amount_minor=minor
  else:
   cut=min(before,remaining);row.amount_minor=before-cut;remaining-=cut
  row.save()
  AuditLog.objects.create(actor=request.user,action='fine_'+action,object_type='personnel_record',object_id=str(row.pk),metadata={'before_minor':before,'after_minor':row.amount_minor,'reason':reason,'month':month})
 return Response({'detail':'تغییرات ثبت شد. فیش صادرشده را پس از بررسی بازتولید کنید.'})
