"""Private evidence for personnel records, including employment contracts."""
from pathlib import Path
from rest_framework.exceptions import ValidationError
from .uploads import store_private_upload
from .personnel_models import PersonnelAttachment


def validate_document(upload,kind):
    if not upload or not 0<upload.size<=10_000_000:
        raise ValidationError('فایل مستند معتبر تا ۱۰ مگابایت انتخاب کنید.')
    suffix=Path(upload.name).suffix.lower();header=upload.read(16);upload.seek(0)
    formats={'.pdf':('application/pdf',header.startswith(b'%PDF-')),'.png':('image/png',header.startswith(b'\x89PNG\r\n\x1a\n')),'.jpg':('image/jpeg',header.startswith(b'\xff\xd8\xff')),'.jpeg':('image/jpeg',header.startswith(b'\xff\xd8\xff')),'.webp':('image/webp',header.startswith(b'RIFF') and header[8:12]==b'WEBP')}
    if kind=='contract':
        formats.update({'.docx':('application/vnd.openxmlformats-officedocument.wordprocessingml.document',header.startswith(b'PK\x03\x04')),'.doc':('application/msword',header.startswith(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'))})
    mime,valid=formats.get(suffix,('',False))
    if not valid or upload.content_type not in (mime,'application/octet-stream'):
        raise ValidationError('فایل PDF، تصویر یا قرارداد Word معتبر انتخاب کنید.' if kind=='contract' else 'فایل PDF یا تصویر معتبر انتخاب کنید.')
    return suffix,mime


def save_document(record,upload):
    suffix,mime=validate_document(upload,record.kind)
    key,path=store_private_upload(upload,category='personnel',extension=suffix)
    try:
        attachment=PersonnelAttachment.objects.create(record=record,name=Path(upload.name).name[:200],storage_key=key,mime_type=mime,size=upload.size)
    except Exception:
        path.unlink(missing_ok=True);raise
    return attachment,path
