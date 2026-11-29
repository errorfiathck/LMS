from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from . import iranhls
from .models import LibraryFile, Script, ScriptResource, ScriptAssignment, ScriptResourceProgress


class IranHlsTests(TestCase):
    def setUp(self):
        self.directory=TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.override=override_settings(IRANHLS_STATE_DIR=Path(self.directory.name))
        self.override.enable();self.addCleanup(self.override.disable)
        self.admin=get_user_model().objects.create_superuser(username='hls-admin')
        self.member=get_user_model().objects.create_user(username='hls-member')
        self.client=APIClient();self.client.force_authenticate(self.admin)
        iranhls.save('connection.json',{'cookies':[]})
        iranhls.save('catalog.json',{'folders':{'12':{'id':'12','parent':None,'name':'Course'}},'videos':{'abcdefgh':{'id':'abcdefgh','folder':'12','name':'Lesson','duration_seconds':120,'ready':True}}})

    def test_import_is_idempotent_and_uses_existing_script_entry_points(self):
        endpoint='/api/admin/iranhls/import/'
        first=self.client.post(endpoint,{'id':'abcdefgh'},format='json')
        self.assertEqual(first.status_code,201,first.data)
        second=self.client.post(endpoint,{'id':'abcdefgh'},format='json')
        self.assertEqual(first.data['id'],second.data['id'])
        self.assertEqual(LibraryFile.objects.count(),1)
        script=Script.objects.create(title='HLS path',is_published=True)
        response=self.client.post(f'/api/admin/scripts/{script.pk}/resources/',{'title':'HLS lesson','library_file_id':first.data['id']},format='json')
        self.assertEqual(response.status_code,201,response.data)
        resource=ScriptResource.objects.get(pk=response.data['id'])
        self.assertEqual(resource.source_duration_seconds,120)
        assignment=ScriptAssignment.objects.create(user=self.member,script=script)
        ScriptResourceProgress.objects.create(assignment=assignment,resource=resource,state='available')
        self.client.force_authenticate(self.member)
        row=self.client.get('/api/scripts/').data[0]['resources'][0]
        self.assertEqual(row['provider'],'iranhls')
        with patch('learning.iranhls.provider_config',return_value='configuration'):
            response=self.client.get(row['file_url'])
        self.assertContains(response,'iranhls_media/abcdefgh/lms')
        self.assertEqual(response['X-LMS-IranHLS'],'1')
        self.assertNotIn('cookies',response.content.decode())
        assignment.progress.update(state='locked')
        self.assertEqual(self.client.get(row['file_url']).status_code,403)
        self.assertEqual(self.client.get('/api/admin/iranhls/browse/').status_code,403)

    def test_website_listing_parsing_and_unknown_folder(self):
        root='<a href="/My/Courses/Topic/12">Course مجموع ساعت: 01:00:00</a>'
        video='<a href="/VideoList/Detail/abcdefgh">Lesson 00:02:00 وضعیت: آماده</a>'
        with patch.object(iranhls.Website,'get',side_effect=[root.encode(),b'',video.encode()]):
            response=self.client.get('/api/admin/iranhls/browse/')
            self.assertEqual(response.data['folders'][0]['id'],'12')
            response=self.client.get('/api/admin/iranhls/browse/',{'folder':'12'})
            self.assertEqual(response.data['videos'][0]['duration_seconds'],120)
        self.assertEqual(self.client.get('/api/admin/iranhls/browse/',{'folder':'https://other/'}).status_code,404)
        self.assertEqual(self.client.post('/api/admin/iranhls/import/',{'id':'../../outside'},format='json').status_code,400)

    def test_login_parser_keeps_only_the_actual_login_form(self):
        source='<form id="frmlogin"><input name="__RequestVerificationToken" value="first"><img id="LoginCaptcha_CaptchaImage" src="/BotDetectCaptcha.ashx?get=image"></form><form><input name="__RequestVerificationToken" value="other"></form>'
        page=iranhls.Page(source)
        self.assertEqual(page.inputs['__RequestVerificationToken'],'first')
        self.assertEqual(page.captcha,'/BotDetectCaptcha.ashx?get=image')

    def test_real_provider_cards_put_duration_before_title(self):
        markup = '<a href="/VideoList/Detail/abcdefgh"><img alt="Fallback"><div class="video-time">00:48:43</div><h5 class="card-title text-truncate" title="جذب مشتری ۲"><i></i>جذب مشتری ۲</h5><div>وضعیت: آماده</div></a>'
        parsed = iranhls.Page(markup).links[0]
        self.assertEqual(parsed['title'], 'جذب مشتری ۲')
        with patch.object(iranhls.Website,'get',return_value=markup.encode()):
            response=self.client.get('/api/admin/iranhls/browse/',{'folder':'12'})
        self.assertEqual(response.data['videos'][0]['name'],'جذب مشتری ۲')
        self.assertEqual(response.data['videos'][0]['duration_seconds'],2923)
