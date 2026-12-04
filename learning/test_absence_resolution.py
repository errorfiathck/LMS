from datetime import datetime
from unittest.mock import patch
from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from .models import AttendancePolicy,AttendanceSuspension
from .personnel_models import PersonnelRecord
from .attendance_penalties import TZ
class ResolutionTests(TestCase):
 def test_preview_leave_idempotence_and_permissions(self):
  import uuid
  user=get_user_model().objects.create_user(username='absent')
  admin=get_user_model().objects.create_superuser(username='admin',password='x')
  AttendancePolicy.objects.create()
  client=APIClient();client.force_authenticate(user)
  payload={'user_id':user.pk,'day':'2026-12-01','action':'leave','request_id':str(uuid.uuid4())}
  url='/api/admin/attendance/overview/resolve/'
  self.assertEqual(client.post(url,payload,format='json').status_code,403)
  client.force_authenticate(admin)
  def roster(req,**kwargs):
   from rest_framework.response import Response
   day=req.query_params['day']
   return Response({'results':[{'id':user.pk,'status':'absent' if day in ['2026-12-01','2026-11-30','2026-11-29'] else 'present'}]})
  for day in ['2026-12-01','2026-11-30','2026-11-29']:
   PersonnelRecord.objects.create(user=user,kind='penalty',status='active',source='attendance_absence',external_id=f'{user.pk}:{day}',title='fine',amount_minor=220800000,occurred_at=datetime.fromisoformat(day+'T18:00:00').replace(tzinfo=TZ))
  with patch('learning.absence_resolution.roster_data',side_effect=roster):
   response=client.post(url,payload,format='json');self.assertEqual(response.status_code,200,response.data)
   self.assertEqual(response.data['result']['paid_minutes'],1200);self.assertEqual(response.data['result']['unpaid_minutes'],240)
   self.assertFalse(PersonnelRecord.objects.filter(kind='leave').exists())
   response=client.post(url,{**payload,'confirm':True},format='json');self.assertEqual(response.status_code,200,response.data)
   self.assertEqual(PersonnelRecord.objects.filter(kind='leave').count(),3)
   self.assertEqual(AttendanceSuspension.objects.count(),1)
   self.assertEqual(PersonnelRecord.objects.filter(kind='penalty',status='active').count(),0)
   self.assertEqual(client.post(url,{**payload,'confirm':True},format='json').status_code,200)
   self.assertEqual(PersonnelRecord.objects.filter(kind='leave').count(),3)
