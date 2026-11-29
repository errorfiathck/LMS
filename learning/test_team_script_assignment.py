from django.contrib.auth import get_user_model
from django.test import TestCase
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Script,ScriptResource,ScriptAssignment,ScriptResourceProgress,AuditLog
from .personnel_models import Team,TeamMembership,AdminAccess

class TeamScriptAssignmentTests(TestCase):
    def setUp(self):
        cache.clear();self.addCleanup(cache.clear)
        User=get_user_model();self.admin=User.objects.create_superuser(username='team-script-admin',password=None)
        self.one=User.objects.create_user(username='team-script-one');self.two=User.objects.create_user(username='team-script-two')
        self.inactive=User.objects.create_user(username='team-script-inactive',is_active=False)
        self.other=User.objects.create_user(username='team-script-other')
        self.team=Team.objects.create(name='Team training');self.second=Team.objects.create(name='Other training')
        for u in (self.one,self.two,self.inactive,self.admin):TeamMembership.objects.create(team=self.team,user=u,started_at=timezone.now())
        TeamMembership.objects.create(team=self.second,user=self.other,started_at=timezone.now())
        self.script=Script.objects.create(title='Team script')
        self.first=ScriptResource.objects.create(script=self.script,title='First',kind='collection',ordering=0)
        self.child=ScriptResource.objects.create(script=self.script,parent=self.first,title='Child',kind='text',ordering=0,text_content='Text')
        self.last=ScriptResource.objects.create(script=self.script,title='Last',kind='text',ordering=1,text_content='Finish')
        self.client=APIClient();self.client.force_authenticate(self.admin)
        self.url=f'/api/admin/scripts/{self.script.pk}/assign/';self.audience=f'/api/admin/scripts/{self.script.pk}/teams/'
    def assign(self,**extra):return self.client.post(self.url,{'team_id':self.team.pk,**extra},format='json')
    def test_team_assignment_uses_current_active_members_and_initializes_collection_progress(self):
        response=self.assign();self.assertEqual(response.status_code,200,response.data);self.assertEqual(response.data['assigned'],3)
        self.assertEqual(set(ScriptAssignment.objects.values_list('user_id',flat=True)),{self.one.pk,self.two.pk,self.admin.pk})
        for assignment in ScriptAssignment.objects.all():
            self.assertEqual(assignment.assigned_by,self.admin)
            rows={p.resource_id:p.state for p in assignment.progress.all()}
            self.assertEqual(rows,{self.first.pk:'available',self.child.pk:'available',self.last.pk:'locked'})
        event=AuditLog.objects.filter(action='script_assigned').latest('pk');self.assertEqual(event.metadata['team_id'],self.team.pk)
    def test_repeated_assignment_preserves_progress_and_adds_only_new_members(self):
        self.assign();assignment=ScriptAssignment.objects.get(user=self.one)
        progress=assignment.progress.get(resource=self.child);progress.engaged_seconds=42;progress.save()
        again=self.assign();self.assertEqual(again.data['assigned'],0);self.assertEqual(again.data['already_assigned'],3)
        TeamMembership.objects.create(team=self.team,user=self.other,started_at=timezone.now(),ended_at=timezone.now())
        # Existing current membership in the other team is never counted from history.
        self.assertEqual(self.assign().data['assigned'],0)
        TeamMembership.objects.filter(user=self.other,ended_at__isnull=True).update(ended_at=timezone.now())
        TeamMembership.objects.create(team=self.team,user=self.other,started_at=timezone.now())
        self.assertEqual(self.assign().data['assigned'],1)
        progress.refresh_from_db();self.assertEqual(progress.engaged_seconds,42)
        self.assertEqual(ScriptAssignment.objects.count(),4)
    def test_audience_counts_exclude_inactive_and_historical_members(self):
        self.assign();response=self.client.get(self.audience);self.assertEqual(response.status_code,200,response.data)
        team=next(t for t in response.data if t['id']==self.team.pk)
        self.assertEqual((team['eligible'],team['already_assigned'],team['new_members']),(3,3,0))
        self.assertFalse(any('username' in item for item in response.data))
    def test_invalid_inactive_deleted_empty_and_draft_team_requests_do_not_assign(self):
        self.script.is_published=False;self.script.save();self.assertEqual(self.assign().status_code,400)
        self.script.is_published=True;self.script.save()
        self.team.active=False;self.team.save();self.assertEqual(self.assign().status_code,404)
        self.team.active=True;self.team.deleted_at=timezone.now();self.team.save();self.assertEqual(self.assign().status_code,404)
        self.assertNotIn(self.team.pk,[t['id'] for t in self.client.get(self.audience).data])
        empty=Team.objects.create(name='Empty training');self.assertEqual(self.assign(team_id=empty.pk).status_code,400)
        self.assertFalse(ScriptAssignment.objects.exists())
    def test_target_validation_and_individual_assignment_compatibility(self):
        for body in ({},{'team_id':self.team.pk,'user_ids':[self.one.pk]},{'team_id':None},{'team_id':True},{'user_ids':[]},{'user_ids':[1.5]}):
            self.assertEqual(self.client.post(self.url,body,format='json').status_code,400,body)
        response=self.client.post(self.url,{'user_ids':[self.one.pk,self.one.pk]},format='json')
        self.assertEqual(response.status_code,200,response.data);self.assertEqual(response.data['assigned'],1)
        self.assertEqual(self.assign().data['assigned'],2)
    def test_training_scope_controls_both_team_preview_and_assignment(self):
        User=get_user_model();reader=User.objects.create_user(username='training-team-reader',is_staff=True)
        policy=AdminAccess.objects.create(user=reader,grants={'training':'read'})
        self.client.force_authenticate(reader);self.assertEqual(self.client.get(self.audience).status_code,200)
        self.assertEqual(self.assign().status_code,403)
        policy.grants={'training':'write'};policy.save()
        self.assertEqual(self.assign().status_code,200)
        policy.grants={'accounts':'write'};policy.save()
        self.assertEqual(self.client.get(self.audience).status_code,403);self.assertEqual(self.assign().status_code,403)
    def test_member_directory_team_filter_combines_with_search_and_status(self):
        response=self.client.get('/api/admin/users/',{'team':self.team.pk,'search':'team-script','role':'learner','active':'1'})
        self.assertEqual(response.status_code,200);self.assertEqual({u['id'] for u in response.data['results']},{self.one.pk,self.two.pk})
        self.assertEqual(self.client.get('/api/admin/users/',{'team':self.team.pk,'search':'two'}).data['count'],1)

    def test_managers_can_be_selected_assigned_and_access_their_training(self):
        manager=get_user_model().objects.create_user(username='assigned-manager',is_staff=True)
        inactive=get_user_model().objects.create_user(username='inactive-manager',is_staff=True,is_active=False)
        directory=self.client.get('/api/admin/script-recipients/',{'page_size':500})
        self.assertEqual(directory.status_code,200)
        ids={row['id'] for row in directory.data['results']}
        self.assertTrue({manager.pk,self.admin.pk}.issubset(ids))
        self.assertNotIn(inactive.pk,ids)
        for user in (manager,self.admin):
            response=self.client.post(self.url,{'user_ids':[user.pk]},format='json')
            self.assertEqual(response.status_code,200,response.data)
            self.assertEqual(response.data['assigned'],1)
        self.client.force_authenticate(manager)
        response=self.client.get('/api/scripts/')
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(str(response.data[0]['id']),str(self.script.pk))
        self.assertEqual(self.client.post(self.url,{'user_ids':[self.one.pk]},format='json').status_code,403)
