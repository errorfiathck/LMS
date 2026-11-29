"""Administrator-only, read-only views of a selected user's learning panel."""
from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, permission_classes
from .access import ScopedAdmin as IsAdminUser
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from .models import ScriptAssignment, Notification, DirectMessage, UserProfile, ProfileChangeRequest
from .access import allowed
from rest_framework.exceptions import PermissionDenied
from .serializers import NotificationSerializer, DirectMessageSerializer


@api_view(['GET'])
@permission_classes([IsAdminUser])
def staff_panel(request,pk):
    user=get_object_or_404(get_user_model(),pk=pk)
    section=request.query_params.get('section','scripts')
    identity={'id':user.pk,'username':user.username,'name':user.get_full_name().strip() or user.username,'is_active':user.is_active}
    if section in ('profile', 'leave') and not allowed(request.user, 'accounts'):
        raise PermissionDenied('مجوز مشاهده اطلاعات پرسنل را ندارید.')
    profile = UserProfile.objects.filter(user=user).first() or UserProfile(user=user)
    from .profile_data import status_payload
    incomplete = ScriptAssignment.objects.filter(user=user,script__is_published=True,script__archived_at__isnull=True,ended_at__isnull=True).exists()
    meta = {'incomplete': incomplete, 'completion': status_payload(user, profile) if allowed(request.user, 'accounts') else None}
    if section == 'profile':
        from .profile_data import payload
        from .profile_requests import pack
        return Response({'user':identity, 'profile':payload(user,profile,admin=True),
                         'changes':[{**pack(row,request.user,True), 'can_review':False} for row in ProfileChangeRequest.objects.filter(user=user).order_by('-created_at')[:100]],
                         **meta}, headers={'Cache-Control':'private, no-store'})
    if section == 'leave':
        from .leave_requests import employee_panel
        return Response({'user':identity, **employee_panel(user, request.query_params), **meta},
                        headers={'Cache-Control':'private, no-store'})
    if section=='scripts':
        from .views import _script_payload,_script_rating
        assignments=ScriptAssignment.objects.filter(user=user,script__is_published=True).select_related('script').prefetch_related('script__resources','progress')
        return Response({'user':identity,'results':[{**_script_payload(a.script,assignment=a),'performance':_script_rating(a)} for a in assignments],'next':None, **meta}, headers={'Cache-Control':'private, no-store'})
    if section not in ('notifications','messages'):
        return Response({'detail':'بخش انتخاب‌شده معتبر نیست.'},status=400)
    rows=(Notification if section=='notifications' else DirectMessage).objects.filter(user=user).order_by('-created_at','-pk')
    paginator=PageNumberPagination();paginator.page_size=50
    page=paginator.paginate_queryset(rows,request)
    serializer=NotificationSerializer if section=='notifications' else DirectMessageSerializer
    items=list(serializer(page,many=True).data)
    if section=='messages':
        for item in items:
            if item['audio_url']:item['audio_url']=f"/api/admin/users/{user.pk}/staff-panel/messages/{item['id']}/audio/"
    return Response({'user':identity,'results':items,'next':paginator.get_next_link(), **meta}, headers={'Cache-Control':'private, no-store'})


@api_view(['GET'])
@permission_classes([IsAdminUser])
def message_audio(request,pk,message_id):
    message=get_object_or_404(DirectMessage,pk=message_id,user_id=pk)
    from .views import _message_audio_response
    return _message_audio_response(message, request.headers.get("Range"))
