"""Bounded, server-side duration detection for private and approved remote media."""
import io
import math
import re
import time
from pathlib import Path
from urllib.request import Request, build_opener

from django.conf import settings
from django.db import transaction
from django.db.models import Sum

MAX_DURATION = 10_000_000
MAX_PROBE_BYTES = 16 * 1024 * 1024


class DurationError(Exception):
    pass


class RemoteMedia(io.RawIOBase):
    """Seek using bounded HTTPS ranges; every redirect stays on the approved host."""
    def __init__(self, url):
        from .download_library import approved_url, SafeRedirect
        self.url = approved_url(url)
        self.opener = build_opener(SafeRedirect())
        self.position = 0
        self.size = None
        self.transferred = 0
        self.requests = 0
        self.deadline = time.monotonic() + 20
        self.start = 0
        self.buffer = b''
        self._fetch(0, 256 * 1024)

    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.position

    def seek(self, offset, whence=0):
        if whence not in (0,1,2):raise OSError('Invalid seek mode')
        target = offset if whence == 0 else self.position + offset if whence == 1 else self.size + offset
        if target < 0: raise OSError('Invalid media offset')
        self.position = target
        return target

    def _fetch(self, start, count):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0 or self.requests >= 64 or self.transferred + count > MAX_PROBE_BYTES:
            raise DurationError('Media metadata exceeded probe limits')
        self.requests += 1
        request = Request(self.url, headers={'Range': f'bytes={start}-{start+count-1}', 'Accept-Encoding': 'identity', 'User-Agent': 'Academy-Media/1.0'})
        with self.opener.open(request, timeout=min(5, remaining)) as response:
            if response.status == 206:
                match = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', response.headers.get('Content-Range', ''))
                if not match or int(match[1]) != start or not start <= int(match[2]) < int(match[3]) or int(match[2])-start+1 > count or self.size is not None and self.size != int(match[3]):
                    raise DurationError('Invalid media range response')
                self.size = int(match[3])
            elif response.status == 200 and start == 0:
                length = response.headers.get('Content-Length', '')
                if not length.isdecimal() or int(length) > MAX_PROBE_BYTES:
                    raise DurationError('Remote source requires range support')
                self.size = int(length)
                count = self.size
            else:
                raise DurationError('Remote source does not support seeking')
            if not self.size or self.transferred + count > MAX_PROBE_BYTES:
                raise DurationError('Invalid media size')
            chunks=[]
            outstanding=count
            while outstanding:
                if time.monotonic() >= self.deadline:raise DurationError('Media metadata probe timed out')
                chunk=response.read1(min(65536,outstanding))
                if not chunk:break
                chunks.append(chunk);outstanding-=len(chunk)
                self.transferred+=len(chunk)
            self.buffer = b''.join(chunks)
            self.start = start
            if not self.buffer: raise DurationError('Empty media response')

    def read(self, count=-1):
        if self.position >= self.size: return b''
        count = min(count if count >= 0 else self.size-self.position, self.size-self.position)
        if count > MAX_PROBE_BYTES: raise DurationError('Media read exceeded probe limits')
        if not (self.start <= self.position and self.position+count <= self.start+len(self.buffer)):
            self._fetch(self.position, min(max(count, 256*1024), self.size-self.position))
        offset = self.position-self.start
        data = self.buffer[offset:offset+count]
        self.position += len(data)
        return data


def probe_duration(asset):
    from .iranhls import is_asset
    if is_asset(asset):
        if asset.duration_seconds and 0 < asset.duration_seconds <= MAX_DURATION:
            return asset.duration_seconds
        raise DurationError('IranHLS duration is unavailable')
    import av
    source = None
    try:
        if asset.remote_url:
            source = RemoteMedia(asset.remote_url)
        else:
            root = Path(settings.VIDEO_ROOT).resolve()
            path = (root/asset.storage_key).resolve()
            if root not in path.parents or not path.is_file(): raise DurationError('Media file is unavailable')
            source = path.open('rb')
        # Custom IO prevents libav from opening URLs, playlists, or external files.
        with av.open(source, mode='r', options={'protocol_whitelist':'none', 'probesize':'1048576', 'analyzeduration':'5000000'}) as container:
            if not any(s.type == asset.kind for s in container.streams): raise DurationError('Expected media stream was not found')
            seconds = container.duration / av.time_base if container.duration is not None else max(
                (float(s.duration*s.time_base) for s in container.streams if s.duration is not None and s.time_base), default=0)
        if not math.isfinite(seconds) or not 0 < seconds <= MAX_DURATION: raise DurationError('Media duration is unavailable')
        return float(seconds)
    except Exception as error:
        if isinstance(error, DurationError): raise
        raise DurationError('Media metadata could not be read') from error
    finally:
        if source is not None: source.close()


def automatic_seconds(asset, *, refresh=False):
    if asset.kind in ('video', 'audio'):
        if refresh or asset.duration_seconds is None or not math.isfinite(asset.duration_seconds) or not 0 < asset.duration_seconds <= MAX_DURATION:
            asset.duration_seconds = probe_duration(asset)
            asset.save(update_fields=['duration_seconds'])
        return math.ceil(asset.duration_seconds)
    return 15 if asset.kind == 'image' else 60 if asset.kind == 'document' else 0


def sync_resource_duration(resource):
    """Upgrade legacy viewing estimates without changing progress or answer records."""
    from .models import LibraryFile, ScriptResource
    asset = LibraryFile.objects.filter(storage_key=resource.storage_key).first()
    if asset is None:
        asset = LibraryFile(kind=resource.kind, storage_key=resource.storage_key)
        asset.duration_seconds = probe_duration(asset)
        seconds = math.ceil(asset.duration_seconds)
    else:
        seconds = automatic_seconds(asset, refresh=True)
    measured=asset.duration_seconds if asset.duration_seconds is not None else float(seconds)
    with transaction.atomic():
        # Lock the parent before changing a child so concurrent probes keep totals consistent.
        if resource.parent_id:ScriptResource.objects.select_for_update().get(pk=resource.parent_id)
        if resource.estimated_seconds != seconds or resource.source_duration_seconds != measured:
            resource.source_duration_seconds = measured
            resource.estimated_seconds = seconds
            resource.save(update_fields=['estimated_seconds','source_duration_seconds'])
            if resource.parent_id:
                total = ScriptResource.objects.filter(parent_id=resource.parent_id).aggregate(total=Sum('estimated_seconds'))['total'] or 0
                ScriptResource.objects.filter(pk=resource.parent_id).update(estimated_seconds=total)
    return seconds
