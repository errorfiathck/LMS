from datetime import timedelta
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import DirectMessage, QuizAttempt, Script, ScriptAssignment, ScriptResource, ScriptResourceProgress


class ScriptRestartTests(TestCase):
    def test_selected_restart_preserves_attempts_and_requires_current_revision(self):
        users = get_user_model()
        admin = users.objects.create_superuser(username='restart-admin')
        member = users.objects.create_user(username='restart-member')
        script = Script.objects.create(title='Training', is_published=True)
        quiz = ScriptResource.objects.create(script=script, title='Quiz', kind='test', ordering=0)
        stage = ScriptResource.objects.create(script=script, title='Read', kind='text', ordering=1)
        now = timezone.now()
        assignment = ScriptAssignment.objects.create(script=script, user=member, acknowledged_at=now)
        ScriptResourceProgress.objects.create(assignment=assignment, resource=quiz, state='available')
        progress = ScriptResourceProgress.objects.create(assignment=assignment, resource=stage, state='locked', page_seconds=14)
        attempt = QuizAttempt.objects.create(assignment=assignment, resource=quiz, started_at=now, expires_at=now+timedelta(minutes=5))
        client = APIClient()
        url = f'/api/admin/scripts/{script.pk}/restart/'
        payload = {'stage_id':str(stage.pk), 'assignment_id':str(assignment.pk), 'confirm':True}
        client.force_authenticate(member)
        self.assertEqual(client.post(url, payload, format='json', secure=True).status_code,403)
        client.force_authenticate(admin)
        self.assertEqual(client.post(url, payload, format='json', secure=True).status_code,409)
        attempt.finished_at = now
        attempt.score = 50
        attempt.save()
        self.assertEqual(client.post(url, payload, format='json', secure=True).status_code,200)
        progress.refresh_from_db()
        assignment.refresh_from_db()
        self.assertEqual((progress.state, progress.page_seconds), ('available',0))
        self.assertEqual(assignment.progress.get(resource=quiz).state,'completed')
        self.assertEqual(assignment.quiz_attempts.get().score,50)
        self.assertEqual(DirectMessage.objects.filter(user=member).count(),1)
        client.force_authenticate(member)
        activity = f'/api/scripts/{assignment.pk}/resources/{stage.pk}/activity/'
        self.assertEqual(client.post(activity, {'action':'open'}, format='json', secure=True).status_code,409)
        revision = assignment.result_snapshot['admin_restart_revision']
        self.assertEqual(client.post(activity, {'action':'open','content_revision':revision}, format='json', secure=True).status_code,200)
        client.force_authenticate(admin)
        self.assertEqual(client.post(url, {**payload,'stage_id':str(quiz.pk)}, format='json', secure=True).status_code,200)
        assignment.refresh_from_db()
        self.assertIsNone(assignment.acknowledged_at)
        self.assertEqual(assignment.progress.get(resource=stage).state,'locked')

    def test_append_extends_active_and_completed_members_when_enabled(self):
        users = get_user_model()
        admin = users.objects.create_superuser(username='append-admin')
        script = Script.objects.create(title='Training', learning_policy={'include_new_stages': True})
        first = ScriptResource.objects.create(script=script, title='First', kind='text')
        active = ScriptAssignment.objects.create(script=script, user=users.objects.create_user(username='active'))
        completed = ScriptAssignment.objects.create(script=script, user=users.objects.create_user(username='completed'),
                                                    ended_at=timezone.now(), outcome='completed')
        ScriptResourceProgress.objects.create(assignment=active, resource=first, state='available')
        ScriptResourceProgress.objects.create(assignment=completed, resource=first, state='completed')
        client = APIClient()
        client.force_authenticate(admin)
        response = client.post(f'/api/admin/scripts/{script.pk}/resources/',
                               {'title':'Added','kind':'text','text_content':'New material','required':False},
                               format='json', secure=True)
        self.assertEqual(response.status_code,201,response.data)
        added = script.resources.get(pk=response.data['id'])
        self.assertGreater(added.ordering,first.ordering)
        self.assertFalse(added.required)
        self.assertEqual(active.progress.get(resource=added).state,'locked')
        completed.refresh_from_db()
        self.assertIsNone(completed.ended_at)
        self.assertEqual(completed.progress.get(resource=added).state,'available')

    def test_bulk_selection_roster_and_all_or_nothing_validation(self):
        import uuid

        from .models import AuditLog
        from .personnel_models import Team, TeamMembership

        users = get_user_model()
        admin = users.objects.create_superuser(username='bulk-admin')
        script = Script.objects.create(title='Training')
        first = ScriptResource.objects.create(script=script, title='First', kind='test')
        members = [
            ScriptAssignment.objects.create(script=script, user=users.objects.create_user(username=f'bulk-{i}'))
            for i in range(3)
        ]
        for member in members:
            ScriptResourceProgress.objects.create(assignment=member, resource=first, state='in_progress')
        now = timezone.now()
        team = Team.objects.create(name='Sales')
        TeamMembership.objects.create(user=members[0].user, team=team, started_at=now)
        attempt = QuizAttempt.objects.create(assignment=members[1], resource=first, started_at=now,
                                            expires_at=now+timedelta(minutes=5))
        client = APIClient()
        client.force_authenticate(admin)
        url = f'/api/admin/scripts/{script.pk}/restart/'
        response = client.get(url, secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['assignments'][0]['teams'], [{'id':team.pk,'name':'Sales'}])
        self.assertEqual(response.data['assignments'][0]['stage_id'], str(first.pk))
        self.assertTrue(response.data['assignments'][1]['active_quiz'])
        ids = [str(member.pk) for member in members[:2]]
        payload = {'stage_id':str(first.pk),'assignment_ids':ids,'confirm':True,'reason':'Curriculum change'}
        self.assertEqual(client.post(url,payload,format='json',secure=True).status_code,409)
        self.assertEqual(client.post(url,{**payload,'assignment_ids':[ids[0],str(uuid.uuid4())]},format='json',secure=True).status_code,404)
        self.assertEqual(client.post(url,{**payload,'assignment_ids':[]},format='json',secure=True).status_code,400)
        self.assertEqual(client.post(url,{**payload,'assignment_ids':[ids[0],ids[0]]},format='json',secure=True).status_code,400)
        self.assertFalse(DirectMessage.objects.exists())
        attempt.finished_at = now
        attempt.save(update_fields=['finished_at'])
        response = client.post(url,payload,format='json',secure=True)
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data['updated'],2)
        self.assertEqual(DirectMessage.objects.count(),2)
        self.assertEqual(AuditLog.objects.get(action='script_admin_restart').metadata['reason'],'Curriculum change')
        self.assertEqual(members[2].progress.get().state,'in_progress')

    def test_reset_archives_partial_and_completed_progress_across_repeated_runs(self):
        from .models import ScriptActivityEvent
        users = get_user_model()
        admin = users.objects.create_superuser(username='archive-admin')
        script = Script.objects.create(title='Archive path', is_published=True)
        stage = ScriptResource.objects.create(script=script, title='Lesson', kind='text')
        now = timezone.now()
        client = APIClient()
        client.force_authenticate(admin)
        assignments = []
        for index, outcome in enumerate(['active', 'completed']):
            assignment = ScriptAssignment.objects.create(script=script, user=users.objects.create_user(username=f'archive-{index}'),
                outcome=outcome, ended_at=now if outcome=='completed' else None,
                result_snapshot={'certificate_deferred_exams':['example'], 'attempts':[{'score':80}]}, acknowledged_at=now)
            ScriptResourceProgress.objects.create(assignment=assignment, resource=stage,
                state='completed' if outcome=='completed' else 'in_progress', engaged_seconds=91,
                position_seconds=42, page_seconds=100, quiz_score=80, quiz_answers=[1], failed_attempts=2)
            assignments.append(assignment)
        url = f'/api/admin/scripts/{script.pk}/restart/'
        payload = {'stage_id':str(stage.pk), 'assignment_ids':[str(row.pk) for row in assignments], 'confirm':True}
        self.assertEqual(client.post(url,payload,format='json',secure=True).status_code,200)
        for assignment in assignments:
            event = ScriptActivityEvent.objects.get(assignment=assignment,action='script_admin_restart')
            old = event.metadata['archived_state']['progress'][0]
            self.assertEqual((old['engaged_seconds'],old['position_seconds'],old['quiz_answers'],old['failed_attempts']), (91,42,[1],2))
            self.assertEqual(event.metadata['archived_state']['result']['attempts'],[{'score':80}])
            assignment.refresh_from_db()
            self.assertEqual(assignment.outcome,'active')
            self.assertIsNone(assignment.ended_at)
            self.assertIsNone(assignment.acknowledged_at)
            self.assertEqual(assignment.progress.get().state,'available')
        self.assertEqual(client.post(url,payload,format='json',secure=True).status_code,200)
        self.assertEqual(ScriptActivityEvent.objects.filter(action='script_admin_restart').count(),4)
        self.assertEqual(len(client.get(url,secure=True).data['history']),4)

    def test_admin_completion_preserves_real_results_and_allows_learner_to_earn_certificate(self):
        from .models import AuditLog, ScriptActivityEvent
        from .script_results import certificate_status

        users = get_user_model()
        admin = users.objects.create_superuser(username='completion-admin')
        script = Script.objects.create(title='Completion path', is_published=True)
        exam = ScriptResource.objects.create(script=script, title='Quiz', kind='test', ordering=1,
            quiz=[{'question':'Check', 'options':['A','B'], 'answer_index':0,'pass_percent':75}])
        lesson = ScriptResource.objects.create(script=script, title='Lesson', kind='text', ordering=0)
        now = timezone.now()
        assignments = [ScriptAssignment.objects.create(script=script, user=users.objects.create_user(username=f'completion-{i}'))
                       for i in range(3)]
        failed, passed, untouched = assignments
        failed.outcome = 'failed'
        failed.ended_at = now
        failed.save()
        ScriptResourceProgress.objects.create(assignment=failed, resource=lesson, state='in_progress', engaged_seconds=35)
        ScriptResourceProgress.objects.create(assignment=failed, resource=exam, state='failed', quiz_score=50, quiz_answers=[1], failed_attempts=1)
        ScriptResourceProgress.objects.create(assignment=passed, resource=exam, state='completed', quiz_score=100, quiz_answers=[0], completed_at=now)
        attempt = QuizAttempt.objects.create(assignment=failed, resource=exam, started_at=now,
                                            expires_at=now+timedelta(minutes=5), score=50, answers=[1], questions=exam.quiz)
        client = APIClient()
        url = f'/api/admin/scripts/{script.pk}/restart/'
        payload = {'operation':'complete','assignment_ids':[str(row.pk) for row in assignments[:2]],
                   'confirm':True,'reason':'Reviewed earlier training'}
        client.force_authenticate(failed.user)
        self.assertEqual(client.post(url,payload,format='json',secure=True).status_code,403)
        client.force_authenticate(admin)
        self.assertEqual(client.post(url,payload,format='json',secure=True).status_code,409)
        passed.refresh_from_db()
        self.assertEqual(passed.outcome,'active')
        attempt.finished_at=now
        attempt.save(update_fields=['finished_at'])
        other = ScriptAssignment.objects.create(script=Script.objects.create(title='Other'), user=untouched.user)
        for ids, status in [(payload['assignment_ids']+[str(other.pk)],404),
                            (payload['assignment_ids']*2,400), ([],400)]:
            self.assertEqual(client.post(url,{**payload,'assignment_ids':ids},format='json',secure=True).status_code,status)
        self.assertEqual(client.post(url,{**payload,'confirm':False},format='json',secure=True).status_code,400)
        response = client.post(url,payload,format='json',secure=True)
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data,{'updated':2,'unchanged':0})
        self.assertEqual(client.post(url,payload,format='json',secure=True).data,{'updated':0,'unchanged':2})
        self.assertEqual(AuditLog.objects.filter(action='script_admin_complete',actor=admin).count(),1)
        roster = client.get(url,secure=True).data
        self.assertEqual(len(roster['completion_history']),2)
        row = next(row for row in roster['assignments'] if row['user_id'] == failed.user_id)
        self.assertEqual((row['completed_stages'], row['total_stages'], row['admin_completed']), (2, 2, True))
        results = client.get(f'/api/admin/scripts/{script.pk}/ranking/members/{row["user_id"]}/', secure=True)
        self.assertEqual(results.status_code, 200, results.data)
        recorded = results.data['results'][0]
        self.assertEqual((recorded['id'], recorded['score'], recorded['passed']), (str(attempt.pk), 50, False))
        self.assertEqual(recorded['questions'][0]['answer'], 'B')
        for assignment, eligible in [(failed,False),(passed,True)]:
            assignment.refresh_from_db()
            self.assertEqual(assignment.outcome,'completed')
            self.assertEqual(assignment.result_snapshot['reason'],'admin_completed')
            progress = {row.resource_id:row for row in assignment.progress.all()}
            self.assertEqual({row.state for row in progress.values()},{'completed'})
            self.assertEqual(certificate_status(assignment,[lesson,exam],progress)['eligible'],eligible)
        self.assertEqual(failed.progress.get(resource=lesson).engaged_seconds,35)
        self.assertEqual(passed.progress.get(resource=exam).completed_at,now)
        self.assertEqual(failed.quiz_attempts.get().score,50)
        self.assertEqual(ScriptActivityEvent.objects.get(assignment=failed,action='script_admin_complete').metadata['previous_scores'],
                         {str(exam.pk):50})
        untouched.refresh_from_db()
        self.assertEqual(untouched.outcome,'active')
        client.force_authenticate(failed.user)
        self.assertEqual(client.post(f'/api/scripts/{failed.pk}/acknowledge/',{},format='json',secure=True).status_code,200)
        activity = f'/api/scripts/{failed.pk}/resources/{exam.pk}/activity/'
        attempt_id = str(uuid4())
        response = client.post(activity,{'action':'quiz_start','attempt_id':attempt_id},format='json',secure=True)
        self.assertEqual(response.status_code,200,response.data)
        response = client.post(activity,{'action':'quiz_submit','attempt_id':attempt_id,'answers':[0]},format='json',secure=True)
        self.assertEqual(response.status_code,200,response.data)
        failed.refresh_from_db()
        self.assertTrue(certificate_status(failed,[lesson,exam],{row.resource_id:row for row in failed.progress.all()})['eligible'])
