"""Validation and private-file lifecycle for editable script drafts."""
import json
from pathlib import Path
from django.conf import settings
from django.db.models import Max
from rest_framework import serializers
from .models import ScriptResource, LibraryFile
from .uploads import validate_private_upload, store_private_upload, MAX_AUDIO_BYTES, MAX_VIDEO_BYTES

MIME={'.mp4':'video/mp4','.webm':'video/webm','.mp3':'audio/mpeg','.wav':'audio/wav','.ogg':'audio/ogg','.m4a':'audio/mp4','.aac':'audio/aac','.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg','.webp':'image/webp','.gif':'image/gif','.pdf':'application/pdf','.txt':'text/plain','.docx':'application/vnd.openxmlformats-officedocument.wordprocessingml.document','.pptx':'application/vnd.openxmlformats-officedocument.presentationml.presentation','.xlsx':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}
EXTENSIONS={'video':{'.mp4','.webm'},'audio':{'.mp3','.wav','.ogg','.m4a','.aac','.webm'},'image':{'.png','.jpg','.jpeg','.webp','.gif'},'document':{'.pdf','.docx','.pptx','.xlsx','.txt'}}

from .script_policy import ScriptPolicyInput


class ScriptInput(serializers.Serializer):
    title=serializers.CharField(max_length=200)
    description=serializers.CharField(allow_blank=True,required=False)
    is_published=serializers.BooleanField(required=False)
    learning_policy=ScriptPolicyInput(required=False)

from .telegram_steps import TelegramInput

class ResourceInput(serializers.Serializer):
    telegram_config=serializers.JSONField(required=False)
    def validate_telegram_config(self, value):
        form=TelegramInput(data=value);form.is_valid(raise_exception=True)
        return form.validated_data
    preserve_progress=serializers.BooleanField(required=False, write_only=True)
    title=serializers.CharField(max_length=200)
    kind=serializers.ChoiceField(choices=ScriptResource.Kind.choices,required=False)
    ordering=serializers.IntegerField(min_value=0,required=False)
    required=serializers.BooleanField(required=False)
    quiz_time_limit_seconds=serializers.IntegerField(min_value=0,max_value=10800,required=False)
    estimated_seconds=serializers.IntegerField(min_value=0,max_value=10_000_000,required=False)
    text_content=serializers.CharField(allow_blank=True,required=False,trim_whitespace=False)
    quiz=serializers.JSONField(required=False)
    file=serializers.FileField(required=False,write_only=True,max_length=255)
    items=serializers.JSONField(required=False)
    library_file_id=serializers.UUIDField(required=False,write_only=True)
    def validate(self,attrs):
        instance=self.instance
        kind=attrs.get('kind',instance.kind if instance else None)
        if kind=='test' and attrs.get('telegram_config',instance.telegram_config if instance else {}).get('enabled'):
            raise serializers.ValidationError({'telegram_config':'تأیید تلگرام را در مرحله آموزشی پیش از آزمون تنظیم کنید.'})
        asset_id=attrs.get('library_file_id')
        if asset_id:
            asset=LibraryFile.objects.select_for_update().filter(pk=asset_id).first()
            if not asset:raise serializers.ValidationError({'library_file_id':'فایل انتخاب‌شده در کتابخانه موجود نیست.'})
            kind='document' if asset.kind=='other' else asset.kind
            if 'kind' in attrs and attrs['kind']!=kind:
                raise serializers.ValidationError({'library_file_id':'نوع فایل انتخاب‌شده با نوع مرحله سازگار نیست.'})
            attrs['kind']=kind
            self.validate_asset_file(asset)
            self.asset=asset
        elif not kind:
            if 'items' in attrs:kind='collection'
            elif 'quiz' in attrs:kind='test'
            else:raise serializers.ValidationError({'kind':'فایل، متن یا آزمون مرحله را مشخص کنید.'})
            attrs['kind']=kind
        if kind=='collection':
            if attrs.get('file') or attrs.get('library_file_id'):raise serializers.ValidationError({'items':'فایل‌های این مرحله را از فهرست چندمنبعی انتخاب کنید.'})
            attrs['quiz']=[]
            items=attrs.get('items')
            if items is None and instance and instance.kind=='collection':return attrs
            if isinstance(items,str):
                try: items=json.loads(items)
                except (TypeError,ValueError): items=None
            if not isinstance(items,list) or not items:raise serializers.ValidationError({'items':'دست‌کم یک فایل برای این مرحله انتخاب کنید.'})
            import uuid
            identifiers=[]
            for item in items:
                try:
                    if not isinstance(item,dict):raise ValueError()
                    identifiers.append(uuid.UUID(str(item['library_file_id'])))
                    seconds=item.get('estimated_seconds',0)
                    if type(seconds) is not int or not 0<=seconds<=10_000_000:raise ValueError()
                except (KeyError,ValueError,TypeError):raise serializers.ValidationError({'items':'فایل‌ها و زمان هر منبع را بررسی کنید.'})
            if len(set(identifiers))!=len(identifiers):raise serializers.ValidationError({'items':'یک فایل را بیش از یک‌بار انتخاب نکنید.'})
            assets={}
            sorted_ids=sorted(identifiers)
            for start in range(0,len(sorted_ids),500):
                assets.update({asset.pk:asset for asset in LibraryFile.objects.select_for_update().filter(pk__in=sorted_ids[start:start+500]).order_by('pk')})
            self.collection_items=[]
            for item,identifier in zip(items,identifiers):
                asset=assets.get(identifier)
                if not asset:raise serializers.ValidationError({'items':'یکی از فایل‌های انتخاب‌شده دیگر در کتابخانه موجود نیست.'})
                self.validate_asset_file(asset)
                seconds=self.source_seconds(asset) if asset.kind in ('audio','video') or 'estimated_seconds' not in item else item['estimated_seconds']
                self.collection_items.append((asset,seconds))
            attrs['items']=items;attrs['estimated_seconds']=sum(seconds for _,seconds in self.collection_items)
            if attrs['estimated_seconds']>10_000_000:raise serializers.ValidationError({'items':'مجموع زمان مرحله از محدوده مجاز بیشتر است.'})
            return attrs

        if kind in ('video','audio') and not self.context.get('library_upload'):
            asset=getattr(self,'asset',None)
            if not asset and instance and instance.storage_key:
                asset=LibraryFile.objects.filter(storage_key=instance.storage_key).first()
                if not asset:asset=LibraryFile(kind=kind,storage_key=instance.storage_key)
            if asset:
                attrs['estimated_seconds']=self.source_seconds(asset)
                self.source_duration=asset.duration_seconds

        if kind=='test':
            quiz=attrs.get('quiz',instance.quiz if instance else [])
            if isinstance(quiz,str):
                try: quiz=json.loads(quiz)
                except (TypeError,ValueError): quiz=None
            if not isinstance(quiz,list) or not quiz:
                raise serializers.ValidationError({'quiz':'دست‌کم یک پرسش معتبر وارد کنید.'})
            for q in quiz:
                if (not isinstance(q,dict) or not isinstance(q.get('question'),str) or not q['question'].strip()
                    or not isinstance(q.get('options'),list) or len(q['options'])<2 or any(not isinstance(o,str) or not o.strip() for o in q['options'])
                    or type(q.get('answer_index')) is not int or not 0<=q['answer_index']<len(q['options'])
                    or type(q.get('pass_percent',80)) is not int or not 1<=q.get('pass_percent',80)<=100):
                    raise serializers.ValidationError({'quiz':'متن پرسش، گزینه‌ها، پاسخ صحیح و حدنصاب آزمون را بررسی کنید.'})
            attrs['quiz']=[{**q,'pass_percent':75} for q in quiz]
            if 'estimated_seconds' not in attrs:attrs['estimated_seconds']=len(quiz)*60
        elif 'quiz' in attrs or instance and instance.kind!=kind:
            attrs['quiz']=[]
        from .lesson_document import lesson_metrics
        lesson_words,lesson_images=lesson_metrics(attrs.get('text_content',instance.text_content if instance else ''),required=kind=='text')
        if kind=='text' and not attrs.get('text_content',instance.text_content if instance else '').strip():
            raise serializers.ValidationError({'text_content':'محتوای متنی این مرحله را وارد کنید.'})
        if kind in ('image','document') and 'estimated_seconds' not in attrs:
            attrs['estimated_seconds']=15 if kind=='image' else 60
        if kind=='text' and 'estimated_seconds' not in attrs:
            import math
            attrs['estimated_seconds']=max(1,math.ceil(lesson_words/3)+15*lesson_images)
        upload=attrs.get('file')
        if upload and not self.context.get('library_upload'):
            raise serializers.ValidationError({'file':'ابتدا فایل را در کتابخانه سرور بارگذاری کنید.'})

        if kind in EXTENSIONS and not upload and not asset_id and (not instance or instance.kind!=kind or not instance.storage_key):
            raise serializers.ValidationError({'file':'برای این مرحله فایل انتخاب کنید.'})
        if upload:
            if kind not in EXTENSIONS: raise serializers.ValidationError({'file':'این نوع مرحله به فایل نیاز ندارد.'})
            extension=Path(upload.name).suffix.lower()
            if extension not in EXTENSIONS[kind]:
                raise serializers.ValidationError({'file':'فرمت فایل پشتیبانی نمی‌شود.'})
            limit = MAX_AUDIO_BYTES if kind=='audio' else MAX_VIDEO_BYTES
            if upload.size<=0 or upload.size>limit:
                raise serializers.ValidationError({'file':f'حجم فایل باید بیشتر از صفر و حداکثر {limit // 1_000_000} مگابایت باشد.'})
            mime='audio/webm' if kind=='audio' and extension=='.webm' else MIME[extension]
            if kind in ('audio','video'):
                validate_private_upload(upload,allowed_extensions=EXTENSIONS[kind],allowed_mime_types={mime,'application/octet-stream','audio/mp3','audio/x-wav','audio/mp4'},max_bytes=MAX_AUDIO_BYTES if kind=='audio' else MAX_VIDEO_BYTES)
            else:
                header=upload.read(16);upload.seek(0)
                valid=(extension=='.txt' or extension=='.pdf' and header.startswith(b'%PDF-') or extension in ('.jpg','.jpeg') and header.startswith(b'\xff\xd8\xff') or extension=='.png' and header.startswith(b'\x89PNG\r\n\x1a\n') or extension=='.gif' and header.startswith((b'GIF87a',b'GIF89a')) or extension=='.webp' and header.startswith(b'RIFF') and header[8:12]==b'WEBP' or extension in ('.docx','.pptx','.xlsx') and header.startswith(b'PK'))
                if not valid: raise serializers.ValidationError({'file':'محتوای فایل با فرمت آن سازگار نیست.'})
            self.upload_extension=extension;self.upload_mime=mime
        return attrs
    def source_seconds(self,asset):
        from .media_duration import automatic_seconds, probe_duration, DurationError
        import math
        try:
            if asset.pk and not asset._state.adding:return automatic_seconds(asset)
            asset.duration_seconds=probe_duration(asset)
            return math.ceil(asset.duration_seconds)
        except DurationError:raise serializers.ValidationError({'file':'مدت فایل قابل تشخیص نیست. فایل و اتصال سرور را بررسی و دوباره تلاش کنید.'})
    def validate_asset_file(self,asset):
        from .iranhls import is_asset
        if is_asset(asset):return
        if asset.remote_url:
            from .download_library import approved_url,DownloadError
            try:approved_url(asset.remote_url)
            except (DownloadError,ValueError):raise serializers.ValidationError({'library_file_id':'نشانی فایل سرور دانلود معتبر نیست.'})
        else:
            root=Path(settings.VIDEO_ROOT).resolve();path=(root/asset.storage_key).resolve()
            if root not in path.parents or not path.is_file():raise serializers.ValidationError({'library_file_id':'فایل روی سرور موجود نیست. دوباره بارگذاری کنید.'})
    def save_resource(self,script):
        attrs=dict(self.validated_data)
        upload=attrs.pop('file',None)
        attrs.pop('library_file_id',None)
        attrs.pop('items',None)
        attrs.pop('preserve_progress',None)
        last=script.resources.filter(parent__isnull=True).aggregate(last=Max('ordering'))['last'] if not self.instance else None
        resource=self.instance or ScriptResource(script=script,ordering=0 if last is None else last+1)
        old_key=resource.storage_key
        old_kind=resource.kind
        for key,value in attrs.items(): setattr(resource,key,value)
        stored=None
        resource.source_duration_seconds=getattr(self,'source_duration',None) if resource.kind in ('video','audio') else None
        if getattr(self,'asset',None):
            resource.storage_key=self.asset.storage_key;resource.mime_type=self.asset.mime_type;resource.file_size=self.asset.file_size
        elif upload:
            resource.storage_key,stored=store_private_upload(upload,category='scripts',extension=self.upload_extension)
            resource.mime_type=self.upload_mime;resource.file_size=upload.size
        elif old_kind!=resource.kind:
            resource.storage_key='';resource.mime_type='';resource.file_size=0
        try: resource.save()
        except Exception:
            if stored: stored.unlink(missing_ok=True)
            raise
        if resource.kind!='collection':resource.children.all().delete()
        elif hasattr(self,'collection_items'):
            existing=list(resource.children.order_by('ordering','pk'))
            kept=[]
            for index,(asset,seconds) in enumerate(self.collection_items):
                child=existing[index] if index<len(existing) else ScriptResource(script=script,parent=resource)
                child.title=asset.name[:200];child.kind='document' if asset.kind=='other' else asset.kind;child.ordering=index;child.estimated_seconds=seconds;child.storage_key=asset.storage_key;child.mime_type=asset.mime_type;child.file_size=asset.file_size;child.source_duration_seconds=asset.duration_seconds if asset.kind in ('audio','video') else None
                child.save();kept.append(child.pk)
            resource.children.exclude(pk__in=kept).delete()
        return resource,old_key if old_key!=resource.storage_key else None

def delete_unused_file(key):
    if not key or ScriptResource.all_objects.filter(storage_key=key).exists() or LibraryFile.objects.filter(storage_key=key).exists(): return
    root=Path(settings.VIDEO_ROOT).resolve()
    path=(root/key).resolve()
    if root in path.parents and path.is_file(): path.unlink(missing_ok=True)
