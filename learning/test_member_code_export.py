import csv,io
from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
class MemberCodeExportTests(TestCase):
 def setUp(self):
  U=get_user_model();self.admin=U.objects.create_superuser(username='admin',password='x');self.client=APIClient();self.client.force_login(self.admin)
  self.first=U.objects.create_user(username='09330000001',first_name='Artin',last_name='Zakeri')
  self.second=U.objects.create_user(username='09330000002',first_name='Other',is_active=False)
 def export(self,extra=''):
  return self.client.get('/api/admin/users/?export=member_codes'+extra)
 def rows(self,response):return list(csv.reader(io.StringIO(response.content.decode('utf-8-sig'))))
 def test_filtered_full_export_and_timestamp(self):
  rows=self.rows(self.export('&active=1&role=learner&page_size=1&page=2'))
  self.assertEqual(len(rows),2);self.assertEqual(rows[1][0],str(self.first.pk));self.assertEqual(rows[1][3],'Artin Zakeri');self.assertTrue(rows[1][4])
 def test_search_and_empty_result(self):
  self.assertEqual(self.rows(self.export('&search=Artin'))[1][0],str(self.first.pk))
  self.assertEqual(len(self.rows(self.export('&search=NoSuchPerson'))),1)
 def test_snapshot_and_formula_escaping(self):
  self.first.first_name='=HYPERLINK("bad")';self.first.save()
  result=self.rows(self.export('&search=Zakeri'))
  self.assertTrue(result[1][1].startswith("'="))
  self.first.first_name='Changed';self.first.save()
  self.assertNotEqual(result[1][1],self.first.first_name)
 def test_permissions(self):
  self.client.force_login(self.first);self.assertEqual(self.export().status_code,403)
 def test_legacy_contact_export_unchanged(self):
  response=self.client.get('/api/admin/users/?export=csv&search=Artin')
  self.assertEqual(self.rows(response)[0],['نام','نام خانوادگی','شماره تماس'])
