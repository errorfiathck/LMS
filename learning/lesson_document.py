"""Validate structured lessons without interpreting HTML or fetching image URLs."""
import json,re,base64,binascii,uuid
from urllib.parse import urlsplit
from rest_framework.exceptions import ValidationError
PREFIX='LMSDOC1\n'
def lesson_metrics(value,required=False):
    if not value.startswith(PREFIX):return len(value.split()),0
    def fail():raise ValidationError({'text_content':'ساختار محتوای آموزشی یا تصویر معتبر نیست؛ محتوا را در ویرایشگر بررسی کنید.'})
    if len(value.encode('utf-8'))>2000000:fail()
    try:blocks=json.loads(value[len(PREFIX):])
    except (ValueError,RecursionError):fail()
    if not isinstance(blocks,list) or len(blocks)>300:fail()
    words=images=0
    for b in blocks:
        if not isinstance(b,dict) or b.get('type') not in ['paragraph','heading','list','callout','image'] or not isinstance(b.get('text',''),str):fail()
        words+=len(b.get('text','').split())
        if b['type']=='image':
            src=b.get('src','')
            if not isinstance(src,str) or not src:fail()
            if src.startswith('data:'):
                m=re.fullmatch(r'data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/=]+)',src)
                if not m:fail()
                try:data=base64.b64decode(m[2],validate=True)
                except (ValueError,binascii.Error):fail()
                if not data or len(data)>1500000:fail()
                valid=(m[1]=='png' and data.startswith(b'\x89PNG\r\n\x1a\n') or m[1]=='jpeg' and data.startswith(b'\xff\xd8\xff') or m[1]=='webp' and data.startswith(b'RIFF') and data[8:12]==b'WEBP')
                if not valid:fail()
                from django.core.files.uploadedfile import SimpleUploadedFile
                from .profile_data import ProfileFields
                extension='jpg' if m[1]=='jpeg' else m[1]
                try:ProfileFields().validate_identity_document(SimpleUploadedFile('image.'+extension,data,content_type='image/'+m[1]))
                except ValidationError:fail()
            elif re.fullmatch(r'/api/lesson-images/[0-9a-fA-F-]{36}/',src):
                from .models import LessonImage
                try:exists=LessonImage.objects.filter(pk=uuid.UUID(src.split('/')[-2])).exists()
                except (ValueError,TypeError):exists=False
                if not exists:fail()
            else:
                try:u=urlsplit(src);valid=len(src)<=2048 and u.scheme=='https' and bool(u.hostname) and not u.username and not u.password
                except ValueError:valid=False
                if not valid:fail()
            images+=1
    if required and not words and not images:fail()
    return words,images
