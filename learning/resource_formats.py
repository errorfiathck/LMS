"""File classification is independent of whether a format can be previewed."""
import mimetypes
from pathlib import PurePosixPath

EXTRA_MIME={'.mkv':'video/x-matroska','.mov':'video/quicktime','.avi':'video/x-msvideo','.m4v':'video/mp4','.ts':'video/mp2t','.flac':'audio/flac','.opus':'audio/ogg','.m4a':'audio/mp4','.md':'text/markdown','.json':'application/json','.yaml':'text/yaml','.yml':'text/yaml','.log':'text/plain','.avif':'image/avif'}
RASTER={'image/png','image/jpeg','image/gif','image/webp','image/bmp','image/avif','image/tiff','image/x-icon','image/vnd.microsoft.icon'}
TEXT={'text/plain','text/csv','text/markdown','text/yaml','application/json'}

def file_metadata(name,hint=''):
    suffix=PurePosixPath(name).suffix.lower()
    mime=EXTRA_MIME.get(suffix) or mimetypes.guess_type(name)[0] or 'application/octet-stream'
    if suffix=='.webm' and hint.startswith('audio/'):mime='audio/webm'
    if mime=='application/octet-stream' and hint.startswith(('video/','audio/')) and len(hint)<120 and all(c.isalnum() or c in '/.+-' for c in hint):mime=hint
    if mime.startswith('video/'):kind='video'
    elif mime.startswith('audio/'):kind='audio'
    elif mime in RASTER:kind='image'
    elif mime in TEXT or suffix in {'.pdf','.doc','.docx','.ppt','.pptx','.xls','.xlsx','.odt','.ods','.odp','.rtf','.epub'}:kind='document'
    else:kind='other'
    return kind,mime

def preview_kind(name,mime):
    if mime.startswith('video/'):return 'video'
    if mime.startswith('audio/'):return 'audio'
    if mime in RASTER:return 'image'
    if mime=='application/pdf':return 'pdf'
    if mime in TEXT:return 'text'
    return 'other'
