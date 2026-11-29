import csv,io,uuid
from django.test import TestCase
from django.core.cache import cache
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient
from .personnel_models import Team,TeamMembership
from .models import Script,ScriptAssignment

class EmploymentStatusTests(TestCase):
 def setUp(self):
  cache.clear();self.addCleanup(cache.clear)
  U=get_user_model();self.admin=U.objects.create_superuser(username='employment-admin',password=None)
  self.current=U.objects.create_user(username='+989123456781',first_name='Current')
  self.ended=U.objects.create_user(username='+989123456782',first_name='Ended',is_active=False)
  self.team=Team.objects.create(name='Employment team')
  script=Script.objects.create(title='Employment script')
  for u in [self.current,self.ended]:
   TeamMembership.objects.create(user=u,team=self.team,started_at=timezone.now())
   ScriptAssignment.objects.create(user=u,script=script)
  self.client=APIClient();self.client.force_authenticate(self.admin)
 def test_active_default_and_explicit_ended_all_filters(self):
  for path,params,results_key in [('/api/admin/users/',{'team':self.team.pk},'id'),('/api/admin/dashboard/teams/',{'team':self.team.pk},'id'),('/api/admin/dashboard/details/',{'section':'users'},'id'),('/api/admin/dashboard/details/',{'section':'staff','search':'Ended'},'id')]:
   with self.subTest(path=path,params=params):
    r=self.client.get(path,params);self.assertEqual(r.status_code,200)
    ids={str(x[results_key]) for x in r.data['results']};self.assertNotIn(str(self.ended.pk),ids)
    r=self.client.get(path,{**params,'active':'0'});self.assertEqual({str(x['id']) for x in r.data['results']},{str(self.ended.pk)})
    r=self.client.get(path,{**params,'active':''});self.assertIn(str(self.ended.pk),{str(x['id']) for x in r.data['results']})
    self.assertEqual(self.client.get(path,{**params,'active':'invalid'}).status_code,400)
 def test_csv_and_bulk_use_same_employment_filter(self):
  for status,expected in [('1',self.current.pk),('0',self.ended.pk)]:
   filters={'team':str(self.team.pk),'active':status}
   response=self.client.get('/api/admin/users/',filters);self.assertEqual(response.status_code,200,response.data);listing=response.data
   export=self.client.get('/api/admin/users/',{**filters,'export':'csv'})
   rows=list(csv.reader(io.StringIO(export.content.decode('utf-8-sig'))));self.assertEqual(len(rows),listing['count']+1)
   p=self.client.post('/api/admin/personnel/member-bulk/preview/',{'kind':'penalty','scope':'all','filters':filters,'request_key':str(uuid.uuid4()),'description':'Test preview only','date_jalali':'1405/08/19','amount':'1'},format='json')
   self.assertEqual(p.status_code,200,p.data);self.assertEqual([u['id'] for u in p.data['recipients']],[expected])
 def test_ended_label_does_not_erase_membership_or_assignment_history(self):
  r=self.client.get('/api/admin/dashboard/teams/',{'team':self.team.pk,'active':'0'})
  self.assertEqual(r.status_code,200,r.data)
  status=next(f['value'] for f in r.data['results'][0]['fields'] if f['label']=='وضعیت حساب')
  self.assertEqual(status,'پایان همکاری')
  self.assertTrue(TeamMembership.objects.filter(user=self.ended,ended_at__isnull=True).exists())
  self.assertTrue(ScriptAssignment.objects.filter(user=self.ended).exists())
