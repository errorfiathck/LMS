import csv,io
from django.test import TestCase
from django.contrib.auth import get_user_model
from . import test_dashboard as base
from .models import ScriptAssignment,Script,Notification,UserProfile,ScriptPenalty
from .personnel_models import SMSOutbox,AdminAccess

class MemberCSVTests(TestCase):
 setUp=base.OverviewTests.setUp
 def rows(self,**params):
  r=self.client.get('/api/admin/users/',{'export':'csv',**params});self.assertEqual(r.status_code,200,r.content[:200]);self.assertTrue(r.content.startswith(b'\xef\xbb\xbf'));return r,list(csv.reader(io.StringIO(r.content.decode('utf-8-sig'))))
 def test_export_matches_filtered_list_across_all_pages(self):
  U=get_user_model()
  for i in range(18):
   u=U.objects.create_user(username=f'+98912000{1000+i}',first_name='فرد',last_name=str(i));ScriptAssignment.objects.create(user=u,script=self.script)
  params={'profile_status':'incomplete','script_status':'assigned','search':'فرد'}
  displayed=self.client.get('/api/admin/users/',params).data;self.assertEqual(displayed['count'],18)
  r,rows=self.rows(**params,page=2,page_size=1);self.assertEqual(len(rows),19);self.assertEqual(rows[0],['نام','نام خانوادگی','شماره تماس']);self.assertEqual(len({r[2] for r in rows[1:]}),18)
  self.assertEqual(r['Cache-Control'],'private, no-store');self.assertIn('attachment',r['Content-Disposition'])
 def test_exact_persian_names_and_safe_phone_text(self):
  self.member.first_name='مریم، "آزمایشی"';self.member.last_name='احمدی\nجدید';self.member.save()
  _,rows=self.rows(script_status='assigned');self.assertEqual(len(rows),2);self.assertEqual(rows[1],[self.member.first_name,self.member.last_name,"'"+self.member.username])
 def test_formula_cells_are_neutralized(self):
  self.member.first_name='=1+1';self.member.last_name=' @SUM(1)';self.member.save()
  _,rows=self.rows(script_status='assigned');self.assertEqual(rows[1][0],"'=1+1");self.assertEqual(rows[1][1],"' @SUM(1)")
 def test_empty_export_contains_only_headers(self):
  _,rows=self.rows(search='ناموجود');self.assertEqual(len(rows),1)
 def test_permission_and_invalid_filter_validation_are_preserved(self):
  self.assertEqual(self.client.get('/api/admin/users/',{'export':'csv','profile_status':'bad'}).status_code,400)
  self.assertEqual(self.client.get('/api/admin/users/',{'export':'bad'}).status_code,400)
  self.client.force_authenticate(self.member);self.assertEqual(self.client.get('/api/admin/users/',{'export':'csv'}).status_code,403)
  u=get_user_model().objects.create_user(username='csv-report-only',is_staff=True);AdminAccess.objects.create(user=u,grants={'reports':'read'});self.client.force_authenticate(u);self.assertEqual(self.client.get('/api/admin/users/',{'export':'csv'}).status_code,403)
 def test_export_is_read_only_and_has_no_sensitive_extra_columns(self):
  before=(UserProfile.objects.count(),Notification.objects.count(),ScriptPenalty.objects.count(),SMSOutbox.objects.count())
  _,rows=self.rows(profile_status='incomplete');self.assertTrue(all(len(row)==3 for row in rows));self.assertEqual(before,(UserProfile.objects.count(),Notification.objects.count(),ScriptPenalty.objects.count(),SMSOutbox.objects.count()))
