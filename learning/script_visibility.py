"""Assignment-specific stage visibility, independent of learning progress."""
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from .access import ScopedAdmin
from .models import Script, ScriptAssignment, AuditLog


def visible_resource_ids(assignment, resources=None):
    pinned=assignment.result_snapshot.get('curriculum_ids')
    if assignment.visible_through is None:
        return {r.pk for r in (resources if resources is not None else assignment.script.resources.all()) if str(r.pk) in set(pinned)} if pinned is not None else None
    resources = list(resources if resources is not None else assignment.script.resources.all())
    roots = sorted((r for r in resources if r.parent_id is None), key=lambda r: (r.ordering, str(r.pk)))
    ids = set()
    found = False
    for resource in roots:
        ids.add(resource.pk)
        if resource.pk == assignment.visible_through:
            found = True
            break
    # A removed boundary must never silently expose the remainder of a script.
    if not found:
        return set()
    ids.update(r.pk for r in resources if r.parent_id in ids)
    if pinned is not None:
        ids={pk for pk in ids if str(pk) in set(pinned)}
    return ids


def can_view(assignment, resource):
    ids = visible_resource_ids(assignment)
    return ids is None or resource.pk in ids


class VisibilityInput(serializers.Serializer):
    assignment_ids = serializers.ListField(child=serializers.UUIDField(), min_length=1, max_length=500)
    visible_through = serializers.UUIDField(allow_null=True)


@api_view(['GET', 'PATCH'])
@permission_classes([ScopedAdmin])
@transaction.atomic
def settings(request, script_id):
    script = get_object_or_404(Script.objects.select_for_update(), pk=script_id)
    roots = list(script.resources.filter(parent__isnull=True).order_by('ordering', 'id'))
    if request.method == 'PATCH':
        data = VisibilityInput(data=request.data)
        data.is_valid(raise_exception=True)
        boundary = data.validated_data['visible_through']
        if boundary is not None and boundary not in {r.pk for r in roots}:
            raise serializers.ValidationError({'visible_through': 'مرحله پایانی باید از همین اسکریپت انتخاب شود.'})
        ids = set(data.validated_data['assignment_ids'])
        assignments = list(script.assignments.select_for_update().filter(pk__in=ids))
        if len(assignments) != len(ids):
            raise serializers.ValidationError({'assignment_ids': 'فهرست اعضا تغییر کرده است. صفحه را به‌روزرسانی کنید.'})
        for assignment in assignments:
            assignment.visible_through = boundary
            allowed = visible_resource_ids(assignment)
            if allowed is not None and assignment.quiz_attempts.filter(finished_at__isnull=True).exclude(resource_id__in=allowed).exists():
                return Response({'detail': 'یکی از اعضا در حال آزمون در بخش محدودشده است. پس از پایان آزمون دوباره تلاش کنید.'}, status=409)
        # Validation above completes before any row is updated.
        ScriptAssignment.objects.filter(pk__in=ids).update(visible_through=boundary)
        from .script_policy import policy_for
        if policy_for(script)['include_new_stages']:
            from .script_curriculum import sync_assignments
            sync_assignments(script)
        AuditLog.objects.create(actor=request.user, action='script_visibility_changed', object_type='script', object_id=str(script.pk), metadata={'assignment_ids': sorted(str(i) for i in ids), 'visible_through': str(boundary) if boundary else None})
    return Response({'members': [
        {'assignment_id': str(a.pk), 'name': a.user.get_full_name() or a.user.username,
         'phone': a.user.username, 'active': a.user.is_active,
         'visible_through': str(a.visible_through) if a.visible_through else None}
        for a in script.assignments.select_related('user').order_by('user__first_name', 'user__last_name', 'id')
    ]})
