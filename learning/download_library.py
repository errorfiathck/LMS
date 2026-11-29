"""Lazy, HTTPS-only browsing of the configured download host."""
import hashlib
import json
from html.parser import HTMLParser
from pathlib import PurePosixPath
from urllib.parse import urlsplit,urljoin,quote,unquote,urlencode
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.error import HTTPError,URLError
import ssl
from django.conf import settings
from rest_framework.decorators import api_view,permission_classes
from .access import ScopedAdmin as IsAdminUser
from rest_framework.response import Response
from .models import LibraryFile
from .script_management import EXTENSIONS,MIME
from .resource_formats import file_metadata,preview_kind

class DownloadError(Exception): pass

def approved_url(value):
    base=urlsplit(settings.DOWNLOAD_SERVER_URL)
    target=urlsplit(value)
    if target.scheme!='https' or target.hostname!=base.hostname or target.port not in (None,443) or target.username or target.password or target.query or target.fragment:
        raise DownloadError('نشانی فایل متعلق به سرور دانلود تنظیم‌شده نیست.')
    decoded=unquote(target.path)
    probe=decoded
    for _ in range(4):
        if '\\' in probe or any(part in ('.','..') for part in probe.split('/')):raise DownloadError('مسیر پوشه معتبر نیست.')
        next_probe=unquote(probe)
        if next_probe==probe:break
        probe=next_probe
    if '\\' in decoded or any(part in ('.','..') for part in decoded.split('/')) or any(ord(c)<32 for c in decoded):
        raise DownloadError('مسیر پوشه معتبر نیست.')
    base_path=unquote(base.path).rstrip('/')+'/'
    if not decoded.startswith(base_path): raise DownloadError('مسیر خارج از پوشه کتابخانه است.')
    result='https://'+target.netloc+quote(decoded,safe='/')
    if len(result)>2048:raise DownloadError('مسیر فایل بیش از حد طولانی است.')
    return result

def path_url(path):
    if not isinstance(path,str) or path.startswith('/') or '://' in path: raise DownloadError('مسیر پوشه معتبر نیست.')
    return approved_url(settings.DOWNLOAD_SERVER_URL.rstrip('/')+'/'+quote(path,safe='/'))

class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        approved_url(newurl)
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def fetch(path,method='GET'):
    try:
        return build_opener(SafeRedirect()).open(Request(path_url(path),method=method,headers={'User-Agent':'Academy-Library/1.0','Accept':'text/html,application/json'}),timeout=12)
    except HTTPError as error:
        status=error.code;error.close()
        if status==405 and method=='HEAD':return fetch(path,'GET')
        if status in (401,403): raise DownloadError('سرور دانلود اجازه دسترسی به این مسیر را نمی‌دهد. اگر فایل با لینک مستقیم باز می‌شود، آن را با مسیر مستقیم اضافه کنید؛ برای نمایش پوشه، فهرست همان پوشه باید توسط مدیر هاست فعال شود.') from None
        if status==404: raise DownloadError('این پوشه یا فایل روی سرور دانلود پیدا نشد.') from None
        raise DownloadError('سرور دانلود در حال حاضر پاسخ معتبر نمی‌دهد.') from None
    except (URLError,ssl.SSLError,OSError) as error:
        detail=str(error).lower()
        if 'certificate' in detail: raise DownloadError('گواهی HTTPS سرور دانلود معتبر نیست یا منقضی شده است؛ گواهی باید توسط مدیر سرور اصلاح شود.') from None
        raise DownloadError('اتصال به سرور دانلود برقرار نشد؛ نشانی دامنه، DNS و وضعیت شبکه را بررسی کنید.') from None


def open_media_download(url, byte_range=None):
    """Open a private playback buffer without relying on browser CORS."""
    headers = {'Accept-Encoding': 'identity'}
    if byte_range:
        headers['Range'] = byte_range
    request = Request(approved_url(url), headers=headers)
    try:
        upstream = build_opener(SafeRedirect()).open(request, timeout=20)
    except HTTPError as error:
        if byte_range and error.code == 416:
            return error
        error.close()
        raise DownloadError('دریافت فایل از سرور دانلود انجام نشد.') from None
    except (URLError, OSError):
        raise DownloadError('اتصال به سرور دانلود برقرار نشد.') from None
    mime = upstream.headers.get_content_type()
    if upstream.status not in ((200, 206) if byte_range else (200,)) or not (
        mime.startswith(('audio/', 'video/')) or mime == 'application/octet-stream'
    ):
        upstream.close()
        raise DownloadError('سرور دانلود فایل رسانه‌ای معتبر برنگرداند.')
    return upstream

class ListingParser(HTMLParser):
    def __init__(self): super().__init__();self.links=[]
    def handle_starttag(self,tag,attrs):
        if tag=='a':
            href=dict(attrs).get('href')
            if href:self.links.append(href)

def file_kind(name):
    return file_metadata(name)[0]

def entry(path,folder):
    name=unquote(path.rstrip('/').split('/')[-1]);kind=None if folder else file_kind(name)
    return {'path':path,'name':name,'is_folder':folder,'kind':kind,'preview_kind':None if folder else preview_kind(name,file_metadata(name)[1])}

class NoIndexRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise DownloadError('نشانی فهرست خصوصی نباید تغییر مسیر دهد. تنظیمات سرور دانلود را بررسی کنید.')

def inventory_entries(path):
    """Read one directory through an optional authenticated, same-host inventory."""
    endpoint=approved_url(settings.DOWNLOAD_SERVER_INDEX_URL)
    token=settings.DOWNLOAD_SERVER_INDEX_TOKEN
    if len(token)<32 or any(ord(c)<33 or ord(c)>126 for c in token):raise DownloadError('کلید فهرست خصوصی سرور دانلود تنظیم نشده یا کوتاه است.')
    try:
        req=Request(endpoint+'?'+urlencode({'path':path}),headers={'Authorization':'Bearer '+token,'Accept':'application/json','User-Agent':'Academy-Library/1.0'})
        with build_opener(NoIndexRedirect()).open(req,timeout=12) as response:
            body=response.read(2_000_001)
        if len(body)>2_000_000:raise DownloadError('فهرست این پوشه بسیار بزرگ است؛ منابع را در زیرپوشه‌ها دسته‌بندی کنید.')
        data=json.loads(body)
        if not isinstance(data,dict) or data.get('path')!=path or not isinstance(data.get('entries'),list):raise ValueError()
        result={}
        for item in data['entries']:
            if not isinstance(item,dict):raise ValueError()
            name=item.get('name');folder=item.get('is_folder')
            if not isinstance(name,str) or not name or '/' in name or '\\' in name or name.startswith('.') or name in ('.','..') or type(folder) is not bool:raise ValueError()
            relative=path+name+('/' if folder else '')
            path_url(relative) # Keep the same canonical boundary checks as public listings.
            result[relative]=entry(relative,folder)
        return result
    except HTTPError as error:
        code=error.code;error.close()
        if code in (401,403):raise DownloadError('دسترسی به فهرست خصوصی رد شد؛ کلید دسترسی و مجوز پوشه را بررسی کنید.') from None
        if code==404:raise DownloadError('پوشه یا سرویس فهرست خصوصی پیدا نشد؛ نصب سرویس روی سرور دانلود را بررسی کنید.') from None
        raise DownloadError('فهرست خصوصی سرور دانلود پاسخ معتبر نمی‌دهد.') from None
    except (URLError,ssl.SSLError,OSError):
        raise DownloadError('اتصال امن به فهرست خصوصی سرور دانلود برقرار نشد.') from None
    except (ValueError,UnicodeError):
        raise DownloadError('ساختار پاسخ فهرست خصوصی سرور دانلود معتبر نیست.') from None

def html_entries(path):
    url=path_url(path)
    with fetch(path) as response:
        body=response.read(2_000_001)
        if len(body)>2_000_000:raise DownloadError('فهرست این پوشه بسیار بزرگ است. منابع را در زیرپوشه‌ها دسته‌بندی کنید.')
    parser=ListingParser();parser.feed(body.decode('utf-8','replace'))
    result={}
    for link in parser.links:
        try:target=approved_url(urljoin(url,link))
        except (DownloadError,ValueError):continue
        if target==url:continue
        relative=unquote(urlsplit(target).path)[len(unquote(urlsplit(settings.DOWNLOAD_SERVER_URL).path).rstrip('/')+'/'):]
        if not relative.startswith(path):continue
        remainder=relative[len(path):]
        if not remainder or '/' in remainder.rstrip('/'):continue
        if remainder.startswith('.'):continue
        result[relative]=entry(relative,relative.endswith('/'))
    if not result and not any(word in body.decode('utf-8','replace').lower() for word in ('index of','directory listing','parent directory')):
        raise DownloadError('فهرست این پوشه از سرور دریافت نشد. برای نمایش همه پوشه‌های public_html، مدیر هاست باید فهرست پوشه اصلی یا سرویس فهرست خصوصی را فعال کند. مسیر مستقیم همچنان قابل استفاده است.')
    return result

@api_view(['GET'])
@permission_classes([IsAdminUser])
def browse(request):
    path=request.query_params.get('path','')
    if path and not path.endswith('/'):return Response({'detail':'مسیر پوشه باید با / پایان یابد.'},status=400)
    try:
        path_url(path)
        source='private_index' if settings.DOWNLOAD_SERVER_INDEX_URL else 'directory_listing'
        result=inventory_entries(path) if settings.DOWNLOAD_SERVER_INDEX_URL else html_entries(path)
        keyed={item['path']:'remote/'+hashlib.sha256(path_url(item['path']).encode()).hexdigest() for item in result.values() if not item['is_folder']}
        keys=list(keyed.values());registered=set()
        for start in range(0,len(keys),500):registered.update(LibraryFile.objects.filter(storage_key__in=keys[start:start+500]).values_list('storage_key',flat=True))
        for item in result.values():item['in_library']=keyed.get(item['path']) in registered
        return Response({'path':path,'root':'public_html','source':source,'base_url':settings.DOWNLOAD_SERVER_URL,'entries':sorted(result.values(),key=lambda x:(not x['is_folder'],x['name'].casefold()))})
    except (DownloadError,ValueError) as error:return Response({'detail':str(error)},status=502)

@api_view(['POST'])
@permission_classes([IsAdminUser])
def import_file(request):
    path=request.data.get('path','')
    try:
        url=path_url(path)
        if not path or path.endswith('/'):raise DownloadError('یک فایل انتخاب کنید.')
        with fetch(path,'HEAD') as response:
            mime=response.headers.get('Content-Type','application/octet-stream').split(';')[0]
            length=response.headers.get('Content-Length','')
            size=int(length) if length.isdecimal() else 0
            if length=='0':raise DownloadError('فایل انتخاب‌شده خالی است.')
        name=unquote(path.split('/')[-1]);kind,mime=file_metadata(name,mime)
        key='remote/'+hashlib.sha256(url.encode()).hexdigest()
        item,created=LibraryFile.objects.get_or_create(storage_key=key,defaults={'name':name[:255],'kind':kind,'mime_type':mime,'file_size':max(0,size),'remote_url':url})
        if created:
            from .models import AuditLog
            AuditLog.objects.create(actor=request.user,action='library_file_imported',object_type='library_file',object_id=str(item.pk),metadata={'name':item.name})
        from .file_library import payload
        return Response(payload(item),status=201 if created else 200)
    except (DownloadError,ValueError) as error:return Response({'detail':str(error)},status=400)

@api_view(['GET'])
@permission_classes([IsAdminUser])
def preview(request):
    from django.http import HttpResponseRedirect
    path=request.query_params.get('path','')
    try:
        if not path or path.endswith('/'):raise DownloadError('یک فایل انتخاب کنید.')
        response=HttpResponseRedirect(path_url(path));response['Cache-Control']='private, no-store';return response
    except (DownloadError,ValueError) as error:return Response({'detail':str(error)},status=400)
