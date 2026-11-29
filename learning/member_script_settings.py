"""Explicit assignment overrides; no changes to attempts or recorded progress."""
from django.db import transaction
from django.utils import timezone
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from .access import ScopedAdmin, allowed
from .models import ScriptAssignment, ScriptResource, AuditLog
from .script_policy import ScriptPolicyInput, policy_for, exam_seconds


class MemberPolicyInput(ScriptPolicyInput):
    exam_time_percent = None
    exam_fixed_minutes = None
    exam_minutes = None
    include_new_stages = None  # Curriculum propagation remains a script-wide operation.


class SettingsInput(serializers.Serializer):
    reset_break_usage = serializers.BooleanField(default=False)
    revision = serializers.IntegerField(min_value=0)
    policy = MemberPolicyInput(default=dict)
    extra_time_percent = serializers.IntegerField(min_value=0, max_value=300, default=0)
    exam_minutes = serializers.DictField(child=serializers.IntegerField(min_value=1, max_value=720), default=dict)

    def validate(self, data):
        unknown = set(self.initial_data) - set(self.fields)
        unknown_policy = set(self.initial_data.get('policy', {})) - set(self.fields['policy'].fields)
        if unknown or unknown_policy:
            raise serializers.ValidationError('تنظیم ناشناخته یا غیرمجاز است.')
        return data


@api_view(['GET', 'PATCH'])
@permission_classes([ScopedAdmin])
@transaction.atomic
def member_settings(request, script_id, user_id):
    assignment = get_object_or_404(ScriptAssignment.objects.select_for_update().select_related('script', 'user'), script_id=script_id, user_id=user_id)
    exams = list(assignment.script.resources.filter(kind='test').order_by('ordering', 'id'))
    if request.method == 'PATCH':
        data = SettingsInput(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        if values.pop('revision') != assignment.settings_revision:
            return Response({'detail':'تنظیمات توسط مدیر دیگری تغییر کرده است. بازخوانی کنید و دوباره تلاش کنید.'}, status=409)
        reset_break_usage = values.pop('reset_break_usage')
        valid_exam_ids = {str(pk) for pk in ScriptResource.all_objects.filter(script=assignment.script, kind='test').values_list('pk', flat=True)}
        if set(values['exam_minutes']) - valid_exam_ids:
            return Response({'detail':'آزمون انتخاب‌شده متعلق به مراحل فعال این اسکریپت نیست.'}, status=400)
        if reset_break_usage:
            from .training_time import totals
            recorded = totals(assignment, timezone.now())['recorded_break_seconds']
            AuditLog.objects.create(actor=request.user, action='member_break_usage_reset',
                object_type='script_assignment', object_id=str(assignment.pk),
                metadata={'recorded_break_seconds':recorded, 'user_id':user_id, 'script_id':str(script_id)})
        before = assignment.learning_overrides
        assignment.learning_overrides = values
        assignment.settings_revision += 1
        assignment.save(update_fields=['learning_overrides', 'settings_revision'])
        from .daily_stage_targets import synchronize
        synchronize(assignment)
        AuditLog.objects.create(actor=request.user, action='member_script_settings_updated', object_type='script_assignment', object_id=str(assignment.pk), metadata={'before':before, 'after':values, 'user_id':user_id, 'script_id':str(script_id)})
    from .training_time import totals
    return Response({
        'rest_today':totals(assignment, timezone.now()),
        'assignment_id':str(assignment.pk), 'revision':assignment.settings_revision,
        'name':assignment.user.get_full_name() or assignment.user.username,
        'script':assignment.script.title, 'overrides':assignment.learning_overrides,
        'defaults':policy_for(assignment.script), 'effective':policy_for(assignment.script, assignment),
        'can_edit':allowed(request.user, 'training', write=True),
        'active_exam':assignment.quiz_attempts.filter(finished_at__isnull=True).exists(),
        'exams':[{'id':str(exam.pk), 'title':exam.title, 'base_seconds':exam_seconds(None, exam), 'effective_seconds':exam_seconds(assignment, exam)} for exam in exams],
    })
