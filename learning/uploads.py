from pathlib import Path
from uuid import uuid4

from django.conf import settings
from rest_framework import serializers


MAX_VIDEO_BYTES = 1_000_000_000
MAX_AUDIO_BYTES = 1_000_000_000


def has_mp4_container(upload):
    """Walk top-level boxes: recorder files may put padding before ftyp."""
    try:
        offset = 0
        for _ in range(128):
            if offset + 8 > upload.size:
                return False
            upload.seek(offset)
            box = upload.read(16)
            size = int.from_bytes(box[:4], 'big')
            kind = box[4:8]
            header_size = 8
            if size == 1:
                if len(box) < 16:
                    return False
                size = int.from_bytes(box[8:16], 'big')
                header_size = 16
            if kind == b'ftyp':
                return size >= header_size + 8 and offset + size <= upload.size
            if kind not in (b'free', b'skip', b'wide', b'mdat', b'moov', b'uuid'):
                return False
            if size < header_size or offset + size > upload.size:
                return False
            offset += size
        return False
    finally:
        upload.seek(0)


def validate_private_upload(upload, *, allowed_extensions, allowed_mime_types, max_bytes):
    extension = Path(upload.name or "").suffix.lower()
    if extension not in allowed_extensions:
        raise serializers.ValidationError("فرمت فایل پشتیبانی نمی‌شود.")
    # Browsers and recorders use several MIME names for the same M4A container.
    # Normalize only this extension; the file signature is still verified below.
    content_type = (upload.content_type or "").split(";", 1)[0].strip().lower()
    if extension == ".m4a" and content_type in {
        "audio/x-m4a", "audio/m4a", "audio/x-mp4", "video/mp4",
        "application/mp4", "", "application/octet-stream",
    }:
        content_type = "audio/mp4"
    if content_type not in allowed_mime_types:
        raise serializers.ValidationError("نوع فایل با فرمت انتخاب‌شده سازگار نیست.")
    if upload.size <= 0 or upload.size > max_bytes:
        raise serializers.ValidationError(f"حجم فایل باید کمتر از {max_bytes // 1_000_000} مگابایت باشد.")
    header = upload.read(16)
    upload.seek(0)
    signatures = {
        ".mp4": (len(header) >= 8 and header[4:8] == b"ftyp") or has_mp4_container(upload),
        ".m4a": (len(header) >= 8 and header[4:8] == b"ftyp") or has_mp4_container(upload),
        ".webm": header.startswith(b"\x1aE\xdf\xa3"),
        ".wav": header.startswith(b"RIFF") and header[8:12] == b"WAVE",
        ".ogg": header.startswith(b"OggS"),
        ".mp3": header.startswith(b"ID3") or (len(header) > 1 and header[0] == 0xFF and header[1] & 0xE0 == 0xE0),
        ".aac": len(header) > 1 and header[0] == 0xFF and header[1] & 0xF6 == 0xF0,
    }
    if not signatures.get(extension, False):
        raise serializers.ValidationError("محتوای فایل با پسوند انتخاب‌شده مطابقت ندارد.")
    return extension


def store_private_upload(upload, *, category, extension):
    key = f"{category}/{uuid4().hex}{extension}"
    path = Path(settings.VIDEO_ROOT) / key
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as destination:
            for chunk in upload.chunks():
                destination.write(chunk)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return key, path
