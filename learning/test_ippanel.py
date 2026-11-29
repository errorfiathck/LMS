import json
from io import BytesIO
from unittest.mock import patch,MagicMock
from urllib.error import HTTPError,URLError
from django.test import SimpleTestCase,override_settings
from .ippanel import api_request,send_otp,SMSDeliveryError,NoRedirect

@override_settings(PISHGAM_SMS_API_KEY='test-credential-not-real',IPPANEL_TIMEOUT_SECONDS=10,IPPANEL_SENDER='+983000505',IPPANEL_OTP_PATTERN='test-approved-pattern',IPPANEL_OTP_VARIABLE='code')
class IPPanelAdapterTests(SimpleTestCase):
    def response(self,result):
        response=MagicMock();response.__enter__.return_value=response
        response.read.return_value=json.dumps(result).encode()
        return response
    @patch('learning.ippanel.build_opener')
    def test_pattern_sms_request_matches_documented_api_and_preserves_leading_zeroes(self,opener):
        opener.return_value.open.return_value=self.response({'meta':{'status':True},'data':{'message_outbox_ids':[123]}})
        self.assertEqual(send_otp('+989334754367','001234'),'123')
        request=opener.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url,'https://edge.ippanel.com/v1/api/send')
        self.assertEqual(request.get_header('Authorization'),'test-credential-not-real')
        self.assertEqual(json.loads(request.data),{'sending_type':'pattern','from_number':'+983000505','code':'test-approved-pattern','recipients':['+989334754367'],'params':{'code':'001234'}})
        self.assertEqual(opener.return_value.open.call_args.kwargs['timeout'],10)
        self.assertEqual(opener.return_value.open.call_count,1)
    @patch('learning.ippanel.build_opener')
    def test_rejections_and_missing_ids_fail_closed(self,opener):
        for result in ({'meta':{'status':False},'data':None},{'meta':{'status':True},'data':{}},{'meta':{'status':True},'data':{'message_outbox_ids':[]}}):
            opener.return_value.open.return_value=self.response(result)
            with self.assertRaises(SMSDeliveryError): send_otp('+989334754367','123456')
    @patch('learning.ippanel.build_opener')
    def test_network_error_and_http_errors_are_sanitized_and_not_retried(self,opener):
        for error in (URLError('private error'),TimeoutError('private error'),HTTPError('https://edge.ippanel.com',401,'private error',{},BytesIO(b'private body'))):
            opener.reset_mock();opener.return_value.open.side_effect=error
            with self.assertRaises(SMSDeliveryError) as result: send_otp('+989334754367','123456')
            self.assertNotIn('private',str(result.exception));self.assertEqual(opener.return_value.open.call_count,1)
    @patch('learning.ippanel.build_opener')
    def test_bad_json_and_oversized_response(self,opener):
        response=MagicMock();response.__enter__.return_value=response;opener.return_value.open.return_value=response
        for raw in (b'not JSON',b'X'*1_048_577):
            response.read.return_value=raw
            with self.assertRaises(SMSDeliveryError): api_request('/patterns')
    def test_invalid_input_and_configuration_do_not_send(self):
        from django.core.exceptions import ImproperlyConfigured
        with patch('learning.ippanel.api_request') as request:
            for phone,code in (('09334754367','123456'),('+989334754367','7'),('+989334754367','123abc')):
                with self.assertRaises(ValueError): send_otp(phone,code)
            with override_settings(IPPANEL_OTP_PATTERN=''):
                with self.assertRaises(ImproperlyConfigured): send_otp('+989334754367','123456')
            request.assert_not_called()
    def test_redirect_does_not_forward_credentials(self):
        self.assertIsNone(NoRedirect().redirect_request(None,None,302,'',{},'https://elsewhere.invalid'))
    @patch('learning.ippanel.build_opener')
    def test_insufficient_credit_keeps_safe_provider_diagnostic_and_never_retries(self,opener):
        payload={'meta':{'status':False,'message_code':'400-1','message':'موجودی حساب شما کافی نیست'}}
        opener.return_value.open.side_effect=HTTPError('https://edge.ippanel.com',402,'Payment required',{},BytesIO(json.dumps(payload).encode()))
        with self.assertRaises(SMSDeliveryError) as result: send_otp('+989334754367','123456')
        self.assertEqual(result.exception.reason,'insufficient_credit')
        self.assertEqual(result.exception.provider_code,'400-1')
        self.assertEqual(result.exception.status,402)
        self.assertEqual(opener.return_value.open.call_count,1)
    @patch('learning.ippanel.build_opener')
    def test_provider_error_detail_redacts_credentials_and_code(self,opener):
        payload={'meta':{'status':False,'message_code':'400-2','message':'bad test-credential-not-real 123456 +989334754367'}}
        opener.return_value.open.side_effect=HTTPError('https://edge.ippanel.com',422,'Invalid',{},BytesIO(json.dumps(payload).encode()))
        with self.assertRaises(SMSDeliveryError) as result: send_otp('+989334754367','123456')
        for value in ('test-credential-not-real','123456','989334754367'):
            self.assertNotIn(value,result.exception.provider_message)
