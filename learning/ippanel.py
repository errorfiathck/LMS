"""IPPanel Edge API adapter. Credentials and OTPs never leave server-side code."""
import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.views.decorators.debug import sensitive_variables
from .sms_configuration import pishgam_api_key

BASE_URL='https://edge.ippanel.com/v1/api'

class SMSDeliveryError(Exception):
    def __init__(self, reason, status=None, provider_code=None, provider_message=None):
        self.reason=reason;self.status=status;self.provider_code=provider_code;self.provider_message=provider_message
        super().__init__('IPPanel SMS request failed: '+reason)

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

@sensitive_variables()
def provider_error(result, key, payload, status=None):
    meta=result.get('meta') if isinstance(result,dict) else None
    meta=meta if isinstance(meta,dict) else {}
    code=str(meta.get('message_code',''))
    code=code if re.fullmatch(r'[A-Za-z0-9_-]{1,32}',code) else None
    detail=str(meta.get('message',''))[:500].replace(key,'[redacted]')
    if isinstance(payload,dict):
        for value in (payload.get('params') or {}).values():
            if isinstance(value,(str,int)) and str(value): detail=detail.replace(str(value),'[redacted]')
    detail=re.sub(r'\+?\d{6,}', '[redacted]', detail)
    reason='insufficient_credit' if status==402 else 'http_error' if status else 'provider_rejected'
    return SMSDeliveryError(reason,status,code,detail)

@sensitive_variables()
def api_request(path, payload=None):
    if not path.startswith('/') or path.startswith('//'):
        raise ValueError('Invalid IPPanel API path')
    key=pishgam_api_key()
    body=json.dumps(payload,ensure_ascii=False).encode('utf-8') if payload is not None else None
    request=Request(BASE_URL+path,data=body,headers={'Authorization':key,'Content-Type':'application/json','Accept':'application/json'},method='POST' if body is not None else 'GET')
    try:
        with build_opener(NoRedirect()).open(request,timeout=settings.IPPANEL_TIMEOUT_SECONDS) as response:
            raw=response.read(1_048_577)
            if len(raw)>1_048_576: raise SMSDeliveryError('oversized_response')
            result=json.loads(raw)
    except HTTPError as error:
        status=error.code
        try:
            result=json.loads(error.read(65536))
        except (ValueError,UnicodeError,OSError):
            result={}
        finally:
            error.close()
        raise provider_error(result,key,payload,status) from None
    except (URLError,TimeoutError,OSError):
        raise SMSDeliveryError('network_error') from None
    except (ValueError,UnicodeError):
        raise SMSDeliveryError('invalid_response') from None
    if not isinstance(result,dict) or not isinstance(result.get('meta'),dict) or result['meta'].get('status') is not True:
        raise provider_error(result,key,payload)
    return result

@sensitive_variables('code','payload')
def send_otp(phone_number,code):
    if not re.fullmatch(r'\+989\d{9}',phone_number) or not re.fullmatch(r'\d{6}',code):
        raise ValueError('Invalid OTP recipient or code')
    sender=settings.IPPANEL_SENDER
    pattern=settings.IPPANEL_OTP_PATTERN
    variable=settings.IPPANEL_OTP_VARIABLE
    if not re.fullmatch(r'\+98\d{3,20}',sender):
        raise ImproperlyConfigured('Configure a valid IPPanel sender number.')
    if not pattern or not re.fullmatch(r'[A-Za-z0-9_-]+',variable):
        raise ImproperlyConfigured('Configure the approved IPPanel OTP pattern and variable.')
    payload={'sending_type':'pattern','from_number':sender,'code':pattern,'recipients':[phone_number],'params':{variable:code}}
    result=api_request('/send',payload)
    data=result.get('data')
    ids=data.get('message_outbox_ids') if isinstance(data,dict) else None
    if not isinstance(ids,list) or len(ids)!=1 or not ids[0]:
        raise SMSDeliveryError('missing_message_id')
    return str(ids[0])

@sensitive_variables()
def send_personnel_message(phone, message):
    """Free-text broadcasts, separate from the OTP pattern configuration."""
    if not settings.IPPANEL_SENDER:
        raise ImproperlyConfigured('IPPANEL_SENDER is required.')
    return api_request('/send', {'sending_type':'webservice','from_number':settings.IPPANEL_SENDER,'message':message,'params':{'recipients':[phone]}})
