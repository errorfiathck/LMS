from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response

from .access import allowed
from .models import QuizAttempt, QuizQuestionReport


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def submit(request, attempt_id):
    attempt = get_object_or_404(
        QuizAttempt.objects.select_related('assignment__script', 'resource'),
        pk=attempt_id, assignment__user=request.user,
    )
    index = request.data.get('question_index')
    description = request.data.get('description')
    if type(index) is not int or not 0 <= index < len(attempt.questions):
        raise ValidationError('شماره پرسش معتبر نیست.')
    if not isinstance(description, str) or not 1 <= len(description.strip()) <= 2000 or '\x00' in description:
        raise ValidationError('توضیح گزارش باید بین ۱ تا ۲۰۰۰ نویسه باشد.')
    question = attempt.questions[index]
    report, created = QuizQuestionReport.objects.get_or_create(
        attempt_id=attempt.pk, question_index=index,
        defaults={
            'user': request.user,
            'script_title': attempt.assignment.script.title,
            'quiz_title': attempt.resource.title,
            'question': {'text': question['question'], 'options': question['options']},
            'description': description.strip(),
        },
    )
    return Response({'id': str(report.pk), 'created': created}, status=201 if created else 200)


def can_view(user):
    return allowed(user, 'training') or allowed(user, 'reports')


def can_review(user):
    return allowed(user, 'training', True) or allowed(user, 'reports', True)


@api_view(['POST'])
@permission_classes([IsAdminUser])
def review(request, pk):
    if not can_review(request.user):
        raise PermissionDenied('مجوز بررسی گزارش پرسش را ندارید.')
    report = get_object_or_404(QuizQuestionReport, pk=pk)
    QuizQuestionReport.objects.filter(pk=report.pk, reviewed_at__isnull=True).update(
        reviewed_at=timezone.now(), reviewed_by=request.user,
    )
    return Response({'status': 'reviewed'})
