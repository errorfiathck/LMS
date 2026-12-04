"""Dated unpaid suspensions, separate from account and employment activation."""
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response

from .attendance_penalties import TZ
from .models import AttendanceSuspension
from .personnel import audit, require


def suspended_user_ids(day):
    return AttendanceSuspension.objects.filter(start_date__lte=day).filter(
        Q(end_date__isnull=True) | Q(end_date__gte=day)
    ).values_list('user_id', flat=True)


def serialize(row):
    return {
        'id': row.pk, 'user_id': row.user_id,
        'name': row.user.get_full_name() or row.user.username,
        'phone': row.user.username, 'start_date': row.start_date, 'end_date':row.end_date,'days':max(0,((row.end_date or timezone.now().astimezone(TZ).date())-row.start_date).days+1), 'note': row.note,
    }


@api_view(['GET', 'POST', 'DELETE'])
@permission_classes([IsAdminUser])
def suspensions(request):
    require(request, 'attendance', request.method != 'GET')
    if request.method == 'GET':
        rows = AttendanceSuspension.objects.all() if request.query_params.get('history')=='1' else AttendanceSuspension.objects.filter(end_date__isnull=True)
        if request.query_params.get('user_id'):rows=rows.filter(user_id=request.query_params['user_id'])
        rows=rows.select_related('user').order_by('-start_date','-pk')
        return Response({'results': [serialize(row) for row in rows]}, headers={'Cache-Control':'private, no-store'})

    class Input(serializers.Serializer):
        user_id = serializers.IntegerField(min_value=1)
        note = serializers.CharField(max_length=500, allow_blank=True, default='')

    form = Input(data=request.data)
    form.is_valid(raise_exception=True)
    values = form.validated_data
    today = timezone.now().astimezone(TZ).date()
    with transaction.atomic():
        from .leave_requests import locked_policy
        locked_policy()
        user = get_object_or_404(get_user_model().objects.select_for_update(), pk=values['user_id'])
        if request.method == 'POST':
            if not user.is_active:
                raise serializers.ValidationError('برای فرد پایان همکاری‌یافته امکان ثبت تعلیق وجود ندارد.')
            row, created = AttendanceSuspension.objects.get_or_create(
                user=user, end_date__isnull=True,
                defaults={'start_date':today, 'note':values['note']},
            )
            if created:
                audit(request, 'attendance_suspended', row, {'user':user.pk, 'start_date':str(today), 'note':row.note})
            return Response(serialize(row), status=201 if created else 200)
        row = AttendanceSuspension.objects.filter(user=user, end_date__isnull=True).first()
        if row:
            row.end_date = today
            row.save(update_fields=['end_date'])
            audit(request, 'attendance_resumed', row, {'user':user.pk, 'end_date':str(today)})
    return Response(status=204)


def suspension_days(user,start,end):
    """Union of inclusive suspension dates, clipped to employment and month."""
    from datetime import timedelta
    days=set()
    rows=AttendanceSuspension.objects.filter(user=user,start_date__lt=end).filter(Q(end_date__isnull=True)|Q(end_date__gte=start))
    for row in rows:
        day=max(start,row.start_date)
        last=min(end-timedelta(days=1),row.end_date or end-timedelta(days=1))
        while day<=last:
            days.add(day);day+=timedelta(days=1)
    return len(days)
