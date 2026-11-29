from django.test import TestCase

from .models import QuizAttempt, QuizQuestionReport
from .personnel_models import AdminAccess
from . import test_quiz_termination as fixtures


class QuestionReportTests(TestCase):
    setUp = fixtures.TimedQuizFlowTests.setUp
    start = fixtures.TimedQuizFlowTests.start
    action = fixtures.TimedQuizFlowTests.action

    def submit_report(self, key, index=0, description='  The question is ambiguous.  '):
        return self.client.post(f'/api/quiz-attempts/{key}/question-reports/', {
            'question_index': index, 'description': description,
        }, format='json')

    def test_report_preserves_snapshot_and_quiz_state_and_is_idempotent(self):
        key = self.start()
        self.action('answer', attempt_id=key, answers=[1], answer_revision=1)
        attempt = QuizAttempt.objects.values().get(pk=key)
        self.quiz.quiz = [{'question': 'New text', 'options': ['A', 'B'], 'answer_index': 0}]
        self.quiz.save(update_fields=['quiz'])
        result = self.submit_report(key)
        self.assertEqual(result.status_code, 201)
        retry = self.submit_report(key, description='Replacement')
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(result.data['id'], retry.data['id'])
        self.assertEqual(QuizAttempt.objects.values().get(pk=key), attempt)
        report = QuizQuestionReport.objects.get()
        self.assertEqual(report.question, {'text': 'Choose', 'options': ['Wrong', 'Right']})
        self.assertEqual(report.description, 'The question is ambiguous.')
        reply = self.action('quiz_status', attempt_id=key).data
        self.assertEqual(reply['questions'], [{'question': 'Choose', 'options': ['Wrong', 'Right']}])
        self.assertEqual(reply['reported_questions'], [0])
        self.assertTrue(self.action('quiz_submit', attempt_id=key, answers=[1]).data['passed'])

    def test_owner_validation_and_report_after_finish(self):
        key = self.start()
        for index in [-1, 1, '0', True]:
            self.assertEqual(self.submit_report(key, index).status_code, 400)
        for description in ['', '  ', None, 'a' * 2001, 'a\x00b']:
            self.assertEqual(self.submit_report(key, description=description).status_code, 400)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.submit_report(key).status_code, 404)
        self.assertFalse(QuizQuestionReport.objects.exists())
        self.client.force_authenticate(self.user)
        self.action('quiz_submit', attempt_id=key, answers=[1])
        self.assertEqual(self.submit_report(key).status_code, 201)

    def test_inbox_visibility_search_and_review_permissions(self):
        key = self.start()
        report_id = self.submit_report(key).data['id']
        inbox = '/api/admin/notifications/?type=question_reports'
        review = f'/api/admin/notifications/question-reports/{report_id}/review/'
        self.assertEqual(self.client.get(inbox).status_code, 403)
        self.other.is_staff = True
        self.other.save(update_fields=['is_staff'])
        access = AdminAccess.objects.create(user=self.other, grants={'accounts': 'write'})
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(inbox).status_code, 403)
        access.grants = {'training': 'read'}
        access.save(update_fields=['grants'])
        row = self.client.get(inbox + '&search=ambiguous').data['results'][0]
        self.assertEqual(row['question_report']['number'], 1)
        self.assertFalse(row['can_review'])
        self.assertEqual(self.client.post(review).status_code, 403)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.get(inbox).data['attention_count'], 1)
        self.assertEqual(self.client.post(review).status_code, 200)
        reviewed = QuizQuestionReport.objects.get().reviewed_at
        self.assertEqual(self.client.post(review).status_code, 200)
        self.assertEqual(QuizQuestionReport.objects.get().reviewed_at, reviewed)
        self.assertEqual(self.client.get(inbox).data['results'], [])
        self.assertEqual(self.client.get(inbox + '&status=resolved').data['results'][0]['status'], 'reviewed')
