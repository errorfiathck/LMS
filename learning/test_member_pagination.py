import uuid
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.db import connection
from django.utils import timezone
from rest_framework.test import APIClient
from .personnel_models import Team,TeamMembership,MemberBulkAction

class MemberPaginationTests(TestCase):
 @classmethod
 def setUpTestData(cls):
  U=get_user_model();cls.admin=U.objects.create_superuser(username='page-admin',password=None)
  U.objects.bulk_create([U(username=f'+9891000{n:05}',first_name='Synthetic',last_name=str(n),is_active=True) for n in range(517)])
  cls.team=Team.objects.create(name='Pagination team')
  TeamMembership.objects.bulk_create([TeamMembership(user=u,team=cls.team,started_at=timezone.now()) for u in U.objects.exclude(pk=cls.admin.pk)])
 def setUp(self):
  self.client=APIClient();self.client.force_authenticate(self.admin)
 def test_all_requested_sizes_filters_counts_and_next_page(self):
  for size in [12,30,50,100,500]:
   with self.subTest(size=size):
    r=self.client.get('/api/admin/users/',{'page_size':size,'team':self.team.pk})
    self.assertEqual(r.status_code,200);self.assertEqual(len(r.data['results']),size);self.assertEqual(r.data['count'],517)
    self.assertIn('page_size='+str(size),r.data['next'])
    last=self.client.get('/api/admin/users/',{'page_size':size,'team':self.team.pk,'page':(516//size)+1})
    self.assertEqual(len(last.data['results']),(516%size)+1);self.assertIsNone(last.data['next'])
  self.assertEqual(len(self.client.get('/api/admin/users/?page_size=9999').data['results']),500)
 def test_large_page_prefetches_teams_without_per_member_queries(self):
  with CaptureQueriesContext(connection) as queries:r=self.client.get('/api/admin/users/?page_size=500')
  self.assertEqual(len(r.data['results']),500);self.assertLess(len(queries),12)
 def test_overview_team_and_personnel_lists_support_500_and_validate_size(self):
  for path in ['/api/admin/dashboard/teams/','/api/admin/dashboard/details/']:
   params={'page_size':500,**({'team':self.team.pk} if path.endswith('teams/') else {'section':'staff'})}
   r=self.client.get(path,params);self.assertEqual(r.status_code,200,r.data);self.assertEqual(len(r.data['results']),500)
   self.assertEqual(r.data['pages'],2)
   for invalid in ['bad','0','501']:
    self.assertEqual(self.client.get(path,{**params,'page_size':invalid}).status_code,400)
 def test_current_page_bulk_preview_and_commit_use_same_30_member_slice(self):
  filters={'team':str(self.team.pk)}
  listing=self.client.get('/api/admin/users/',{**filters,'page_size':30,'page':2}).data['results']
  data={'kind':'sms','scope':'page','page':2,'page_size':30,'filters':filters,'request_key':str(uuid.uuid4()),'body':'Synthetic test only'}
  r=self.client.post('/api/admin/personnel/member-bulk/preview/',data,format='json')
  self.assertEqual(r.status_code,200,r.data)
  self.assertEqual([u['id'] for u in r.data['recipients']],[u['id'] for u in listing])
  result=self.client.post('/api/admin/personnel/member-bulk/commit/',{'token':r.data['token']},format='json')
  self.assertEqual(result.status_code,201,result.data);self.assertEqual(result.data['count'],30)
  replay=self.client.post('/api/admin/personnel/member-bulk/commit/',{'token':r.data['token']},format='json')
  self.assertTrue(replay.data['duplicate']);self.assertEqual(MemberBulkAction.objects.count(),1)
 def test_bulk_rejects_out_of_range_size(self):
  for size in [0,501,'bad']:
   r=self.client.post('/api/admin/personnel/member-bulk/preview/',{'kind':'sms','scope':'page','page_size':size,'filters':{},'request_key':str(uuid.uuid4()),'body':'Test'},format='json')
   self.assertEqual(r.status_code,400)
