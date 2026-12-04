from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import QuizAttempt, Script, ScriptAssignment, ScriptResource


class ScriptRankingTests(TestCase):
    def test_average_scores_ties_live_status_and_permissions(self):
        users = get_user_model()
        admin = users.objects.create_superuser(username='admin', password='test')
        script = Script.objects.create(title='Training')
        quiz = ScriptResource.objects.create(script=script, title='Quiz', kind='test')
        now = timezone.now()
        assignments = [
            ScriptAssignment.objects.create(
                script=script, user=users.objects.create_user(username=name), outcome=outcome,
            )
            for name, outcome in [('first','completed'),('second','active'),('third','active'),('fourth','active'),('fifth','active'),('sixth','active')]
        ]
        for index, score in [(0,100),(0,50),(1,90),(2,0),(5,89.999),(5,60.001)]:
            QuizAttempt.objects.create(assignment=assignments[index], resource=quiz, score=score,
                                       started_at=now, expires_at=now, finished_at=now)
        for index, expires_at in [(1,now+timedelta(minutes=5)),(3,now+timedelta(minutes=5)),(4,now)]:
            QuizAttempt.objects.create(assignment=assignments[index], resource=quiz, started_at=now, expires_at=expires_at)
        client = APIClient()
        url = f'/api/admin/scripts/{script.pk}/ranking/'
        client.force_authenticate(assignments[0].user)
        self.assertEqual(client.get(url, secure=True).status_code,403)
        client.force_authenticate(admin)
        response = client.get(url, secure=True)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response['Cache-Control'],'no-store')
        self.assertEqual([(r['rank'],r['average_score'],r['best_score'],r['status']) for r in response.data['results']],
                         [(1,90,90,'taking_test'),(2,75,100,'completed'),(2,75,89.999,'active'),(4,0,0,'active'),(None,None,None,'taking_test')])

    def test_member_details_use_attempt_snapshot_and_hide_active_answers(self):
        users = get_user_model()
        admin = users.objects.create_superuser(username='reviewer', password='test')
        member = users.objects.create_user(username='member')
        script = Script.objects.create(title='Training')
        quiz = ScriptResource.objects.create(script=script, title='Quiz', kind='test')
        assignment = ScriptAssignment.objects.create(script=script, user=member)
        now = timezone.now()
        snapshot = [{'question':text,'options':['A','B'],'answer_index':0,'pass_percent':75}
                    for text in ['Answered incorrectly','Unanswered','Answered correctly']]
        QuizAttempt.objects.create(assignment=assignment, resource=quiz, started_at=now,
                                   expires_at=now, finished_at=now, score=22.22,
                                   questions=snapshot, answers=[1,None,0])
        QuizAttempt.objects.create(assignment=assignment, resource=quiz, started_at=now+timedelta(seconds=1),
                                   expires_at=now+timedelta(minutes=2), questions=snapshot, answers=[1])
        client = APIClient()
        url = f'/api/admin/scripts/{script.pk}/ranking/members/{member.pk}/'
        client.force_authenticate(member)
        self.assertEqual(client.get(url, secure=True).status_code, 403)
        client.force_authenticate(admin)
        response = client.get(url, secure=True)
        self.assertEqual(response.status_code, 200)
        active, graded = response.data['results']
        self.assertEqual(active['questions'], [])
        self.assertIsNone(active['score'])
        self.assertEqual(graded['score'], 22.22)
        self.assertEqual(graded['counts'], {'correct':1,'wrong':1,'unanswered':1})
        self.assertEqual(graded['questions'][0]['answer'], 'B')
        self.assertEqual(graded['questions'][0]['correct_answer'], 'A')
        self.assertEqual(graded['questions'][1]['text'], 'Unanswered')
        other = Script.objects.create(title='Other')
        self.assertEqual(client.get(f'/api/admin/scripts/{other.pk}/ranking/members/{member.pk}/', secure=True).status_code, 404)

    def test_tehran_date_filter_limits_scores_and_member_attempts(self):
        from .iranian_dates import parse_jalali

        users = get_user_model()
        admin = users.objects.create_superuser(username='date-admin', password='test')
        script = Script.objects.create(title='Dated training')
        quiz = ScriptResource.objects.create(script=script, title='Quiz', kind='test')
        member = users.objects.create_user(username='dated-member')
        assignment = ScriptAssignment.objects.create(script=script, user=member)
        start = parse_jalali('1404/01/01').replace(hour=0)
        for instant, score in [
            (start-timedelta(seconds=1), 100), (start, 20),
            (start+timedelta(days=1,seconds=-1), 80), (start+timedelta(days=1), 100),
        ]:
            QuizAttempt.objects.create(assignment=assignment, resource=quiz, started_at=instant,
                                       expires_at=instant, finished_at=instant, score=score)
        client = APIClient()
        client.force_authenticate(admin)
        url = f'/api/admin/scripts/{script.pk}/ranking/'
        dates = {'date_from':'۱۴۰۴/۰۱/۰۱','date_to':'1404/01/01'}
        response = client.get(url, dates, secure=True)
        self.assertEqual(response.status_code, 200)
        row, = response.data['results']
        self.assertEqual((row['average_score'],row['best_score'],row['graded_attempts']), (50,80,2))
        details = client.get(f'{url}members/{member.pk}/', dates, secure=True)
        self.assertEqual([row['score'] for row in details.data['results']], [80,20])
        self.assertEqual(client.get(url, {**dates,'date_to':'1403/12/29'}, secure=True).status_code,400)
        self.assertEqual(client.get(url, {'date_from':'invalid'}, secure=True).status_code,400)

    def test_member_time_totals_are_assignment_scoped_and_independent_of_attempt_dates(self):
        from .models import ScriptResourceProgress
        users = get_user_model()
        admin = users.objects.create_superuser(username='time-admin', password=None)
        member = users.objects.create_user(username='time-member')
        script = Script.objects.create(title='Timed training')
        assignment = ScriptAssignment.objects.create(script=script, user=member)
        parent = ScriptResource.objects.create(script=script, title='Group', kind='collection')
        child = ScriptResource.objects.create(script=script, parent=parent, title='File', kind='video')
        for resource, interaction, page in [(parent, 0, 12), (child, 62, 123)]:
            ScriptResourceProgress.objects.create(assignment=assignment, resource=resource,
                                                   engaged_seconds=interaction, page_seconds=page)
        other = ScriptAssignment.objects.create(script=script, user=admin)
        ScriptResourceProgress.objects.create(assignment=other, resource=child, engaged_seconds=999, page_seconds=999)
        client = APIClient()
        client.force_authenticate(admin)
        url = f'/api/admin/scripts/{script.pk}/ranking/members/{member.pk}/'
        response = client.get(url, secure=True)
        self.assertEqual(response.data['time_totals'], {'engaged_seconds':62, 'page_seconds':123})
        self.assertEqual(response.data['count'], 0)
        empty = client.get(f'/api/admin/scripts/{script.pk}/ranking/members/{admin.pk}/', secure=True)
        self.assertEqual(empty.data['time_totals']['engaged_seconds'], 999)
