from decimal import Decimal
from datetime import timedelta
from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .payroll import bounds
from .models import PayrollMonth,ClockEvent,ClockIdentity
from .personnel_models import PersonnelRecord,AdminAccess,Team,TeamMembership
from .profile_models import UserProfile

class PayrollTests(TestCase):
 def setUp(self):
  self.admin=get_user_model().objects.create_superuser(username='payroll-admin')
  self.user=get_user_model().objects.create_user(username='09121112233')
  self.month,self.start,self.end=bounds('1405/08')
  get_user_model().objects.filter(pk=self.user.pk).update(date_joined=self.start-timedelta(days=1))
  self.client=APIClient();self.client.force_authenticate(self.admin)
  self.url=f'/api/admin/personnel/payroll/{self.user.pk}/?month=1405/08'
 def test_defaults_save_and_additive_penalty_idempotence(self):
  UserProfile.objects.get_or_create(user=self.user,defaults={'bank_account':'IR123'})
  response=self.client.get(self.url);self.assertEqual(response.status_code,200,response.data)
  self.assertEqual(response.data['leave_bonus'],1377500)
  self.assertEqual(response.data['base_salary'],21825550)
  PersonnelRecord.objects.create(user=self.user,kind='penalty',title='Fine',occurred_at=self.start,amount_minor=100000,status='active')
  payload={'revision':0,'ai_sales':100,'trading_sales':200,'extra_bonus':50,'additional_penalty':250,'penalty_reason':'Previous fine'}
  response=self.client.patch(self.url,payload,format='json');self.assertEqual(response.status_code,200,response.data)
  self.assertEqual(response.data['total_sales'],300)
  self.assertEqual(response.data['penalties'],'1250')
  self.assertEqual(self.client.patch(self.url,payload,format='json').status_code,409)
  self.assertEqual(PersonnelRecord.objects.filter(user=self.user,kind='penalty').count(),2)
  self.assertEqual(self.client.patch(self.url,{'revision':1,'leave_day_minutes':0},format='json').status_code,400)
 def test_team_status_and_permissions(self):
  team=Team.objects.create(name='Sales');TeamMembership.objects.create(user=self.user,team=team,started_at=self.start)
  url=f'/api/admin/personnel/payroll/?month=1405/08&team={team.pk}'
  response=self.client.get(url);self.assertEqual(response.status_code,200,response.data)
  self.assertEqual([r['id']for r in response.data['results']],[self.user.pk])
  reader=get_user_model().objects.create_user(username='pay-reader',is_staff=True)
  AdminAccess.objects.create(user=reader,grants={'payroll':'read'})
  self.client.force_authenticate(reader)
  self.assertEqual(self.client.get(self.url).status_code,200)
  self.assertEqual(self.client.patch(self.url,{'revision':0},format='json').status_code,403)
  self.client.force_authenticate(self.user);self.assertEqual(self.client.get(self.url).status_code,403)
 def test_leave_and_lateness(self):
  ClockIdentity.objects.create(source='clock',serial_number='payroll-device',enrollid=53,user=self.user)
  for index in [1,2]:
   stamp=self.start+timedelta(days=index,hours=11)
   ClockEvent.objects.create(source='clock',serial_number='payroll-device',enrollid=53,external_id=f'payroll-{index}',time=stamp,mode=8,inout=0,event=0)
  PersonnelRecord.objects.create(user=self.user,kind='leave',title='Approved',status='approved',occurred_at=self.start+timedelta(days=1,hours=10),ended_at=self.start+timedelta(days=1,hours=11),minutes=60)
  response=self.client.get(self.url);self.assertEqual(response.status_code,200,response.data)
  self.assertEqual(response.data['late_with_leave'],1)
  self.assertEqual(response.data['late_without_leave'],1)
  self.assertEqual(response.data['used_leave_minutes'],60)
  self.assertEqual(response.data['leave_bonus'],Decimal('1308625.00'))
 def test_month_boundaries_and_exclusions(self):
  for amount,status,when,archived in [(100,'active',self.start,None),(200,'active',self.end,None),(300,'pending',self.start,None),(400,'rejected',self.start,None),(500,'active',self.start,self.start)]:
   PersonnelRecord.objects.create(user=self.user,kind='penalty',title='Fine',occurred_at=when,amount_minor=amount*100,status=status,archived_at=archived)
  result=self.client.get(self.url).data
  self.assertEqual(result['penalties'],'100')
  self.assertEqual(result['preliminary_balance'],'21602950.00')
  self.assertEqual(self.client.get('/api/admin/personnel/payroll/?month=wrong').status_code,400)
 def test_month_isolation_required_reason_and_notes(self):
  self.assertEqual(self.client.patch(self.url,{'revision':0,'additional_penalty':500},format='json').status_code,400)
  result=self.client.patch(self.url,{'revision':0,'base_salary':22000000,'notes':'Optional note'},format='json')
  self.assertEqual(result.status_code,200,result.data)
  self.assertEqual(result.data['notes'],'Optional note')
  next_month=self.client.get(self.url.replace('1405/08','1405/09')).data
  self.assertEqual(next_month['base_salary'],21825550)
  self.assertEqual(next_month['notes'],'')
 def test_split_approved_leave_covers_lateness(self):
  ClockIdentity.objects.create(source='clock',serial_number='payroll-device',enrollid=53,user=self.user)
  stamp=self.start+timedelta(days=2,hours=11)
  ClockEvent.objects.create(source='clock',serial_number='payroll-device',enrollid=53,external_id='split',time=stamp,mode=8,inout=0,event=0)
  for minutes in [0,30]:
   start=stamp-timedelta(hours=1)+timedelta(minutes=minutes)
   PersonnelRecord.objects.create(user=self.user,kind='leave',title='Approved',status='approved',occurred_at=start,ended_at=start+timedelta(minutes=30),minutes=30)
  result=self.client.get(self.url).data
  self.assertEqual(result['late_with_leave'],1)
  self.assertEqual(result['late_without_leave'],0)
 def test_payroll_history_prevents_account_deletion(self):
  PayrollMonth.objects.create(user=self.user,month='1405/08')
  response=self.client.delete(f'/api/admin/users/{self.user.pk}/')
  self.assertEqual(response.status_code,409)
  self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())
 def test_terminated_personnel_and_iban(self):
  profile,_=UserProfile.objects.get_or_create(user=self.user)
  profile.bank_account='IR123456789012345678901234';profile.save()
  get_user_model().objects.filter(pk=self.user.pk).update(is_active=False)
  response=self.client.get('/api/admin/personnel/payroll/?month=1405/08&status=terminated')
  self.assertIn(self.user.pk,[r['id']for r in response.data['results']])
  self.assertEqual(self.client.get(self.url).data['iban'],profile.bank_account)
