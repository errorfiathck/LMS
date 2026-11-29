from django.test import TestCase
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.core.cache import cache
from rest_framework.test import APIClient
from .models import Script, ScriptResource, ScriptAssignment, ScriptResourceProgress, DirectMessage
from .views import _script_rating, _script_payload
from .script_progress import build_row


class CurriculumProgressTests(TestCase):
    def setUp(self):
        cache.clear()
        self.admin=get_user_model().objects.create_superuser(username='curriculum-admin')
        self.user=get_user_model().objects.create_user(username='curriculum-user')
        self.script=Script.objects.create(title='Curriculum',is_published=True)
        self.first=ScriptResource.objects.create(script=self.script,title='Passed',kind='text',required=False,ordering=0)
        self.second=ScriptResource.objects.create(script=self.script,title='Current',kind='text',required=False,ordering=1)
        self.assignment=ScriptAssignment.objects.create(script=self.script,user=self.user,acknowledged_at=timezone.now())
        self.completed=ScriptResourceProgress.objects.create(assignment=self.assignment,resource=self.first,state='completed',engaged_seconds=100,page_seconds=120,position_seconds=90,completed_at=timezone.now())
        self.current=ScriptResourceProgress.objects.create(assignment=self.assignment,resource=self.second,state='in_progress',position_seconds=42,engaged_seconds=25,page_seconds=40)
        self.client=APIClient();self.client.force_authenticate(self.admin)

    def tearDown(self):
        cache.clear()

    def add_stage(self):
        response=self.client.post(f'/api/admin/scripts/{self.script.pk}/resources/',{'title':'New required stage','kind':'text','text_content':'New material','required':True},format='json',secure=True)
        self.assertEqual(response.status_code,201,response.data)
        return ScriptResource.objects.get(pk=response.data['id'])

    def test_appending_required_stage_keeps_original_credit_and_checkpoints(self):
        self.script.learning_policy={'include_new_stages':True}
        self.script.save()
        self.assertEqual(_script_rating(self.assignment)['completed_percent'],50)
        added=self.add_stage()
        self.assertEqual(_script_rating(self.assignment)['completed_percent'],33)
        self.completed.refresh_from_db();self.current.refresh_from_db()
        self.assertEqual((self.completed.state,self.completed.engaged_seconds,self.completed.page_seconds,self.completed.position_seconds),('completed',100,120,90))
        self.assertEqual((self.current.state,self.current.position_seconds),('in_progress',42))
        self.assertEqual(self.assignment.progress.get(resource=added).state,'locked')
        self.assertFalse(DirectMessage.objects.exists())

    def test_completed_assignment_keeps_completed_curriculum_after_append(self):
        self.current.state='completed';self.current.save()
        self.assignment.ended_at=timezone.now();self.assignment.outcome='completed'
        self.assignment.result_snapshot={'resources':[{'id':str(self.first.pk)},{'id':str(self.second.pk)}]}
        self.assignment.save()
        added=self.add_stage()
        self.assertEqual(_script_rating(self.assignment)['completed_percent'],100)
        payload=_script_payload(self.script,assignment=self.assignment)
        self.assertEqual(len(payload['resources']),2)
        self.assertTrue(payload['certificate']['eligible'])
        self.assertFalse(self.assignment.progress.filter(resource=added).exists())
        roots=list(self.script.resources.filter(parent__isnull=True))
        self.assignment.last_learning_activity=None
        report=build_row(self.assignment,roots,[])
        self.assertEqual((report['completed_stages'],report['total_stages']),(2,2))
        self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.outcome,'completed')

    def test_review_access_lock_does_not_erase_unrelated_completion_from_payload(self):
        self.current.state='completed';self.current.save()
        self.assignment.result_snapshot={'pending_reviews':[str(self.first.pk)]}
        self.assignment.save()
        self.completed.state='available';self.completed.save()
        payload=_script_payload(self.script,assignment=self.assignment)
        row=next(r for r in payload['resources'] if r['id']==str(self.second.pk))
        self.assertEqual((row['state'],row['progress_state']),('locked','completed'))
        self.assertEqual(_script_rating(self.assignment)['completed_percent'],50)
