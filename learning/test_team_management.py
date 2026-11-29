from django.test import TestCase
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient
from .models import AuditLog
from .personnel_models import Team,TeamMembership,AdminAccess,PersonnelRecord

class TeamManagementTests(TestCase):
    def setUp(self):
        User=get_user_model();self.admin=User.objects.create_superuser(username='team-admin',password=None)
        self.member=User.objects.create_user(username='team-member')
        self.other=User.objects.create_user(username='team-other')
        self.first=Team.objects.create(name='Team Sales');self.second=Team.objects.create(name='Team Content')
        self.client=APIClient();self.client.force_authenticate(self.admin)
    def url(self,team=None,suffix=''):
        return '/api/admin/personnel/teams/'+(str(team.pk)+'/' if team else '')+suffix
    def add(self,user=None,team=None):
        return self.client.put(self.url(team or self.first,'members/'),{'user_id':(user or self.member).pk},format='json')
    def test_team_click_endpoints_add_multiple_remove_and_retain_history(self):
        self.assertEqual(self.add().status_code,200)
        self.assertEqual(self.add().status_code,200)
        self.assertEqual(TeamMembership.objects.filter(user=self.member).count(),1)
        self.assertEqual(self.add(team=self.second).status_code,200)
        self.assertEqual(TeamMembership.objects.filter(user=self.member,ended_at__isnull=True).count(),2)
        old=TeamMembership.objects.get(user=self.member,team=self.first);self.assertIsNone(old.ended_at)
        self.assertEqual(self.client.delete(self.url(self.second,'members/'),{'user_id':self.member.pk},format='json').status_code,200)
        self.assertEqual(list(TeamMembership.objects.filter(user=self.member,ended_at__isnull=True).values_list('team_id',flat=True)),[self.first.pk])
        self.assertEqual(TeamMembership.objects.filter(user=self.member).count(),2)
    def test_stale_removal_never_removes_member_from_a_different_team(self):
        self.add();self.add(team=self.second)
        response=self.client.delete(self.url(self.first,'members/'),{'user_id':self.member.pk},format='json')
        self.assertEqual(response.status_code,200)
        self.assertEqual(TeamMembership.objects.get(user=self.member,ended_at__isnull=True).team,self.second)
        self.assertEqual(self.client.delete(self.url(self.first,'members/'),{'user_id':self.member.pk},format='json').status_code,409)
    def test_deletion_closes_memberships_preserves_records_and_removes_team_from_directory(self):
        self.add();self.add(self.other)
        record=PersonnelRecord.objects.create(user=self.member,kind='agreement',title='Retained agreement',occurred_at=timezone.now())
        response=self.client.delete(self.url(self.first),{'confirm':True},format='json');self.assertEqual(response.status_code,204,response.data)
        self.first.refresh_from_db();self.assertFalse(self.first.active);self.assertIsNotNone(self.first.deleted_at)
        self.assertFalse(TeamMembership.objects.filter(team=self.first,ended_at__isnull=True).exists())
        self.assertEqual(TeamMembership.objects.filter(team=self.first).count(),2)
        self.assertTrue(PersonnelRecord.objects.filter(pk=record.pk).exists())
        self.assertTrue(get_user_model().objects.filter(pk=self.member.pk).exists())
        self.assertNotIn(self.first.pk,[t['id'] for t in self.client.get(self.url()).data])
        users=self.client.get('/api/admin/users/?team=none').data['results']
        self.assertIn(self.member.pk,[u['id'] for u in users]);self.assertIsNone(next(u for u in users if u['id']==self.member.pk)['team'])
        history=self.client.get(f'/api/admin/personnel/users/{self.member.pk}/team/').data
        self.assertEqual(history[0]['team'],self.first.name);self.assertIsNotNone(history[0]['ended_at'])
        self.assertEqual(AuditLog.objects.filter(action='team_deleted').count(),1)
    def test_deletion_requires_confirmation_and_repeated_delete_does_not_change_history(self):
        self.add()
        self.assertEqual(self.client.delete(self.url(self.first),{},format='json').status_code,400)
        self.assertTrue(TeamMembership.objects.filter(team=self.first,ended_at__isnull=True).exists())
        self.assertEqual(self.client.delete(self.url(self.first),{'confirm':True},format='json').status_code,204)
        ended=TeamMembership.objects.get(user=self.member).ended_at
        self.assertEqual(self.client.delete(self.url(self.first),{'confirm':True},format='json').status_code,404)
        self.assertEqual(TeamMembership.objects.get(user=self.member).ended_at,ended)
    def test_deleted_team_cannot_be_reactivated_or_receive_members_but_name_can_be_reused(self):
        self.client.delete(self.url(self.first),{'confirm':True},format='json')
        self.assertEqual(self.add().status_code,404)
        self.assertEqual(self.client.put(f'/api/admin/personnel/users/{self.member.pk}/team/',{'team_id':self.first.pk},format='json').status_code,404)
        self.assertEqual(self.client.patch(self.url(),{'id':self.first.pk,'active':True},format='json').status_code,404)
        result=self.client.post(self.url(),{'name':self.first.name},format='json')
        self.assertEqual(result.status_code,201,result.data);self.assertNotEqual(result.data['id'],self.first.pk)
        self.assertEqual(self.client.post(self.url(),{'name':self.first.name},format='json').status_code,400)
    def test_account_scope_is_required_and_team_management_does_not_change_roles(self):
        reader=get_user_model().objects.create_user(username='team-reader',is_staff=True)
        AdminAccess.objects.create(user=reader,grants={'accounts':'read'})
        self.client.force_authenticate(reader)
        self.assertEqual(self.client.get(self.url()).status_code,200)
        self.assertEqual(self.add().status_code,403)
        self.assertEqual(self.client.delete(self.url(self.first),{'confirm':True},format='json').status_code,403)
        self.client.force_authenticate(self.admin);self.add()
        self.member.refresh_from_db();self.assertFalse(self.member.is_staff);self.assertFalse(self.member.is_superuser)
    def test_validation_and_inactive_team_do_not_create_memberships(self):
        for value in (None,'bad',0,-1):
            self.assertEqual(self.client.put(self.url(self.first,'members/'),{'user_id':value},format='json').status_code,400)
        self.first.active=False;self.first.save(update_fields=['active'])
        self.assertEqual(self.add().status_code,400)
        self.assertFalse(TeamMembership.objects.exists())
    def test_directory_role_data_reflects_team_changes_immediately(self):
        self.add()
        rows=self.client.get('/api/admin/users/',{'team':self.first.pk}).data['results']
        self.assertEqual(rows[0]['team'],{'id':self.first.pk,'name':self.first.name})
        self.add(team=self.second)
        self.assertEqual(self.client.get('/api/admin/users/',{'team':self.first.pk}).data['count'],1)
        self.assertEqual({t['id'] for t in self.client.get('/api/admin/users/',{'team':self.second.pk}).data['results'][0]['teams']},{self.first.pk,self.second.pk})

    def test_deleting_one_team_preserves_other_current_membership(self):
        self.add();self.add(team=self.second)
        self.assertEqual(self.client.delete(self.url(self.first),{'confirm':True},format='json').status_code,204)
        self.assertEqual(TeamMembership.objects.get(user=self.member,ended_at__isnull=True).team,self.second)
        self.assertNotIn(self.member.pk,[u['id'] for u in self.client.get('/api/admin/users/?team=none').data['results']])

    def test_candidate_exclusion_combines_with_all_directory_filters_and_pagination(self):
        from .models import Script,ScriptAssignment,AuditLog
        self.add();self.add(team=self.second)
        self.other.first_name='Candidate';self.other.last_name='Filtered';self.other.save()
        self.add(self.other,self.second)
        AuditLog.objects.create(actor=self.other,action='otp_login')
        script=Script.objects.create(title='Assigned')
        ScriptAssignment.objects.create(user=self.other,script=script)
        params={'exclude_team':self.first.pk,'team':self.second.pk,'role':'learner','active':'1','profile_status':'incomplete','script_status':'assigned','login_status':'logged_in','registered_from':'1405/01/01','registered_to':'1405/12/29','search':'Candidate Filtered','page_size':'1'}
        response=self.client.get('/api/admin/users/',params)
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data['count'],1)
        self.assertEqual(response.data['results'][0]['id'],self.other.pk)
        self.add(self.other)
        self.assertEqual(self.client.get('/api/admin/users/',params).data['count'],0)
        self.assertEqual(self.client.get('/api/admin/users/?exclude_team=bad').status_code,400)

    def test_readding_retains_history_and_prevents_duplicate_current_membership(self):
        self.add();self.add(team=self.second)
        self.client.delete(self.url(self.first,'members/'),{'user_id':self.member.pk},format='json')
        self.add();self.add()
        self.assertEqual(TeamMembership.objects.filter(user=self.member).count(),3)
        self.assertEqual(TeamMembership.objects.filter(user=self.member,ended_at__isnull=True).count(),2)
