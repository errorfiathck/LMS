from datetime import timedelta

from django.db.models import Avg, Count, F, Max, Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from .access import ScopedAdmin
from .iranian_dates import parse_jalali
from .models import Script


def attempt_date_bounds(params):
    start = parse_jalali(params['date_from']).replace(hour=0) if params.get('date_from') else None
    end = parse_jalali(params['date_to']).replace(hour=0) if params.get('date_to') else None
    if start and end and start > end:
        raise ValidationError('تاریخ پایان باید برابر یا بعد از تاریخ شروع باشد.')
    bounds = {}
    if start:
        bounds['started_at__gte'] = start
    if end:
        bounds['started_at__lt'] = end + timedelta(days=1)
    return bounds


@api_view(['GET'])
@permission_classes([ScopedAdmin])
def script_ranking(request, script_id):
    script = get_object_or_404(Script, pk=script_id)
    now = timezone.now()
    bounds = attempt_date_bounds(request.query_params)
    period = Q(**{f'quiz_attempts__{key}': value for key, value in bounds.items()})
    finished = period & Q(quiz_attempts__finished_at__isnull=False, quiz_attempts__score__isnull=False)
    taking = period & Q(quiz_attempts__finished_at__isnull=True, quiz_attempts__expires_at__gt=now)
    assignments = script.assignments.annotate(
        average_score=Avg('quiz_attempts__score', filter=finished),
        best_score=Max('quiz_attempts__score', filter=finished),
        graded_attempts=Count('quiz_attempts', filter=finished),
        active_attempts=Count('quiz_attempts', filter=taking),
    )
    eligible = Q(best_score__isnull=False) | Q(active_attempts__gt=0)
    if not bounds:
        eligible |= Q(outcome='completed')
    assignments = assignments.filter(eligible)
    rows = []
    previous_score = None
    rank = None
    for index, row in enumerate(assignments.select_related('user').order_by(
        F('average_score').desc(nulls_last=True), 'user_id',
    ), 1):
        if row.average_score != previous_score:
            rank = index if row.average_score is not None else None
            previous_score = row.average_score
        rows.append({
            'user_id': row.user_id,
            'name': row.user.get_full_name().strip() or row.user.username,
            'rank': rank,
            'average_score': row.average_score,
            'best_score': row.best_score,
            'graded_attempts': row.graded_attempts,
            'status': 'taking_test' if row.active_attempts and row.outcome == 'active' else row.outcome,
        })
    response = Response({'updated_at': now.isoformat(), 'results': rows})
    response['Cache-Control'] = 'no-store'
    return response


@api_view(['GET'])
@permission_classes([ScopedAdmin])
def ranking_member_attempts(request, script_id, user_id):
    from rest_framework.pagination import PageNumberPagination

    from .models import ScriptAssignment
    from .quiz_flow import pass_mark

    assignment = get_object_or_404(ScriptAssignment, script_id=script_id, user_id=user_id)
    paginator = PageNumberPagination()
    paginator.page_size = 10
    attempts = assignment.quiz_attempts.filter(**attempt_date_bounds(request.query_params)).select_related('resource').order_by('-started_at', '-pk')
    rows = []
    for attempt in paginator.paginate_queryset(attempts, request):
        graded = attempt.finished_at is not None and attempt.score is not None
        questions = []
        if graded:
            for index, question in enumerate(attempt.questions):
                options = question.get('options', [])
                answer = attempt.answers[index] if index < len(attempt.answers) else None
                correct = question.get('answer_index')
                questions.append({
                    'number': index + 1,
                    'text': question.get('question', ''),
                    'status': 'unanswered' if answer is None else 'correct' if answer == correct else 'wrong',
                    'answer': options[answer] if type(answer) is int and 0 <= answer < len(options) else None,
                    'correct_answer': options[correct] if type(correct) is int and 0 <= correct < len(options) else None,
                })
        rows.append({
            'id': str(attempt.pk), 'title': attempt.resource.title,
            'started_at': attempt.started_at, 'finished_at': attempt.finished_at,
            'status': 'graded' if graded else 'active' if not attempt.finished_at and attempt.expires_at > timezone.now() else 'ungraded',
            'score': attempt.score if graded else None, 'passed': attempt.passed if graded else None,
            'pass_percent': pass_mark(attempt.questions) if graded else None,
            'counts': {key: sum(q['status'] == key for q in questions) for key in ('correct', 'wrong', 'unanswered')},
            'questions': questions,
        })
    response = paginator.get_paginated_response(rows)
    from .exam_time import assignment_times
    totals=assignment_times(assignment)
    response.data['time_totals'] = {
        'engaged_seconds': totals['engaged_seconds'],
        'page_seconds': totals['page_seconds'],
    }
    response['Cache-Control'] = 'no-store'
    return response
