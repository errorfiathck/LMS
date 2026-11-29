"""Per-script learning rules. Existing scripts inherit the previous defaults."""
from rest_framework import serializers

DEFAULT_POLICY = {
    'daily_target_enabled': False,
    'daily_target_incremental': False,
    'daily_target_stage': 1,
    'daily_target_fine': 250,
    'daily_target_skip_holidays': False,
    'daily_target_skip_leave': True,
    'negative_marking': True,
    'negative_errors': 3,
    'negative_deduction': 1,
    'exam_time_percent': 0,
    'exam_fixed_minutes': None,
    'exam_minutes': {},
    'break_minutes': 120,
    'include_new_stages': False,
    'allow_skip': True,
    'allow_defer': True,
    'allow_exam_resume': False,
    'failure_threshold': 2,
    'failure_fine': 500000,
    'absence_fine': 500000,
}


class ScriptPolicyInput(serializers.Serializer):
    daily_target_enabled = serializers.BooleanField(required=False)
    daily_target_incremental = serializers.BooleanField(required=False)
    daily_target_stage = serializers.IntegerField(min_value=1, max_value=10000, required=False)
    daily_target_fine = serializers.IntegerField(min_value=0, max_value=1000000000, required=False)
    daily_target_skip_holidays = serializers.BooleanField(required=False)
    daily_target_skip_leave = serializers.BooleanField(required=False)
    negative_marking = serializers.BooleanField(required=False)
    negative_errors = serializers.IntegerField(min_value=1,max_value=100,required=False)
    negative_deduction = serializers.IntegerField(min_value=1,max_value=100,required=False)
    exam_time_percent = serializers.IntegerField(min_value=-90, max_value=300, required=False)
    exam_fixed_minutes = serializers.IntegerField(min_value=1, max_value=720, allow_null=True, required=False)
    exam_minutes = serializers.DictField(child=serializers.IntegerField(min_value=1, max_value=720), required=False)

    def validate_exam_minutes(self, value):
        import uuid
        try:
            return {str(uuid.UUID(key)): minutes for key, minutes in value.items()}
        except (ValueError, TypeError, AttributeError):
            raise serializers.ValidationError('شناسه آزمون معتبر نیست.')

    break_minutes = serializers.IntegerField(min_value=0, max_value=480, required=False)
    include_new_stages = serializers.BooleanField(required=False)
    allow_skip = serializers.BooleanField(required=False)
    allow_defer = serializers.BooleanField(required=False)
    allow_exam_resume = serializers.BooleanField(required=False)
    failure_threshold = serializers.IntegerField(min_value=1, max_value=100, required=False)
    failure_fine = serializers.IntegerField(min_value=0, max_value=1000000000, required=False)
    absence_fine = serializers.IntegerField(min_value=0, max_value=1000000000, required=False)


def policy_for(script, assignment=None):
    overrides = assignment.learning_overrides.get('policy', {}) if assignment else {}
    return {**DEFAULT_POLICY, **script.learning_policy, **overrides}


def exam_seconds(assignment, resource):
    import math
    base = resource.quiz_time_limit_seconds or max(60, len(resource.quiz) * 60)
    policy=policy_for(resource.script)
    specific=policy['exam_minutes'].get(str(resource.pk))
    base=specific*60 if specific is not None else policy['exam_fixed_minutes']*60 if policy['exam_fixed_minutes'] is not None else max(60,math.ceil(base*(100+policy['exam_time_percent'])/100))
    if not assignment:
        return base
    settings = assignment.learning_overrides
    specific = settings.get('exam_minutes', {}).get(str(resource.pk))
    return specific * 60 if specific is not None else math.ceil(base * (100 + settings.get('extra_time_percent', 0)) / 100)
