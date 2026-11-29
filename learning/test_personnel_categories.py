from django.test import TestCase
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient
from .personnel_models import AdminAccess,PersonnelRecord

class PersonnelCategoryTests(TestCase):
    def setUp(self):
        self.admin=get_user_model().objects.create_superuser(username='category-admin',password=None)
        self.member=get_user_model().objects.create_user(username='category-member')
        self.client=APIClient();self.client.force_authenticate(self.admin)
        self.url=f'/api/admin/personnel/users/{self.member.pk}/records/'
        for kind in ['salary','payment','payslip','receipt','agreement','promissory','check','sim','phone','instagram','attendance','leave','tardiness','penalty','sale']:
            PersonnelRecord.objects.create(user=self.member,kind=kind,title='Record '+kind,occurred_at=timezone.now(),period='2026-11' if kind in ['salary','payment','payslip','receipt'] else '',reference='reference-'+kind)
    def test_each_category_is_complete_and_disjoint(self):
        expected={'payroll':{'salary','payment','payslip','receipt'},'documents':{'agreement','promissory','check'},'assets':{'sim','phone','instagram'},'attendance':{'attendance','leave','tardiness'},'penalties':{'penalty'},'sales':{'sale'}}
        for category,kinds in expected.items():
            response=self.client.get(self.url,{'category':category})
            self.assertEqual(response.status_code,200,response.data)
            self.assertEqual({r['kind'] for r in response.data['results']},kinds)
            self.assertEqual(response.data['category_counts'][category],len(kinds))
    def test_search_type_and_payroll_month_apply_before_pagination(self):
        response=self.client.get(self.url,{'category':'payroll','kind':'salary','search':'reference-salary','period':'2026-11'})
        self.assertEqual(response.data['count'],1)
        self.assertEqual(response.data['results'][0]['kind'],'salary')
        self.assertEqual(response.data['category_counts']['payroll'],4)
        self.assertEqual(response.data['payroll_periods'],['2026-11'])
        self.assertEqual(self.client.get(self.url,{'period':'2026-12'}).data['count'],0)
        self.assertEqual(self.client.get(self.url,{'category':'assets','kind':'salary'}).data['count'],0)
    def test_archive_counts_and_summary_are_scoped(self):
        record=PersonnelRecord.objects.get(user=self.member,kind='salary');record.archived_at=timezone.now();record.save()
        summary=self.client.get(self.url,{'summary':'1'})
        self.assertEqual(summary.data['results'],[]);self.assertIsNone(summary.data['next'])
        self.assertEqual(summary.data['category_counts']['payroll'],3)
        self.assertEqual(self.client.get(self.url,{'summary':'1','archived':'1'}).data['category_counts']['payroll'],4)
    def test_counts_and_categories_do_not_reveal_forbidden_records(self):
        reader=get_user_model().objects.create_user(username='category-reader',is_staff=True)
        AdminAccess.objects.create(user=reader,grants={'accounts':'read','payroll':'read'})
        self.client.force_authenticate(reader)
        response=self.client.get(self.url,{'summary':'1'})
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data['category_counts'],{'payroll':4})
        self.assertEqual(self.client.get(self.url,{'category':'documents'}).status_code,403)
        self.assertEqual(self.client.get(self.url,{'kind':'penalty'}).status_code,403)
        AdminAccess.objects.filter(user=reader).update(grants={'accounts':'read','assets':'read'})
        self.assertEqual(self.client.get(self.url,{'summary':'1'}).data['payroll_periods'],[])
        AdminAccess.objects.filter(user=reader).update(grants={'accounts':'read','payroll':'read'})
        self.assertEqual(self.client.post(self.url,{'kind':'salary','title':'No write','occurred_at':timezone.now().isoformat(),'period':'2026-11','amount':'1'},format='json').status_code,403)
    def test_invalid_filters_are_rejected(self):
        for query in ({'category':'unknown'},{'kind':'unknown'},{'period':'2026-13'},{'period':'2026-1'},{'search':'x'*201}):
            self.assertEqual(self.client.get(self.url,query).status_code,400)
    def test_next_page_retains_category_and_filters(self):
        PersonnelRecord.objects.bulk_create([PersonnelRecord(user=self.member,kind='salary',title='monthly match',occurred_at=timezone.now(),period='2026-11') for _ in range(35)])
        first=self.client.get(self.url,{'category':'payroll','search':'monthly','period':'2026-11'})
        self.assertEqual(first.data['count'],35);self.assertEqual(len(first.data['results']),30)
        self.assertIn('category=payroll',first.data['next']);self.assertIn('search=monthly',first.data['next'])
        from urllib.parse import urlsplit
        next_url=urlsplit(first.data['next']);second=self.client.get(next_url.path+'?'+next_url.query)
        self.assertEqual(len(second.data['results']),5)
        self.assertFalse({r['id'] for r in first.data['results']}&{r['id'] for r in second.data['results']})
