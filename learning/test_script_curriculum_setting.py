from django.test import TestCase
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Script, ScriptAssignment, ScriptResource, ScriptResourceProgress
from .script_results import assignment_resources, finalize_assignment
from .script_policy import policy_for
from .script_visibility import can_view
from .views import _script_payload


class ScriptCurriculumSettingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.admin=get_user_model().objects.create_superuser(username='curriculum-setting-admin')
        self.user=get_user_model().objects.create_user(username='curriculum-setting-user')
        self.script=Script.objects.create(title='Training',is_published=True)
        self.old=ScriptResource.objects.create(script=self.script,title='Old',kind='text',text_content='Content')
        self.assignment=ScriptAssignment.objects.create(script=self.script,user=self.user,acknowledged_at=timezone.now(),outcome='completed',ended_at=timezone.now(),result_snapshot={'resources':[{'id':str(self.old.pk)}]})
        self.row=ScriptResourceProgress.objects.create(assignment=self.assignment,resource=self.old,state='completed',page_seconds=120,engaged_seconds=60,position_seconds=50,quiz_score=85)
        self.client=APIClient();self.client.force_authenticate(self.admin)

    def tearDown(self):cache.clear()

    def setting(self,enabled):
        reply=self.client.patch(f'/api/admin/scripts/{self.script.pk}/',{'learning_policy':{'include_new_stages':enabled}},format='json',secure=True)
        self.assertEqual(reply.status_code,200,reply.data)
        self.script.refresh_from_db();self.assignment.refresh_from_db()
        return reply

    def add(self):
        reply=self.client.post(f'/api/admin/scripts/{self.script.pk}/resources/',{'kind':'text','title':'New','text_content':'New material'},format='json',secure=True)
        self.assertEqual(reply.status_code,201,reply.data)
        return ScriptResource.objects.get(pk=reply.data['id'])

    def test_off_hides_new_steps_for_old_active_and_completed_assignments(self):
        self.setting(False)
        new=self.add();self.assignment.refresh_from_db()
        self.assertFalse(can_view(self.assignment,new))
        self.assertEqual(len(_script_payload(self.script,assignment=self.assignment)['resources']),1)
        self.assertFalse(self.assignment.progress.filter(resource=new).exists())
        self.assignment.outcome='active';self.assignment.ended_at=None;self.assignment.save()
        other=self.add();self.assignment.refresh_from_db()
        self.assertFalse(can_view(self.assignment,other))
        self.assertEqual(self.assignment.progress.count(),1)

    def test_on_adds_existing_and_future_stages_without_resetting_results(self):
        new=self.add()
        old_end=self.assignment.ended_at
        self.setting(True)
        self.row.refresh_from_db()
        self.assertEqual((self.row.state,self.row.page_seconds,self.row.engaged_seconds,self.row.position_seconds,self.row.quiz_score),('completed',120,60,50,85))
        self.assertEqual(self.assignment.outcome,'active')
        self.assertIsNone(self.assignment.ended_at)
        self.assertTrue(can_view(self.assignment,new))
        self.assertEqual(self.assignment.progress.get(resource=new).state,'available')
        self.assertEqual(len(self.assignment.result_snapshot['completion_history']),1)
        self.setting(True)
        self.assertEqual(len(self.assignment.result_snapshot['completion_history']),1)
        future=self.add();self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.progress.get(resource=future).state,'locked')
        self.assertEqual(self.assignment.progress.get(resource=new).state,'available')
        self.setting(False)
        hidden=self.add();self.assignment.refresh_from_db()
        self.assertFalse(can_view(self.assignment,hidden))
        self.assertTrue(can_view(self.assignment,new))
        self.assignment.progress.update(state='completed')
        finalize_assignment(self.assignment,'completed',timezone.now())
        self.assignment.refresh_from_db()
        self.assertEqual(len(self.assignment.result_snapshot['completion_history']),1)

    def test_extension_respects_individual_visibility_limit(self):
        self.assignment.visible_through=self.old.pk;self.assignment.save()
        new=self.add();self.setting(True)
        self.assertFalse(can_view(self.assignment,new))
        self.assertEqual(self.assignment.outcome,'completed')
        from .views import _script_rating
        self.assertEqual(_script_rating(self.assignment)['completed_percent'],100)

    def test_new_assignment_receives_current_script_even_when_setting_is_off(self):
        self.setting(False);new=self.add()
        user=get_user_model().objects.create_user(username='new-curriculum-user')
        reply=self.client.post(f'/api/admin/scripts/{self.script.pk}/assign/',{'user_ids':[user.pk]},format='json',secure=True)
        self.assertEqual(reply.status_code,200,reply.data)
        assignment=ScriptAssignment.objects.get(script=self.script,user=user)
        self.assertTrue(assignment.progress.filter(resource=new).exists())
        self.assertTrue(can_view(assignment,new))

    def test_running_exam_and_existing_frontier_are_not_changed(self):
        from .models import QuizAttempt
        from datetime import timedelta
        self.assignment.outcome='active';self.assignment.ended_at=None;self.assignment.save()
        self.row.state='in_progress';self.row.save()
        attempt=QuizAttempt.objects.create(assignment=self.assignment,resource=self.old,started_at=timezone.now(),expires_at=timezone.now()+timedelta(minutes=30),questions=[{'question':'Existing','options':['A','B'],'answer_index':0}],answers=[0])
        self.add();self.setting(True)
        self.row.refresh_from_db();attempt.refresh_from_db()
        self.assertEqual(self.row.state,'in_progress')
        self.assertEqual(attempt.answers,[0])
        self.assertIsNone(attempt.finished_at)
