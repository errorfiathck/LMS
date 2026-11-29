from pathlib import Path
from django.conf import settings
from django.db import transaction
from django.http import FileResponse,Http404
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view,permission_classes
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied,ValidationError
from .access import ScopedAdmin,allowed
from .models import LessonImage,ScriptResourceProgress,AuditLog
from .profile_data import ProfileFields
from .uploads import store_private_upload

@api_view(['POST'])
@permission_classes([ScopedAdmin])
def upload(request):
    file=request.FILES.get('file')
    if not file:raise ValidationError('تصویر را انتخاب کنید.')
    file=ProfileFields().validate_identity_document(file)
    suffix=Path(file.name).suffix.lower();mime='image/jpeg' if suffix in ['.jpg','.jpeg'] else 'image/png' if suffix=='.png' else 'image/webp'
    key,path=store_private_upload(file,category='lesson-images',extension=suffix)
    try:
        with transaction.atomic():
            image=LessonImage.objects.create(storage_key=key,mime_type=mime)
            AuditLog.objects.create(actor=request.user,action='lesson_image_uploaded',object_type='learning.LessonImage',object_id=str(image.pk),metadata={'mime_type':mime,'file_size':file.size})
    except Exception:path.unlink(missing_ok=True);raise
    return Response({'url':f'/api/lesson-images/{image.pk}/'},status=201,headers={'Cache-Control':'private, no-store'})

@api_view(['GET'])
def content(request,pk):
    image=get_object_or_404(LessonImage,pk=pk)
    url=f'/api/lesson-images/{image.pk}/'
    if not allowed(request.user,'training') and not ScriptResourceProgress.objects.filter(assignment__user=request.user,assignment__script__is_published=True,resource__text_content__contains=url,state__in=['available','in_progress','completed']).exists():raise PermissionDenied()
    root=Path(settings.VIDEO_ROOT).resolve();path=(root/image.storage_key).resolve()
    if not path.is_relative_to(root) or not path.is_file():raise Http404
    response=FileResponse(path.open('rb'),content_type=image.mime_type)
    response['Cache-Control']='private, no-store';response['X-Content-Type-Options']='nosniff';response['Content-Security-Policy']="default-src 'none'; sandbox"
    return response
