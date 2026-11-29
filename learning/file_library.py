"""Private server library: uploads and previews require an administrator session."""
from pathlib import Path
from urllib.parse import urlsplit,unquote
from django.conf import settings
from django.db import transaction
from django.db.models import OuterRef,Subquery,Count,IntegerField
from django.db.models.functions import Coalesce
from django.http import FileResponse, StreamingHttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, permission_classes
from .access import ScopedAdmin as IsAdminUser
from rest_framework.response import Response
from .models import LibraryFile, LibraryFolder, AuditLog, ScriptResource
from .script_management import ResourceInput, EXTENSIONS
from .resource_formats import file_metadata, preview_kind
from django.utils.http import content_disposition_header
from .uploads import store_private_upload

def source_metadata(item):
    if item.storage_key.startswith("iranhls/"):
        return {"source_folder":item.folder_path,"source_folder_name":item.folder_path.rsplit("/",1)[-1],"source_path":item.folder_path,"source_host":"iranhls.com"}
    if not item.remote_url:
        return {'source_folder':item.folder_path or None,'source_folder_name':item.folder_path.rsplit('/',1)[-1] if item.folder_path else None,'source_path':None,'source_host':None}
    # Derive from the stored URL, not today's server configuration, so older
    # imports retain their original folder even if the configured base changes.
    try:
        parsed=urlsplit(item.remote_url)
        path=unquote(parsed.path).lstrip('/')
        parent=path.rsplit('/',1)[0] if '/' in path else ''
        folder='public_html'+('/'+parent if parent else '')
        return {'source_folder':folder,'source_folder_name':parent.rsplit('/',1)[-1] if parent else 'public_html',
                'source_path':'public_html/'+path,'source_host':parsed.hostname}
    except ValueError:
        return {'source_folder':None,'source_folder_name':None,'source_path':None,'source_host':None}

def payload(item):
    return {**source_metadata(item),'id':str(item.pk),'name':item.name,'kind':item.kind,'file_size':item.file_size,
            'mime_type':item.mime_type,'preview_kind':'iranhls' if item.storage_key.startswith('iranhls/') else preview_kind(item.name,item.mime_type),'preview_url':f'/api/admin/files/{item.pk}/content/?preview=1','duration_seconds':item.duration_seconds,'source':'download' if item.remote_url else 'local','usage_count':item.reference_count if hasattr(item,'reference_count') else ScriptResource.all_objects.filter(storage_key=item.storage_key).count(),'created_at':item.created_at.isoformat(),'url':f'/api/admin/files/{item.pk}/content/'}

@api_view(['GET','POST'])
@permission_classes([IsAdminUser])
def library(request):
    if request.method=='GET':
        references=ScriptResource.all_objects.filter(storage_key=OuterRef('storage_key')).order_by().values('storage_key').annotate(total=Count('pk')).values('total')
        items=LibraryFile.objects.annotate(reference_count=Coalesce(Subquery(references,output_field=IntegerField()),0))
        kind=request.query_params.get('kind')
        if kind: items=items.filter(kind=kind)
        search=request.query_params.get('search','').strip()
        if search: items=items.filter(name__icontains=search)
        return Response([payload(item) for item in items])
    if len(request.FILES.getlist('file'))>1:return Response({'detail':'هر فایل باید در یک درخواست مستقل ارسال شود؛ بارگذاری گروهی پنل این کار را خودکار انجام می‌دهد.'},status=400)
    upload=request.FILES.get('file')
    if not upload: return Response({'detail':'فایل را انتخاب کنید.'},status=400)
    folder=clean_folder(request.data.get('folder_path',''))
    detected,mime=file_metadata(upload.name,upload.content_type or '')
    kind=request.data.get('kind','auto')
    if kind=='auto':kind=detected
    if kind not in ('video','audio','image','document','other'):
        return Response({'detail':'دسته‌بندی فایل معتبر نیست.'},status=400)
    if not 0<upload.size<=1_000_000_000:
        return Response({'detail':'حجم فایل باید بیشتر از صفر و حداکثر ۱۰۰۰ مگابایت باشد.'},status=400)
    extension=Path(upload.name).suffix.lower()
    # Keep integrity checks for formats we recognize; unfamiliar formats are
    # accepted as private files rather than rejected by an extension allowlist.
    if extension in EXTENSIONS.get(kind,set()):
        validator=ResourceInput(data={'title':'Library upload','kind':kind,'estimated_seconds':1,'file':upload},context={'library_upload':True})
        validator.is_valid(raise_exception=True)
        extension,mime=validator.upload_extension,validator.upload_mime
    import re
    if not re.fullmatch(r'\.[a-z0-9]{1,20}',extension):extension=''
    key,path=store_private_upload(upload,category='library',extension=extension)
    try:
        ensure_folder(folder)
        item=LibraryFile.objects.create(folder_path=folder,name=Path(upload.name).name[:255],kind=kind,storage_key=key,mime_type=mime,file_size=upload.size)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    AuditLog.objects.create(actor=request.user,action='library_file_uploaded',object_type='library_file',object_id=str(item.pk),metadata={'name':item.name,'kind':item.kind,'file_size':item.file_size})
    return Response(payload(item),status=201)

@api_view(['GET'])
@permission_classes([IsAdminUser])
def content(request,file_id):
    item=get_object_or_404(LibraryFile,pk=file_id)
    from .iranhls import is_asset, player_frame
    if is_asset(item):return player_frame(item)
    if item.remote_url:
        from .download_library import approved_url,DownloadError
        try:
            response=HttpResponseRedirect(approved_url(item.remote_url));response['Cache-Control']='private, no-store';return response
        except (DownloadError,ValueError): return Response({'detail':'نشانی سرور دانلود معتبر نیست.'},status=502)
    root=Path(settings.VIDEO_ROOT).resolve();path=(root/item.storage_key).resolve()
    if root not in path.parents or not path.is_file(): return Response(status=404)
    mode=preview_kind(item.name,item.mime_type)
    inline=request.query_params.get('download')!='1' and (mode in ('video','audio','image','pdf') or request.query_params.get('preview')=='1' and mode=='text')
    mime='text/plain; charset=utf-8' if inline and mode=='text' else item.mime_type if inline else 'application/octet-stream'
    size=path.stat().st_size
    header=request.headers.get('Range','')
    if header:
        import re
        match=re.fullmatch(r'bytes=(\d*)-(\d*)',header)
        if not match or not any(match.groups()): return Response(status=416,headers={'Content-Range':f'bytes */{size}'})
        start=int(match[1]) if match[1] else max(0,size-int(match[2]))
        end=min(int(match[2]),size-1) if match[1] and match[2] else size-1
        if start>end or start>=size: return Response(status=416,headers={'Content-Range':f'bytes */{size}'})
        def chunks():
            with path.open('rb') as source:
                source.seek(start);remaining=end-start+1
                while remaining:
                    chunk=source.read(min(65536,remaining))
                    if not chunk: break
                    remaining-=len(chunk);yield chunk
        response=StreamingHttpResponse(chunks(),status=206,content_type=mime)
        response['Content-Range']=f'bytes {start}-{end}/{size}';response['Content-Length']=end-start+1
    else:
        response=FileResponse(path.open('rb'),content_type=mime,filename=item.name,as_attachment=not inline)
    response['Content-Disposition']=content_disposition_header(not inline,item.name)
    response['Accept-Ranges']='bytes';response['Cache-Control']='private, no-store';response['X-Frame-Options']='SAMEORIGIN'
    response['X-Content-Type-Options']='nosniff';response['Content-Security-Policy']='sandbox'
    return response


@api_view(['DELETE'])
@permission_classes([IsAdminUser])
@transaction.atomic
def delete_file(request,file_id):
    item=get_object_or_404(LibraryFile.objects.select_for_update(),pk=file_id)
    if request.data.get('confirm') is not True:
        return Response({'detail':'حذف دائمی فایل را تأیید کنید.'},status=400)
    if ScriptResource.all_objects.filter(storage_key=item.storage_key).exists():
        return Response({'detail':'این فایل در یک اسکریپت استفاده می‌شود. ابتدا مرحله مربوط را حذف یا فایل آن را جایگزین کنید.'},status=409)
    if not item.remote_url:
        root=Path(settings.VIDEO_ROOT).resolve();path=(root/item.storage_key).resolve()
        if root not in path.parents:
            return Response({'detail':'مسیر فایل معتبر نیست.'},status=400)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            return Response({'detail':'حذف فایل از سرور انجام نشد. دسترسی پوشه را بررسی و دوباره تلاش کنید.'},status=503)
    AuditLog.objects.create(actor=request.user,action='library_file_deleted',object_type='library_file',object_id=str(item.pk),metadata={'name':item.name})
    item.delete()
    return Response(status=204)


@api_view(['POST'])
@permission_classes([IsAdminUser])
def duration_metadata(request,file_id):
    from .media_duration import automatic_seconds, DurationError
    item=get_object_or_404(LibraryFile,pk=file_id)
    try:
        seconds=automatic_seconds(item,refresh=True)
    except DurationError:
        return Response({'detail':'مدت منبع قابل خواندن نیست. فایل و اتصال سرور را بررسی و دوباره تلاش کنید.'},status=422)
    return Response({'duration_seconds':item.duration_seconds,'estimated_seconds':seconds,'minimum_seconds':item.duration_seconds*.8 if item.duration_seconds is not None else (seconds*80+99)//100})


def clean_folder(value):
    from rest_framework.exceptions import ValidationError
    if not isinstance(value,str) or len(value)>500 or '\\' in value or any(ord(c)<32 for c in value):raise ValidationError('مسیر پوشه معتبر نیست.')
    value=value.strip().strip('/')
    if value and any(not part.strip() or part.startswith('.') or len(part)>100 for part in value.split('/')):raise ValidationError('نام پوشه معتبر نیست.')
    return value

def ensure_folder(path):
    parts=path.split('/') if path else []
    for i in range(1,len(parts)+1):LibraryFolder.objects.get_or_create(path='/'.join(parts[:i]))

@api_view(['GET','POST','PATCH','DELETE'])
@permission_classes([IsAdminUser])
def folders(request):
    if request.method=='GET':return Response(list(LibraryFolder.objects.order_by('path').values_list('path',flat=True)))
    from rest_framework.exceptions import ValidationError
    with transaction.atomic():
        # Serialize folder mutations with uploads and moves through a database write lock.
        path=clean_folder(request.data.get('path',''))
        if not path:raise ValidationError('پوشه اصلی قابل تغییر نیست.')
        if request.method=='POST':ensure_folder(path)
        else:
            get_object_or_404(LibraryFolder.objects.select_for_update(),path=path)
            children=LibraryFolder.objects.filter(path__startswith=path+'/')
            files=LibraryFile.objects.filter(folder_path=path)|LibraryFile.objects.filter(folder_path__startswith=path+'/')
            if request.method=='DELETE':
                if files.exists() or children.exists():raise ValidationError('ابتدا فایل‌ها و زیرپوشه‌ها را جابه‌جا یا حذف کنید.')
                LibraryFolder.objects.filter(path=path).delete()
            else:
                target=clean_folder(request.data.get('target',''))
                if not target or target==path or target.startswith(path+'/'):raise ValidationError('نام مقصد معتبر نیست.')
                mapping={old:target+old[len(path):] for old in [path,*children.values_list('path',flat=True)]}
                if LibraryFolder.objects.filter(path__in=mapping.values()).exists():raise ValidationError('پوشه مقصد وجود دارد.')
                for old,new in mapping.items():
                    LibraryFolder.objects.filter(path=old).update(path=new)
                    LibraryFile.objects.filter(folder_path=old).update(folder_path=new)
                ensure_folder(target)
        AuditLog.objects.create(actor=request.user,action='library_folder_'+request.method.lower(),object_type='library_folder',object_id=path,metadata={'target':request.data.get('target','')})
    return Response({'ok':True})

@api_view(['PATCH'])
@permission_classes([IsAdminUser])
def move_file(request,file_id):
    with transaction.atomic():
        item=get_object_or_404(LibraryFile.objects.select_for_update(),pk=file_id)
        if item.remote_url:return Response({'detail':'نسخه اصلی روی سرور دانلود فقط خواندنی است.'},status=400)
        path=clean_folder(request.data.get('path',''));ensure_folder(path)
        item.folder_path=path;item.save(update_fields=['folder_path'])
        AuditLog.objects.create(actor=request.user,action='library_file_moved',object_type='library_file',object_id=str(item.pk),metadata={'folder':path})
    return Response(payload(item))
