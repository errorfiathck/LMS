"""IranHLS website-session library and isolated provider playback."""
import base64
import html
import json
import math
import os
import re
import time
import uuid
from http.cookiejar import Cookie, CookieJar
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import Request, build_opener, HTTPCookieProcessor, HTTPRedirectHandler, urlopen

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from .access import ScopedAdmin, allowed
from .models import AuditLog, LibraryFile

SITE = 'https://iranhls.com'
STREAM = 'https://stream.mrmahmoodi.com'
UID = r'[A-Za-z0-9_-]{8,100}'


class ConnectionError(Exception):
    pass


class SessionExpired(ConnectionError):
    pass


def state_dir():
    path = Path(getattr(settings, 'IRANHLS_STATE_DIR', settings.BASE_DIR / '.secrets' / 'iranhls'))
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def save(name, value):
    path = state_dir() / name
    temporary = path.with_name(uuid.uuid4().hex + '.next')
    try:
        with temporary.open('x', encoding='utf-8') as output:
            os.chmod(temporary, 0o600)
            json.dump(value, output)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def read(name):
    try:
        return json.loads((state_dir() / name).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raise SessionExpired('برای اتصال کتابخانه، وارد حساب ایرانHLS شوید.') from None


def cookie_state(jar):
    return [dict(version=c.version, name=c.name, value=c.value, port=c.port,
                 port_specified=c.port_specified, domain=c.domain, domain_specified=c.domain_specified,
                 domain_initial_dot=c.domain_initial_dot, path=c.path, path_specified=c.path_specified,
                 secure=c.secure, expires=c.expires, discard=c.discard, comment=None,
                 comment_url=None, rest={}, rfc2109=False) for c in jar]


class SiteRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme != 'https' or urlsplit(newurl).netloc != 'iranhls.com':
            raise ConnectionError('تغییر مسیر غیرمنتظره در اتصال ایرانHLS.')
        return super().redirect_request(request, fp, code, msg, headers, newurl)


class Website:
    def __init__(self, cookies=()):
        self.jar = CookieJar()
        for data in cookies:
            self.jar.set_cookie(Cookie(**data))
        self.opener = build_opener(SiteRedirect(), HTTPCookieProcessor(self.jar))

    def get(self, path, data=None):
        if not path.startswith('/') or path.startswith('//'):
            raise ConnectionError('مسیر ایرانHLS معتبر نیست.')
        request = Request(SITE + path, data=urlencode(data).encode() if data is not None else None,
                          headers={'User-Agent':'Mozilla/5.0', 'Referer':SITE + '/My/Courses'})
        try:
            with self.opener.open(request, timeout=20) as response:
                content = response.read(4_000_001)
                if len(content) > 4_000_000:
                    raise ConnectionError('پاسخ ایرانHLS بیش از حد بزرگ است.')
                if path.startswith('/My/') and '/home/login' in response.url.lower():
                    raise SessionExpired('نشست ایرانHLS پایان یافته است؛ دوباره متصل شوید.')
                return content
        except (HTTPError, URLError, OSError):
            raise ConnectionError('اتصال به ایرانHLS برقرار نشد. دوباره تلاش کنید.') from None


class Page(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.links = []
        self.inputs = {}
        self.captcha = ''
        self.login = False
        self.anchor = None
        self.feed(source)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == 'form':
            self.login = attrs.get('id') == 'frmlogin'
        if self.login and tag == 'input' and attrs.get('name'):
            self.inputs[attrs['name']] = attrs.get('value', '')
        if self.login and tag == 'img' and attrs.get('id') == 'LoginCaptcha_CaptchaImage':
            self.captcha = attrs.get('src', '')
        if tag == 'a' and attrs.get('href'):
            self.anchor = {'href':attrs['href'], 'text':'', 'title':attrs.get('title', '')}
        if self.anchor is not None:
            if tag in ('h3','h4','h5') and 'card-title' in attrs.get('class','').split():
                self.anchor['title'] = attrs.get('title') or attrs.get('data-tooltip') or self.anchor['title']
            elif tag == 'img' and not self.anchor['title']:
                self.anchor['title'] = attrs.get('alt', '')

    def handle_endtag(self, tag):
        if tag == 'form':
            self.login = False
        if tag == 'a' and self.anchor is not None:
            self.links.append(self.anchor)
            self.anchor = None

    def handle_data(self, data):
        if self.anchor is not None:
            self.anchor['text'] += data + ' '


def website():
    return Website(read('connection.json')['cookies'])


def failure(error):
    return Response({'detail':str(error), 'reconnect':isinstance(error, SessionExpired)}, status=409 if isinstance(error, SessionExpired) else 502)


@api_view(['GET', 'POST'])
@permission_classes([ScopedAdmin])
def connection(request):
    if request.method == 'GET':
        return Response({'connected':(state_dir() / 'connection.json').is_file(),
                         'can_connect':allowed(request.user, 'training', True)}, headers={'Cache-Control':'private, no-store'})
    try:
        if request.data.get('action') == 'challenge':
            client = Website()
            page = Page(client.get('/Home/Login').decode('utf-8-sig'))
            if not page.captcha.startswith('/BotDetectCaptcha.ashx?') or not page.inputs.get('__RequestVerificationToken'):
                raise ConnectionError('ساختار صفحه ورود ایرانHLS تغییر کرده است.')
            image = client.get(page.captcha)
            challenge = uuid.uuid4().hex
            save('challenge-' + challenge + '.json', {'owner':request.user.pk, 'created':time.time(),
                 'cookies':cookie_state(client.jar), 'fields':page.inputs})
            return Response({'challenge':challenge, 'image':'data:image/jpeg;base64,' + base64.b64encode(image).decode()})
        challenge = str(request.data.get('challenge', ''))
        if not re.fullmatch(r'[a-f0-9]{32}', challenge):
            return Response({'detail':'کد اتصال معتبر نیست.'}, status=400)
        state = read('challenge-' + challenge + '.json')
        if state['owner'] != request.user.pk or time.time() - state['created'] > 600:
            raise SessionExpired('تصویر امنیتی منقضی شده است. تصویر تازه دریافت کنید.')
        username = str(request.data.get('username', ''))
        password = str(request.data.get('password', ''))
        captcha = str(request.data.get('captcha', ''))
        if not re.fullmatch(r'09[0-9]{9}', username) or not 1 <= len(password) <= 200 or not 1 <= len(captcha) <= 30:
            return Response({'detail':'شماره همراه، رمز و متن تصویر را وارد کنید.'}, status=400)
        client = Website(state['cookies'])
        fields = {**state['fields'], 'UserName':username, 'Password':password,
                  'LoginCaptchaCode':captcha, 'RememberMe':'true'}
        client.get('/Home/Login?ReturnUrl=%2FMy%2FCourses', fields)
        page = client.get('/My/Courses').decode('utf-8-sig')
        if not any(re.fullmatch(r'/My/Courses/Topic/[0-9]+', link['href']) for link in Page(page).links) and 'frmlogin' in page:
            raise SessionExpired('ورود تأیید نشد؛ اطلاعات و تصویر امنیتی را بررسی کنید.')
        save('connection.json', {'cookies':cookie_state(client.jar)})
        save('catalog.json', {'folders':{}, 'videos':{}})
        (state_dir() / ('challenge-' + challenge + '.json')).unlink(missing_ok=True)
        return Response({'connected':True})
    except ConnectionError as error:
        return failure(error)


def clean_title(text):
    text = re.split(r'مجموع ساعت|\d{1,3}:\d{2}:\d{2}', text)[0]
    return ' '.join(text.split()).strip(' O\ue022')[:250]


def folder_links(source, parent=None):
    result = []
    for link in Page(source).links:
        match = re.fullmatch(r'/My/(?:Courses/Topic|List)/([0-9]+)', link['href'])
        if match:
            result.append({'id':match[1], 'name':clean_title(link['text']), 'parent':parent})
    return result


@api_view(['GET'])
@permission_classes([ScopedAdmin])
def browse(request):
    try:
        client = website()
        try:
            catalog = read('catalog.json')
        except SessionExpired:
            catalog = {'folders':{}, 'videos':{}}
        folder = request.query_params.get('folder', '')
        if folder:
            if folder not in catalog['folders'] or not folder.isdecimal():
                return Response({'detail':'ابتدا پوشه را از فهرست انتخاب کنید.'}, status=404)
            folders = folder_links(client.get('/My/Courses/Topic/Data/' + folder).decode('utf-8-sig'), folder)
            page = Page(client.get('/My/List/Data/' + folder).decode('utf-8-sig'))
        else:
            folders = folder_links(client.get('/My/Courses').decode('utf-8-sig'))
            page = Page('')
        videos = []
        for link in page.links:
            match = re.fullmatch('/VideoList/Detail/(' + UID + ')', link['href'])
            if not match:
                continue
            duration = re.search(r'(\d{1,3}):(\d{2}):(\d{2})', link['text'])
            seconds = sum(int(value) * weight for value, weight in zip(duration.groups(), (3600,60,1))) if duration else 0
            video = {'id':match[1], 'name':(' '.join(link['title'].split()) or clean_title(link['text']) or match[1])[:250], 'folder':folder,
                     'duration_seconds':seconds, 'ready':'آماده' in link['text'] and seconds > 0}
            videos.append(video)
            catalog['videos'][video['id']] = video
        for row in folders:
            catalog['folders'][row['id']] = row
        save('catalog.json', catalog)
        imported = set(LibraryFile.objects.filter(storage_key__startswith='iranhls/').values_list('storage_key',flat=True))
        return Response({'folders':folders, 'videos':[{**row,'in_library':'iranhls/' + row['id'] in imported} for row in videos]}, headers={'Cache-Control':'private, no-store'})
    except ConnectionError as error:
        return failure(error)


@api_view(['POST'])
@permission_classes([ScopedAdmin])
@transaction.atomic
def import_video(request):
    try:
        identifier = str(request.data.get('id', ''))
        catalog = read('catalog.json')
        video = catalog['videos'].get(identifier)
        if not video or not video['ready'] or not re.fullmatch(UID, identifier):
            return Response({'detail':'یک ویدیوی آماده از فهرست انتخاب کنید.'}, status=400)
        folders = []
        folder = video['folder']
        seen = set()
        while folder and folder not in seen:
            seen.add(folder)
            node = catalog['folders'][folder]
            folders.insert(0,node['name'])
            folder = node['parent']
        item, created = LibraryFile.objects.get_or_create(storage_key='iranhls/' + identifier, defaults={
            'name':video['name'] + '.mp4', 'kind':'video', 'mime_type':'video/mp4', 'file_size':0,
            'duration_seconds':video['duration_seconds'], 'folder_path':'IranHLS/' + '/'.join(folders),
            'remote_url':STREAM + '/Video/Embed/' + identifier})
        if created:
            AuditLog.objects.create(actor=request.user,action='iranhls_video_imported',object_type='library_file',object_id=str(item.pk),metadata={'video_id':identifier})
        from .file_library import payload
        return Response(payload(item), status=201 if created else 200)
    except ConnectionError as error:
        return failure(error)


def is_asset(asset):
    return bool(asset and re.fullmatch('iranhls/' + UID, asset.storage_key))


def provider_config(identifier):
    from django.core.cache import cache
    key = 'iranhls-player:' + identifier
    cached = cache.get(key)
    if cached:
        return cached
    try:
        with urlopen(STREAM + '/Video/Embed/' + identifier, timeout=15) as response:
            source = response.read(200_000).decode('utf-8-sig')
        for value in re.findall(r'"([A-Za-z0-9+/=]{200,})"', source):
            try:
                data = json.loads(base64.b64decode(value))
            except (ValueError, UnicodeError):
                continue
            if data.get('ID') == identifier and data.get('dialDomain', '').rstrip('/') == STREAM:
                cache.set(key, value, 30)
                return value
    except (HTTPError, URLError, OSError):
        pass
    raise ConnectionError('اطلاعات پخش از ایرانHLS دریافت نشد. دوباره تلاش کنید.')


def player_frame(asset):
    identifier = asset.storage_key.split('/',1)[1]
    assert re.fullmatch(UID, identifier)
    try:
        configuration = provider_config(identifier)
    except ConnectionError as error:
        return HttpResponse(html.escape(str(error)), status=502, content_type='text/plain; charset=utf-8')
    bridge = '''
const code = CODE;
let player;
function post(event) {
 if (!player) return;
 const video=document.querySelector('video');
 parent.postMessage({iranhls:true,event,position:player.api.get.CurrentTime(),duration:Number(player.api.get.Duration),rate:video?.playbackRate||1,readyState:video?.readyState||0,paused:video?.paused??true,seeking:video?.seeking??false}, '*');
}
const poll=setInterval(()=>{
 const candidate=window.Vid?.libraryMedias?.getByHash(code);
 if (!candidate?.api?.get?.CurrentTime) return;
 player=candidate;clearInterval(poll);
 player.api.events.OnPlay(()=>post('play'));
 player.api.events.OnPause(()=>post('pause'));
 player.api.events.OnTimeupdate(()=>post('timeupdate'));
 player.api.events.OnEnded(()=>post('ended'));
 const video=document.querySelector('video');
 for(const event of ['waiting','playing','seeking','seeked','ratechange','error'])video?.addEventListener(event,()=>post(event));
 post('ready');
},300);
addEventListener('message',event=>{
 if(event.source!==parent||!event.data?.iranhls||!player)return;
 if(event.data.action==='seek')player.api.actions.Seek(Math.max(0,Number(event.data.position)||0));
 if(event.data.action==='pause')player.api.actions.Pause();
 if(event.data.action==='play')player.api.actions.Play();
});
'''.replace('CODE',json.dumps(identifier))
    setup = 'window.Vid={assetUrl:' + json.dumps(STREAM + '/Content/css/') + '};window[' + json.dumps('iranhls_media/' + identifier + '/lms') + ']=' + json.dumps(configuration) + ';'
    body = '<!doctype html><html><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{margin:0;background:#111}</style><body><div class="iranhls_media_lms"></div><script>' + setup + '</script><script src="' + STREAM + '/Content/js/irs-video.js?v=2.3.5iOS"></script><script>' + bridge + '</script></body></html>'

    response = HttpResponse(body,content_type='text/html; charset=utf-8')
    response['Cache-Control'] = 'private, no-store'
    response['X-LMS-IranHLS'] = '1'
    response['Content-Security-Policy'] = "default-src 'none'; script-src 'unsafe-inline' https://stream.mrmahmoodi.com; style-src 'unsafe-inline' https://stream.mrmahmoodi.com; img-src data: blob: https://stream.mrmahmoodi.com; media-src blob: https://stream.mrmahmoodi.com; connect-src https://stream.mrmahmoodi.com; font-src data: https://stream.mrmahmoodi.com; worker-src blob:; frame-src https://stream.mrmahmoodi.com; frame-ancestors 'self'; sandbox allow-scripts"
    return response
