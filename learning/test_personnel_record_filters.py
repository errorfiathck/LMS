from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .personnel_models import PersonnelRecord
from .iranian_dates import parse_jalali
from datetime import timedelta
class PenaltyFilterTests(TestCase):
 def test_month_dates_status_sources_totals_and_pagination(self):
  admin=get_user_model().objects.create_superuser(username='penalty-filter-admin');user=get_user_model().objects.create_user(username='penalty-filter-user')
  start=parse_jalali('1405/09/01').replace(hour=0)
  for i in range(35):PersonnelRecord.objects.create(user=user,kind='penalty',title='Fine',occurred_at=start+timedelta(minutes=i),amount_minor=10000,status='active',source='learning_penalty')
  PersonnelRecord.objects.create(user=user,kind='penalty',title='Manual',occurred_at=start+timedelta(days=1),amount_minor=20000,status='closed',source='')
  PersonnelRecord.objects.create(user=user,kind='penalty',title='Previous',occurred_at=start-timedelta(seconds=1),amount_minor=30000,status='active')
  client=APIClient();client.force_authenticate(admin);url=f'/api/admin/personnel/users/{user.pk}/records/?category=penalties'
  response=client.get(url+'&jalali_month=1405/09');self.assertEqual(response.status_code,200,response.data);self.assertEqual(response.data['count'],36);self.assertEqual(len(response.data['results']),30);self.assertEqual(response.data['filtered_total_rials'],'37000')
  self.assertEqual(client.get(url+'&date_from=1405/09/02&date_to=1405/09/02').data['count'],1)
  self.assertEqual(client.get(url+'&jalali_month=1405/09&record_source=manual').data['count'],1)
  self.assertEqual(client.get(url+'&jalali_month=1405/09&record_status=active&record_source=automatic').data['count'],35)
  for query in ['date_from=1405/09/04&date_to=1405/09/01','jalali_month=bad','record_status=bad','record_source=bad','jalali_month=1405/09&date_from=1405/09/01']:
   self.assertEqual(client.get(url+'&'+query).status_code,400)
  client.force_authenticate(user);self.assertEqual(client.get(url).status_code,403)
