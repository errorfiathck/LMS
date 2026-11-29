from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient
from .models import Script, ScriptAssignment, ScriptResource, ScriptResourceProgress, QuizAttempt
from .personnel_models import AdminAccess


class VisibilityTests(TestCase):
    def setUp(self):
        users = get_user_model()
        self.admin = users.objects.create_user(username='visibility-admin', is_staff=True)
        AdminAccess.objects.create(user=self.admin, grants={'training':'write'})
        self.user = users.objects.create_user(username='visibility-member')
        self.other = users.objects.create_user(username='visibility-other')
        self.script = Script.objects.create(title='Visible path')
        self.first = ScriptResource.objects.create(script=self.script, kind='text', title='First', text_content='public lesson', ordering=0)
        self.collection = ScriptResource.objects.create(script=self.script, kind='collection', title='Boundary', ordering=1)
        self.child = ScriptResource.objects.create(script=self.script, parent=self.collection, kind='text', title='Inside collection', text_content='included child')
        self.last = ScriptResource.objects.create(script=self.script, kind='test', title='Hidden exam', ordering=2, quiz=[{'question':'private question','options':['a','b'],'answer_index':0,'pass_percent':75}])
        self.assignment = ScriptAssignment.objects.create(script=self.script, user=self.user)
        for r in (self.first,self.collection,self.child,self.last):
            ScriptResourceProgress.objects.create(assignment=self.assignment, resource=r, state='available', page_seconds=19, engaged_seconds=11)
        self.url = f'/api/admin/scripts/{self.script.pk}/visibility/'
        self.client = APIClient()
        self.client.force_authenticate(self.admin)

    def limit(self, boundary):
        return self.client.patch(self.url, {'assignment_ids':[str(self.assignment.pk)], 'visible_through':str(boundary) if boundary else None}, format='json')

    def test_boundary_is_inclusive_children_visible_and_progress_preserved(self):
        before=list(self.assignment.progress.values())
        self.assertEqual(self.limit(self.collection.pk).status_code,200)
        self.client.force_authenticate(self.user)
        response=self.client.get('/api/scripts/')
        self.assertEqual(response.status_code,200)
        data=response.data[0]
        self.assertTrue(data['visibility_limited'])
        self.assertEqual([r['id'] for r in data['resources']],[str(self.first.pk),str(self.collection.pk)])
        self.assertEqual(data['resources'][1]['children'][0]['id'],str(self.child.pk))
        self.assertNotIn('private question',str(data))
        self.assertNotIn('Hidden exam',str(data))
        self.assertEqual(self.client.get(f'/api/scripts/resources/{self.last.pk}/file/').status_code,403)
        for action in ('quiz_start','quiz_resume','heartbeat','skip','complete'):
            self.assertEqual(self.client.post(f'/api/scripts/{self.assignment.pk}/resources/{self.last.pk}/activity/',{'action':action},format='json').status_code,403)
        self.assertEqual(list(self.assignment.progress.values()),before)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.limit(None).status_code,200)
        self.client.force_authenticate(self.user)
        self.assertEqual(len(self.client.get('/api/scripts/').data[0]['resources']),3)
        self.assertEqual(list(self.assignment.progress.values()),before)

    def test_permissions_and_cross_script_validation(self):
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.patch(self.url,{},format='json').status_code,403)
        self.client.force_authenticate(self.admin)
        foreign=ScriptResource.objects.create(script=Script.objects.create(title='Other'),kind='text',title='Foreign')
        self.assertEqual(self.limit(foreign.pk).status_code,400)
        self.assertEqual(self.limit(self.child.pk).status_code,400)
        other_assignment=ScriptAssignment.objects.create(script=foreign.script,user=self.other)
        self.assertEqual(self.client.patch(self.url,{'assignment_ids':[str(self.assignment.pk),str(other_assignment.pk)],'visible_through':str(self.first.pk)},format='json').status_code,400)
        self.assignment.refresh_from_db();self.assertIsNone(self.assignment.visible_through)
        policy=self.admin.admin_access if hasattr(self.admin,'admin_access') else AdminAccess.objects.get(user=self.admin)
        policy.grants={'training':'read'};policy.save()
        self.assertEqual(self.client.get(self.url).status_code,200)
        self.assertEqual(self.limit(self.first.pk).status_code,403)

    def test_deleted_boundary_fails_closed_and_reordering_follows_stage(self):
        self.assertEqual(self.limit(self.collection.pk).status_code,200)
        self.first.ordering=3;self.first.save()
        self.client.force_authenticate(self.user)
        self.assertEqual([r['id'] for r in self.client.get('/api/scripts/').data[0]['resources']],[str(self.collection.pk)])
        self.collection.delete()
        data=self.client.get('/api/scripts/').data[0]
        self.assertEqual(data['resources'],[])
        self.assertTrue(data['visibility_limited'])

    def test_bulk_change_is_atomic_when_exam_would_be_hidden(self):
        from django.utils import timezone
        from datetime import timedelta
        second=ScriptAssignment.objects.create(script=self.script,user=self.other)
        now=timezone.now()
        attempt=QuizAttempt.objects.create(assignment=second,resource=self.last,started_at=now,expires_at=now+timedelta(minutes=20),questions=self.last.quiz)
        body={'assignment_ids':[str(self.assignment.pk),str(second.pk)],'visible_through':str(self.first.pk)}
        self.assertEqual(self.client.patch(self.url,body,format='json').status_code,409)
        self.assignment.refresh_from_db();second.refresh_from_db()
        self.assertIsNone(self.assignment.visible_through)
        self.assertIsNone(second.visible_through)
        attempt.finished_at=now;attempt.save()
        self.assertEqual(self.client.patch(self.url,body,format='json').status_code,200)
        self.assignment.refresh_from_db();second.refresh_from_db()
        self.assertEqual(self.assignment.visible_through,self.first.pk)
        self.assertEqual(second.visible_through,self.first.pk)

    def test_existing_unrestricted_assignment_keeps_all_resources(self):
        self.client.force_authenticate(self.user)
        data=self.client.get('/api/scripts/').data[0]
        self.assertFalse(data['visibility_limited'])
        self.assertEqual(len(data['resources']),3)

    def test_reordering_cannot_hide_a_running_exam(self):
        from django.utils import timezone
        from datetime import timedelta
        self.limit(self.last.pk)
        now=timezone.now()
        QuizAttempt.objects.create(assignment=self.assignment,resource=self.last,started_at=now,expires_at=now+timedelta(minutes=20),questions=self.last.quiz)
        # Move the boundary ahead of the exam by choosing another inclusive boundary first.
        self.last.ordering=0;self.last.save()
        self.first.ordering=1;self.first.save()
        self.assignment.visible_through=self.first.pk;self.assignment.save()
        response=self.client.post(f'/api/admin/scripts/{self.script.pk}/reorder/',{'resource_ids':[str(self.first.pk),str(self.last.pk),str(self.collection.pk)],'preserve_progress':True},format='json')
        self.assertEqual(response.status_code,409)
        self.last.refresh_from_db();self.assertEqual(self.last.ordering,0)
