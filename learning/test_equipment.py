import tempfile,uuid
from pathlib import Path
from datetime import date
from django.test import TestCase,override_settings,SimpleTestCase
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.exceptions import ValidationError
from .personnel_models import EquipmentItem,EquipmentDocument,PersonnelRecord,PersonnelAttachment,AdminAccess
from .iranian_dates import parse_jalali,jalali_string
from .models import AuditLog

ROOT='/api/admin/personnel/inventory/'
class IranianDateTests(SimpleTestCase):
 def test_known_civil_dates_and_leap_year(self):
  for source,expected in [('1403/01/01',date(2024,3,20)),('1404/01/01',date(2025,3,21)),('1405/01/01',date(2026,3,21)),('1403/12/30',date(2025,3,20)),('۱۴۰۵/۰۸/۱۸',date(2026,11,9))]:
   self.assertEqual(parse_jalali(source).date(),expected)
   self.assertEqual(jalali_string(parse_jalali(source)),source.translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹','0123456789')))
 def test_invalid_dates(self):
  for source in ['1404/12/30','1405/07/31','1405/13/01','1405/01/00','2026/11/09','abc']:
   with self.assertRaises(ValidationError):parse_jalali(source)
 def test_all_month_boundaries_round_trip(self):
  for year in range(1390,1421):
   for month in range(1,13):
    text=f'{year}/{month:02}/01';self.assertEqual(jalali_string(parse_jalali(text)),text)

class EquipmentTests(TestCase):
 def setUp(self):
  cache.clear();self.addCleanup(cache.clear)
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.settings=override_settings(VIDEO_ROOT=Path(self.tmp.name));self.settings.enable();self.addCleanup(self.settings.disable)
  U=get_user_model();self.admin=U.objects.create_user(username='super',is_staff=True,is_superuser=True)
  self.worker=U.objects.create_user(username='+989121234567',first_name='کارمند',last_name='اول')
  self.other=U.objects.create_user(username='+989121234568',first_name='کارمند',last_name='دوم')
  self.delegate=U.objects.create_user(username='delegate',is_staff=True)
  self.client=APIClient();self.client.force_authenticate(self.admin)
  self.item=EquipmentItem.objects.create(kind='phone',identifier='SERIAL-1',name='گوشی آزمایشی')
 def test_registered_owner_is_independent_of_recipient(self):
  response=self.create(registered_owner='مالک قانونی')
  self.assertEqual(response.status_code,201)
  item=EquipmentItem.objects.get(pk=response.data['id'])
  self.assertEqual(self.assign(item=item).status_code,200)
  detail=self.get_detail(item).data
  self.assertEqual(detail['registered_owner'],'مالک قانونی')
  self.assertEqual(detail['assignment']['person']['id'],self.worker.pk)
  url=ROOT+str(item.pk)+'/'
  self.assertEqual(self.client.patch(url,{'registered_owner':'مالک جدید'},format='json').status_code,200)
  item.refresh_from_db();self.assertEqual(item.registered_owner,'مالک جدید')
  self.assertEqual(self.client.get(ROOT,{'search':'مالک جدید'}).data['count'],1)
  self.assertEqual(self.client.patch(url,{'registered_owner':'x'*201},format='json').status_code,400)

 def test_inventory_combined_filters_and_dates(self):
  item=EquipmentItem.objects.create(kind='sim',identifier='+989121112233',provider='ایرانسل',registered_owner='مالک')
  self.assign(item=item,date='1403/01/01')
  query={'kind':'sim','provider':'ایرانسل','registered_owner':'مالک','recipient':'کارمند','date_field':'delivery','date_from':'1403/01/01','date_to':'1403/01/01','documents':'no'}
  reply=self.client.get(ROOT,query);self.assertEqual(reply.status_code,200);self.assertEqual(reply.data['count'],1)
  query['date_from']='1403/01/02';query['date_to']='1403/01/02'
  self.assertEqual(self.client.get(ROOT,query).data['count'],0)
  self.assertEqual(self.client.get(ROOT,{'owner_state':'missing'}).data['count'],0)
  for invalid in [{'ordering':'bad'},{'date_from':'1403/13/01'},{'documents':'bad'},{'date_from':'1403/02/01','date_to':'1403/01/01'}]:
   self.assertEqual(self.client.get(ROOT,invalid).status_code,400)
  EquipmentDocument.objects.create(item=item,name='test',storage_key='test',mime_type='application/pdf',size=1)
  self.assertEqual(self.client.get(ROOT,{'documents':'yes'}).data['count'],1)
  self.assertEqual(self.client.get(ROOT,{'documents':'no'}).data['count'],0)

 def create(self,kind='sim',identifier='09121234567',**extra):return self.client.post(ROOT,{'kind':kind,'identifier':identifier,**extra},format='json')
 def assign(self,user=None,date='1403/01/01',current=None,item=None):
  return self.client.post(ROOT+str((item or self.item).pk)+'/assign/',{'user_id':(user or self.worker).pk,'date_jalali':date,'current_assignment_id':current},format='json')
 def get_detail(self,item=None):return self.client.get(ROOT+str((item or self.item).pk)+'/')
 def upload(self,document,current='',item=None):
  return self.client.post(ROOT+str((item or self.item).pk)+'/documents/',{'file':document,'current_assignment_id':current},format='multipart')
 def pdf(self):return SimpleUploadedFile('undertaking.pdf',b'%PDF-1.4\n%%EOF',content_type='application/pdf')
 def read_file(self,url):
  response=self.client.get(url)
  if response.status_code==200:
   self.assertEqual(response['Cache-Control'],'private, no-store');b''.join(response.streaming_content);response.close()
  return response
 def test_personnel_search_full_name_phone_and_employment(self):
  response=self.client.get(ROOT+'people/',{'search':'کارمند اول'})
  self.assertEqual([p['id'] for p in response.data],[self.worker.pk])
  self.assertEqual(self.client.get(ROOT+'people/',{'search':'اول کارمند'}).data[0]['id'],self.worker.pk)
  self.assertEqual(self.client.get(ROOT+'people/',{'search':'۰۹۱۲۱۲۳۴۵۶۷'}).data[0]['id'],self.worker.pk)
  self.worker.is_active=False;self.worker.save(update_fields=['is_active'])
  self.assertEqual(self.client.get(ROOT+'people/',{'search':'کارمند اول'}).data,[])
  self.assertEqual(self.client.get(ROOT+'people/',{'search':'کارمند اول','include_terminated':'1'}).data[0]['id'],self.worker.pk)
 def test_create_normalizes_phone_and_rejects_duplicates(self):
  r=self.create(identifier='۰۹۱۲۱۲۳۴۵۶۷');self.assertEqual(r.status_code,201,r.data);self.assertEqual(r.data['identifier'],'+989121234567')
  self.assertEqual(self.create().status_code,400);self.assertEqual(self.create(identifier='bad').status_code,400)
  for value in ['09121234567','۰۹۱۲۱۲۳۴۵۶۷','0912']:
   self.assertEqual(self.client.get(ROOT,{'kind':'sim','search':value}).data['count'],1)
  r=self.create(kind='phone',identifier=' imei۱۲۳ ');self.assertEqual(r.data['identifier'],'IMEI123')
 def test_assignment_filters_and_search(self):
  self.assertEqual(self.assign().status_code,200)
  p=self.client.get(ROOT+'?kind=phone&status=assigned');self.assertEqual(p.data['count'],1);self.assertEqual(p.data['counts'],{'total':1,'assigned':1,'available':0})
  self.assertEqual(self.client.get(ROOT+'?kind=phone&status=available').data['count'],0)
  self.assertEqual(self.client.get(ROOT+'?kind=phone&search=اول').data['count'],1)
  self.assertEqual(self.client.get(ROOT+'?kind=phone&search=nothing').data['count'],0)
 def test_transfer_keeps_previous_agreement_and_history(self):
  r=self.assign();old=r.data['assignment']['id'];self.assertEqual(self.upload(self.pdf(),old).status_code,201)
  r=self.assign(self.other,'1403/01/02',old);self.assertEqual(r.status_code,200,r.data)
  self.assertEqual(r.data['assignment']['person']['id'],self.other.pk);self.assertEqual(len(r.data['history']),2)
  prior=next(h for h in r.data['history'] if h['id']==old);self.assertEqual(prior['ended_date_jalali'],'1403/01/02');self.assertEqual(len(prior['documents']),1)
  self.assertEqual(self.read_file(prior['documents'][0]['url']).status_code,200)
 def test_return_makes_inventory_available(self):
  r=self.assign();record=r.data['assignment']['id']
  r=self.client.post(ROOT+str(self.item.pk)+'/assign/',{'user_id':None,'date_jalali':'1403/02/01','current_assignment_id':record},format='json')
  self.assertEqual(r.status_code,200,r.data);self.assertFalse(r.data['assigned']);self.assertEqual(r.data['history'][0]['status'],'closed')
  self.assertEqual(self.assign(date='1403/01/02').status_code,400)
  self.assertEqual(self.assign(date='1403/02/02').status_code,200)
 def test_stale_state_and_backdated_transfer_rejected(self):
  r=self.assign();record=r.data['assignment']['id']
  self.assertEqual(self.assign(self.other,'1403/01/02').status_code,409)
  self.assertEqual(self.assign(self.other,'1402/12/29',record).status_code,400)
  self.assertEqual(self.assign(self.worker,'1403/01/02',record).status_code,400)
  self.assertEqual(self.assign(self.other,'1500/01/01',record).status_code,400)
 def test_upload_before_assignment_and_inactive_permissions(self):
  r=self.upload(self.pdf());self.assertEqual(r.status_code,201,r.data);self.assertEqual(len(r.data['documents']),1)
  url=r.data['documents'][0]['url'];self.assertEqual(self.read_file(url).status_code,200)
  self.client.force_authenticate(self.worker);self.assertEqual(self.client.get(ROOT).status_code,403);self.assertEqual(self.read_file(url).status_code,403)
  self.client.force_authenticate(None);self.assertIn(self.client.get(ROOT).status_code,[401,403])
 def test_delegated_read_and_write_scope_independent_of_accounts_assets(self):
  self.client.force_authenticate(self.delegate)
  self.assertEqual(self.client.get(ROOT).status_code,403)
  policy=AdminAccess.objects.create(user=self.delegate,grants={'inventory':'read'})
  self.assertEqual(self.client.get(ROOT).status_code,200);self.assertEqual(self.get_detail().status_code,200)
  self.assertEqual(self.create().status_code,403);self.assertEqual(self.assign().status_code,403);self.assertEqual(self.upload(self.pdf()).status_code,403)
  self.assertEqual(self.client.get(ROOT+'people/').status_code,200)
  self.assertEqual(self.client.get(ROOT+'people/',{'search':'09121234567'}).data[0]['id'],self.worker.pk)
  policy.grants={'inventory':'write'};policy.save()
  self.assertEqual(self.create().status_code,201);self.assertEqual(self.assign().status_code,200)
  self.assertEqual(self.client.get('/api/admin/users/').status_code,403)
 def test_only_super_admin_can_delegate_inventory_scope(self):
  self.client.force_authenticate(self.delegate)
  self.assertEqual(self.client.put(f'/api/admin/personnel/users/{self.other.pk}/access/',{'is_admin':True,'grants':{'inventory':'write'}},format='json').status_code,403)
  self.client.force_authenticate(self.admin)
  r=self.client.put(f'/api/admin/personnel/users/{self.delegate.pk}/access/',{'is_admin':True,'grants':{'inventory':'read'}},format='json');self.assertEqual(r.status_code,200,r.data)
  self.assertEqual(r.data['grants']['inventory'],'read')
 def test_super_admin_can_grant_and_revoke_inventory_only_access(self):
  access_url=f'/api/admin/personnel/users/{self.worker.pk}/access/'
  initial=self.client.get(access_url)
  self.assertIn('سیم‌کارت و گوشی',initial.data['scopes']['inventory'])
  for level in ('read','write',None):
   grants={'inventory':level} if level else {}
   self.client.force_authenticate(self.admin)
   response=self.client.put(access_url,{'is_admin':True,'grants':grants},format='json')
   self.assertEqual(response.data['grants'],grants)
   self.worker.refresh_from_db()
   self.client.force_authenticate(self.worker)
   self.assertEqual(self.client.get(ROOT+'?kind=phone').status_code,200 if level else 403)
   self.assertEqual(self.client.get(ROOT+'?kind=sim').status_code,200 if level else 403)
   response=self.client.patch(ROOT+str(self.item.pk)+'/',{'name':'Updated phone'},format='json')
   self.assertEqual(response.status_code,200 if level=='write' else 403)
   self.assertEqual(self.client.get('/api/admin/users/').status_code,403)
   self.assertEqual(self.client.put(access_url,{'is_admin':True,'grants':{'inventory':'write'}},format='json').status_code,403)
  self.item.refresh_from_db()
  self.assertEqual(self.item.name,'Updated phone')

 def test_bad_upload_and_stale_assignment_upload_have_no_files(self):
  self.assertEqual(self.upload(SimpleUploadedFile('bad.html',b'<script/>',content_type='text/html')).status_code,400)
  self.assign();self.assertEqual(self.upload(self.pdf()).status_code,409)
  self.assertEqual(EquipmentDocument.objects.count(),0);self.assertEqual(PersonnelAttachment.objects.count(),0)
  self.assertEqual([p for p in Path(self.tmp.name).rglob('*') if p.is_file()],[])
 def test_csv_import_atomic_validation_and_idempotency(self):
  def csv(text):return SimpleUploadedFile('phones.csv',text.encode('utf-8-sig'),content_type='text/csv')
  for expected in [2,0]:
   r=self.client.post(ROOT+'import/',{'kind':'phone','file':csv('serial_number,name\nABC,Phone A\nDEF,Phone B\n')},format='multipart');self.assertEqual(r.status_code,201,r.data);self.assertEqual(r.data['added'],expected)
  before=EquipmentItem.objects.count()
  for data in ['serial_number,name\nNEW,First\n,Invalid\n','serial_number,name\nNEW,First\nnew,Duplicate\n','wrong,name\nABC,Test\n']:
   r=self.client.post(ROOT+'import/',{'kind':'phone','file':csv(data)},format='multipart');self.assertEqual(r.status_code,400,r.data);self.assertEqual(EquipmentItem.objects.count(),before)
 def test_legacy_record_sync_and_phone_alias_matching(self):
  record=PersonnelRecord.objects.create(user=self.worker,kind='sim',title='Legacy SIM',reference='09129999999',occurred_at=parse_jalali('1403/01/01'))
  item=EquipmentItem.objects.get(kind='sim',identifier='09129999999')
  self.assertEqual(self.get_detail(item).data['assignment']['id'],str(record.pk))
  self.assertEqual(self.create(identifier='+989129999999').status_code,400)
  self.assertEqual(self.client.get(ROOT+'?kind=sim&status=assigned').data['count'],1)
  record.reference='+989129999999';record.save()
  self.assertEqual(EquipmentItem.objects.filter(kind='sim').count(),1)
  self.assertEqual(self.get_detail(item).data['assignment']['id'],str(record.pk))
  self.assertEqual(self.client.get(ROOT+'?kind=sim&status=assigned').data['count'],1)
 def test_private_evidence_cannot_expose_other_personnel_documents(self):
  record=PersonnelRecord.objects.create(user=self.worker,kind='contract',title='Contract',occurred_at=timezone.now())
  doc=PersonnelAttachment.objects.create(record=record,name='contract.pdf',storage_key='secret',mime_type='application/pdf',size=10)
  self.assertEqual(self.read_file(ROOT+'evidence/'+str(doc.pk)+'/').status_code,404)
 def test_archive_of_legacy_record_changes_inventory_status(self):
  self.assign();record=PersonnelRecord.objects.get(kind='phone');record.archived_at=timezone.now();record.save()
  self.assertFalse(self.get_detail().data['assigned']);self.assertEqual(self.client.get(ROOT+'?kind=phone&status=available').data['count'],1)
 def test_image_upload_content_validation_and_view(self):
  import struct,zlib
  def chunk(kind,data):return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data)&0xffffffff)
  image=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',1,1,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(b'\0\xff\0\0'))+chunk(b'IEND',b'')
  r=self.upload(SimpleUploadedFile('signed.png',image,content_type='image/png'));self.assertEqual(r.status_code,201,r.data)
  self.assertEqual(self.read_file(r.data['documents'][0]['url']).status_code,200)
  self.assertEqual(self.upload(SimpleUploadedFile('fake.png',b'\x89PNG\r\n\x1a\ninvalid',content_type='image/png')).status_code,400)
 def test_legacy_assignment_cannot_duplicate_sim_alias(self):
  PersonnelRecord.objects.create(user=self.worker,kind='sim',title='SIM',reference='09129999999',occurred_at=parse_jalali('1403/01/01'))
  r=self.client.post(f'/api/admin/personnel/users/{self.other.pk}/records/',{'kind':'sim','title':'Duplicate SIM','reference':'+989129999999','occurred_at':parse_jalali('1403/01/01').isoformat()},format='json')
  self.assertEqual(r.status_code,400,r.data)
 def test_provider_history_and_past_agreements(self):
  response=self.create(provider='ایرانسل')
  self.assertEqual(response.status_code,201,response.data)
  self.assertEqual(response.data['provider'],'ایرانسل')
  self.assertEqual(self.client.get(ROOT,{'search':'ایرانسل'}).data['count'],1)
  self.assertFalse(response.data['assigned'])
  item=EquipmentItem.objects.get(pk=response.data['id'])
  url=f'{ROOT}{item.pk}/'
  past={'user_id':self.worker.pk,'date_jalali':'1403/01/01','ended_date_jalali':'1403/01/03','details':'تحویل اولیه'}
  response=self.client.post(url+'assignments/',past,format='json')
  self.assertEqual(response.status_code,201,response.data)
  old=response.data['history'][0]['id']
  response=self.assign(self.other,'1403/01/03',item=item)
  self.assertEqual(response.status_code,200,response.data)
  current=response.data['assignment']['id']
  self.assertEqual(self.client.post(url+'assignments/',{**past,'ended_date_jalali':'1403/01/04'},format='json').status_code,400)
  response=self.client.patch(url+f'assignments/{old}/',{**past,'details':'اصلاح شد'},format='json')
  self.assertEqual(response.status_code,200,response.data)
  response=self.client.post(url+f'assignments/{old}/documents/',{'file':self.pdf()},format='multipart')
  self.assertEqual(response.status_code,201,response.data)
  self.assertEqual(response.data['assignment']['documents'],[])
  self.assertEqual(self.read_file(next(r for r in response.data['history'] if r['id']==old)['documents'][0]['url']).status_code,200)
  response=self.client.post(url+'history/',{'title':'تعویض سیم‌کارت','date_jalali':'1403/01/04'},format='json')
  self.assertEqual(response.status_code,201,response.data)
  event=response.data['events'][0]['id']
  response=self.client.patch(url+f'history/{event}/',{'title':'اصلاح عنوان','date_jalali':'1403/01/05'},format='json')
  self.assertEqual(response.data['events'][0]['title'],'اصلاح عنوان')
  self.assertEqual(self.client.get(ROOT+'recipients/',{'status':'assigned'}).data['results'][0]['id'],self.other.pk)
  self.assertEqual(self.client.get(ROOT+'recipients/',{'status':'former','search':'09121234567'}).data['results'][0]['id'],self.worker.pk)
  profile=self.client.get(ROOT+f'recipients/{self.worker.pk}/')
  self.assertEqual(profile.data['assignments'][0]['assignment']['details'],'اصلاح شد')
  self.assertEqual(profile.data['assignments'][0]['provider'],'ایرانسل')
  self.assertEqual(len(profile.data['assignments'][0]['assignment']['documents']),1)
  response=self.client.post(url+'assign/',{'user_id':None,'current_assignment_id':current,'date_jalali':'1403/01/05','details':'تحویل به انبار'},format='json')
  self.assertFalse(response.data['assigned'])
  self.assertIn('تحویل به انبار',[event['details'] for event in response.data['events']])

 def test_history_and_recipient_permissions_and_scope(self):
  sim=self.create().data['id']
  AdminAccess.objects.create(user=self.delegate,grants={'inventory':'read'})
  self.client.force_authenticate(self.delegate)
  self.assertEqual(self.client.get(ROOT+'recipients/').status_code,200)
  self.assertEqual(self.client.post(ROOT+sim+'/history/',{},format='json').status_code,403)
  self.assertEqual(self.client.post(ROOT+sim+'/assignments/',{},format='json').status_code,403)
  self.assertEqual(self.client.get(ROOT+f'recipients/{self.worker.pk}/').status_code,404)
  self.client.force_authenticate(self.worker)
  self.assertEqual(self.client.get(ROOT+'recipients/').status_code,403)


 def test_sim_removal_preserves_custody_and_evidence_and_can_be_reversed(self):
  sim=EquipmentItem.objects.get(pk=self.create(provider='ایرانسل').data['id'])
  url=f'{ROOT}{sim.pk}/'
  custody=self.assign(item=sim).data['assignment']['id']
  document=self.upload(self.pdf(),custody,sim).data['assignment']['documents'][0]['url']
  self.assertEqual(self.client.delete(url).status_code,200)
  self.assertEqual(self.client.delete(url).status_code,200)
  self.assertEqual(self.client.get(ROOT).data['counts']['total'],0)
  self.assertEqual(self.client.get(ROOT,{'removed':'1'}).data['results'][0]['assignment']['id'],custody)
  self.assertEqual(self.read_file(document).status_code,200)
  self.assertEqual(self.assign(self.other,'1403/01/02',custody,sim).status_code,409)
  self.assertEqual(self.create().status_code,400)
  self.assertEqual(self.client.delete(f'{ROOT}{self.item.pk}/').status_code,404)
  AdminAccess.objects.create(user=self.delegate,grants={'inventory':'read'})
  self.client.force_authenticate(self.delegate)
  self.assertEqual(self.client.delete(url).status_code,403)
  self.assertEqual(self.client.patch(url,{'restore':True},format='json').status_code,403)
  self.client.force_authenticate(self.admin)
  restored=self.client.patch(url,{'restore':True},format='json')
  self.assertIsNone(restored.data['removed_at'])
  self.assertEqual(restored.data['assignment']['id'],custody)
  self.assertEqual(self.client.get(ROOT).data['count'],1)
  self.assertEqual(self.client.get(ROOT,{'removed':'1'}).data['count'],0)


from django.test import TransactionTestCase
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
class EquipmentMigrationTests(TransactionTestCase):
 def test_existing_custody_and_documents_are_preserved_and_aliases_merged(self):
  old=('learning','0037_lessonimage');new=('learning','0038_equipmentitem_equipmentdocument')
  executor=MigrationExecutor(connection);executor.migrate([old])
  try:
   apps=executor.loader.project_state([old]).apps
   User=apps.get_model('auth','User');Record=apps.get_model('learning','PersonnelRecord');Doc=apps.get_model('learning','PersonnelAttachment')
   user=User.objects.create(username='migration-worker')
   first=Record.objects.create(user=user,kind='sim',title='Old custody',reference='09121112222',status='closed',occurred_at=timezone.now(),ended_at=timezone.now())
   second=Record.objects.create(user=user,kind='sim',title='Current custody',reference='+989121112222',occurred_at=timezone.now())
   doc=Doc.objects.create(record=first,name='signed.pdf',storage_key='original-private-key',mime_type='application/pdf',size=100)
   executor=MigrationExecutor(connection);executor.migrate([new]);apps=executor.loader.project_state([new]).apps
   self.assertEqual(apps.get_model('learning','EquipmentItem').objects.count(),1)
   self.assertEqual(apps.get_model('learning','PersonnelRecord').objects.get(pk=second.pk).reference,'+989121112222')
   self.assertEqual(apps.get_model('learning','PersonnelAttachment').objects.get(pk=doc.pk).storage_key,'original-private-key')
  finally:
   restore=MigrationExecutor(connection);restore.migrate(restore.loader.graph.leaf_nodes())
