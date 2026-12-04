from django.views.decorators.debug import sensitive_variables, sensitive_post_parameters
from .access import ScopedAdmin
from django.contrib.auth import logout, authenticate, login, get_user_model
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Sum, Q, Count
from collections import defaultdict
from django.http import JsonResponse, HttpResponse, FileResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404
import csv
import json
import secrets
import math
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.debug import sensitive_variables
from django.utils import timezone
from rest_framework import generics, permissions, status, viewsets
from rest_framework.pagination import PageNumberPagination
from rest_framework.filters import SearchFilter
from rest_framework.decorators import api_view, permission_classes, throttle_classes, authentication_classes, action
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle, AnonRateThrottle
from drf_spectacular.utils import extend_schema, OpenApiTypes
from pathlib import Path, PurePosixPath
from datetime import timedelta
import re
import uuid
from .models import Course, Lesson, Video, Enrollment, VideoAssignment, WatchSession, WatchEvent, WatchSegment, AutomationRule, Notification, AuditLog, DirectMessage, Script, ScriptResource, ScriptAssignment, ScriptResourceProgress, ScriptActivityEvent
from .authentication import CsrfEnforcingAuthentication
from .serializers import (CourseSerializer, StartSerializer, HeartbeatSerializer, EventSerializer,
    CourseProgressResponse, LoginSerializer, IdentitySerializer, WatchStartResponse, HeartbeatResponse,
    EventResponse, WatchProgressResponse, WatchHistorySerializer, AdminDashboardSerializer,
    StudentSummarySerializer, AutomationRuleSerializer, EnrollmentCreateSerializer, AdminUserSerializer,
    NotificationSerializer, EnrollmentSerializer, PhoneAccountCreateSerializer, AdminVideoOptionSerializer,
    VideoAssignmentSerializer, AdminLessonOptionSerializer, DirectMessageCreateSerializer,
    DirectMessageSerializer, AdminDirectMessageSerializer, AdminUserUpdateSerializer,
    AdminCourseSerializer, AdminLessonSerializer, AdminVideoSerializer, AdminWatchSessionSerializer,
    AdminWatchSessionRowSerializer, AdminAuditLogSerializer, TemporaryPasswordSerializer)
from .services import heartbeat, coverage_for_video, calculate_course_completion, merge_intervals
from .phones import normalize_phone_number
from .script_management import ScriptInput, ResourceInput, delete_unused_file
from .uploads import store_private_upload

def _script_penalty(assignment):
    from .models import ScriptPenalty
    from .penalty_records import effective_penalty_amounts
    penalties=list(ScriptPenalty.objects.filter(assignment=assignment).order_by('-created_at','-pk'))
    amounts=effective_penalty_amounts(penalties)
    active=[(penalty,amounts[penalty.pk]) for penalty in penalties]
    active=[(penalty,amount) for penalty,amount in active if amount>0]
    return {"amount_tomans":sum(amount for _,amount in active),"count":len(active),"created_at":active[0][0].created_at.isoformat()} if active else None

def _script_payload(script, request=None, assignment=None):
    from .models import LibraryFile
    from .script_results import certificate_status, deferred_exams, assignment_resources
    from .script_policy import policy_for, exam_seconds
    from .exam_time import exam_totals, resource_times
    exam_values=exam_totals(assignment) if assignment else {}
    progress={p.resource_id:p for p in assignment.progress.all()} if assignment else {}
    all_resources=list(script.resources.all())
    if assignment:
        all_resources=assignment_resources(assignment,all_resources,progress)
    from .script_visibility import visible_resource_ids
    visible_ids = visible_resource_ids(assignment, all_resources) if assignment else None
    visible_resources = all_resources if visible_ids is None else [r for r in all_resources if r.pk in visible_ids]
    assets={};keys=sorted({r.storage_key for r in all_resources if r.storage_key});children_by_parent={}
    for item in visible_resources:children_by_parent.setdefault(item.parent_id,[]).append(item)
    for start in range(0,len(keys),500):
        assets.update({a.storage_key:a for a in LibraryFile.objects.filter(storage_key__in=keys[start:start+500])})
    from .script_updates import exemptions,review_root,revision,pending,retry_stages
    review=review_root(assignment) if assignment else None
    retry_ids=retry_stages(assignment,review) if assignment else []
    allowed_roots=set(retry_ids) or ({str(review.pk)} if review else set())
    exempted=exemptions(assignment) if assignment else {}
    active=assignment.quiz_attempts.filter(finished_at__isnull=True).first() if assignment else None
    restart_revision = assignment.result_snapshot.get('admin_restart_revision', 0) if assignment else 0
    deferred = set(deferred_exams(assignment)) if assignment else set()
    def pack(resource):
        p=progress.get(resource.pk)
        blocked=bool(review and str(resource.parent_id or resource.pk) not in allowed_roots)
        unlocked=not assignment or p and p.state!='locked' and not blocked
        questions = active.questions if active and active.resource_id == resource.pk else resource.quiz
        quiz=[{'question':q.get('question',''),'options':q.get('options',[]),'pass_percent':q.get('pass_percent',80)} for q in questions if isinstance(q,dict)] if resource.kind=='test' else []
        asset=assets.get(resource.storage_key)
        children=children_by_parent.get(resource.pk,[])
        child_progress=[progress[r.pk] for r in children if r.pk in progress]
        return {'certificate_deferred':str(resource.pk) in deferred,'review_exempted':str(resource.pk) in exempted,'review_required':bool(review and not retry_ids and (resource.pk==review.pk or resource.parent_id==review.pk)),'content_revision':max(revision(resource), restart_revision),'quiz_time_limit_seconds':exam_seconds(assignment, resource) if assignment and resource.kind=='test' else resource.quiz_time_limit_seconds,'parent_id':str(resource.parent_id) if resource.parent_id else None,'id':str(resource.pk),'title':resource.title,'kind':resource.kind,'ordering':resource.ordering,'required':resource.required,'estimated_seconds':resource.estimated_seconds,'minimum_seconds':resource.source_duration_seconds*.8 if resource.kind in ('video','audio') and resource.source_duration_seconds is not None else (resource.estimated_seconds*80+99)//100,
            'telegram_config':resource.telegram_config if unlocked else {},'provider':'iranhls' if resource.storage_key.startswith('iranhls/') else None,'text_content':resource.text_content if unlocked else '', 'mime_type':resource.mime_type,'quiz':(resource.quiz if resource.kind=='test' else []) if not assignment else quiz if unlocked else [],
            'library_file_id':str(asset.pk) if asset and not assignment else None,'file_url':f'/api/scripts/resources/{resource.pk}/file/' if resource.storage_key else None,
            'progress_state':p.state if p else 'locked','state':'locked' if blocked else p.state if p else 'locked','page_seconds':math.ceil(sum(max(c.page_seconds,c.engaged_seconds) for c in child_progress)) if children else math.ceil(resource_times(assignment,p,resource,exam_values)[1]) if assignment else 0,
            'engaged_seconds':sum(c.engaged_seconds for c in child_progress) if children else resource_times(assignment,p,resource,exam_values)[0] if assignment else 0,'position_seconds':p.position_seconds if p else 0,'position_saved_at':p.position_saved_at if p else None,'resume_revision':sum(row.failed_attempts for row in progress.values())+max(revision(resource), restart_revision)*1000000,
            'failed_attempts':p.failed_attempts if p else 0,'quiz_score':p.quiz_score if p else None,'quiz_answers':p.quiz_answers if p else [],'completed_at':p.completed_at if p else None,
            'children':[pack(r) for r in children]}
    from .quiz_flow import serialize_attempt
    latest_query=assignment.quiz_attempts.filter(finished_at__isnull=False) if assignment else None
    if latest_query is not None and visible_ids is not None:latest_query=latest_query.filter(resource_id__in=visible_ids)
    latest=latest_query.select_related('resource','penalty').first() if latest_query is not None else None
    return {'archived_at':script.archived_at, 'admin_completed':bool(assignment and assignment.result_snapshot.get('reason')=='admin_completed'), 'visibility_limited':bool(assignment and assignment.visible_through), 'learning_policy':policy_for(script, assignment),'certificate':certificate_status(assignment,all_resources,progress) if assignment else None,'admin_restart_revision':restart_revision,'pending_reviews':[rid for rid in pending(assignment) if visible_ids is None or rid in {str(i) for i in visible_ids}] if assignment else [],'review_retry':bool(retry_ids),'id':str(script.pk),'title':script.title,'description':script.description,'is_published':script.is_published,'resources':[pack(r) for r in children_by_parent.get(None,[])],
        'outcome':assignment.outcome if assignment else 'active','ended_at':assignment.ended_at.isoformat() if assignment and assignment.ended_at else None,'active_quiz_resource_id':str(active.resource_id) if active else None,'latest_quiz_result':{**serialize_attempt(latest),'resource_id':str(latest.resource_id),'resource_title':latest.resource.title} if latest else None,'assignment_id':str(assignment.pk) if assignment else None,'assigned_at':assignment.assigned_at.isoformat() if assignment else None,
        'acknowledged_at':assignment.acknowledged_at.isoformat() if assignment and assignment.acknowledged_at else None,'penalty':_script_penalty(assignment) if assignment else None}

def _script_rating(assignment):
    from .exam_time import assignment_times
    from .script_updates import exemptions
    exempted=exemptions(assignment)
    resources=list(assignment.script.resources.filter(parent__isnull=True).prefetch_related('children'))
    progress={p.resource_id:p for p in assignment.progress.all()}
    from .script_results import assignment_resources
    # Overall progress includes every stage, independently of its required flag.
    required=assignment_resources(assignment,resources,progress)
    if not required: return {"rating":"very_bad","score":0,"completed_percent":0,"engaged_seconds":0}
    progress={p.resource_id:p for p in assignment.progress.all()}
    completed=sum(1 for r in required if progress.get(r.pk) and progress[r.pk].state==ScriptResourceProgress.State.COMPLETED)
    completion=completed/len(required)
    # Passing a stage earns its credit; finishing efficiently must not reduce quality.
    quality=[]
    for resource in required:
        p=progress.get(resource.pk)
        if resource.kind=='collection':
            children=list(resource.children.all())
            credits=[1 if progress.get(r.pk) and progress[r.pk].state=='completed' else min(1,progress[r.pk].engaged_seconds/max(r.estimated_seconds,1)) if r.pk in progress else 0 for r in children]
            quality.append(sum(credits)/len(credits) if credits else 0)
        elif resource.kind=='test':
            if str(resource.pk) in exempted:
                continue
            quality.append(max(0,min(100,p.quiz_score or 0))/100 if p else 0)
        elif p and p.state==ScriptResourceProgress.State.COMPLETED:
            quality.append(1)
        else:
            quality.append(min(1,p.engaged_seconds/max(resource.estimated_seconds,1)) if p else 0)
    score=round(100*(completion*.7+(sum(quality)/len(quality) if quality else completion)*.3))
    rating="excellent" if score>=90 else "good" if score>=70 else "bad" if score>=40 else "very_bad"
    return {"rating":rating,"score":score,"completed_percent":round(completion*100),"engaged_seconds":round(assignment_times(assignment)['engaged_seconds'])}

def health(request): return JsonResponse({"status": "ok"})
@ensure_csrf_cookie
def csrf_cookie(request): return JsonResponse({"detail":"ok"})
class CourseList(generics.ListAPIView):
    serializer_class = CourseSerializer
    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Course.objects.none()
        return Course.objects.filter(is_published=True).filter(
            Q(enrollments__user=self.request.user) |
            Q(lessons__videos__user_assignments__user=self.request.user)
        ).prefetch_related("lessons__videos").distinct()
class CourseDetail(generics.RetrieveAPIView):
    serializer_class = CourseSerializer
    lookup_field = "id"
    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Course.objects.none()
        return Course.objects.filter(is_published=True).filter(
            Q(enrollments__user=self.request.user) |
            Q(lessons__videos__user_assignments__user=self.request.user)
        ).prefetch_related("lessons__videos").distinct()

class StaffPagination(PageNumberPagination):
    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100

class PhoneUserSearchFilter(SearchFilter):
    def get_search_terms(self,request):
        terms=super().get_search_terms(request)
        return [normalize_phone_number(term) or ("+98"+term[1:] if term.startswith("09") and term.isdecimal() else term) for term in terms]

from .member_pagination import MemberPagination

class AdminUserList(generics.ListCreateAPIView):
    permission_classes = [ScopedAdmin]
    serializer_class = AdminUserSerializer
    pagination_class = MemberPagination
    filter_backends = [PhoneUserSearchFilter]
    search_fields = ["username", "first_name", "last_name", "email"]
    def get_queryset(self):
        from django.db.models import OuterRef,Subquery
        users=get_user_model().objects.annotate(last_confirmed_login=Subquery(AuditLog.objects.filter(actor_id=OuterRef('pk'),action__in=['otp_login','login']).order_by('-created_at').values('created_at')[:1])).order_by("username")
        role=self.request.query_params.get("role")
        if role in ("admin","learner"): users=users.filter(is_staff=role=="admin")
        from .personnel_filters import filter_employment_status
        users=filter_employment_status(users,self.request.query_params)
        team=self.request.query_params.get("team")
        from django.db.models import Exists
        from .personnel_models import TeamMembership
        current=TeamMembership.objects.filter(user_id=OuterRef('pk'),ended_at__isnull=True,team__deleted_at__isnull=True)
        users=users.alias(has_current_team=Exists(current))
        if team=="none":users=users.filter(has_current_team=False)
        elif team and team.isdecimal():users=users.filter(Exists(current.filter(team_id=int(team))))
        exclude_team=self.request.query_params.get('exclude_team','')
        if exclude_team:
            from rest_framework.exceptions import ValidationError
            if not exclude_team.isdecimal():raise ValidationError({'exclude_team':'تیم معتبر نیست.'})
            users=users.filter(~Exists(current.filter(team_id=int(exclude_team))))
        from .personnel_filters import filter_directory
        from django.db.models import Prefetch
        return filter_directory(users.distinct(),self.request.query_params).prefetch_related(Prefetch('team_memberships',queryset=TeamMembership.objects.filter(ended_at__isnull=True,team__deleted_at__isnull=True).select_related('team').order_by('team__name','team_id'),to_attr='directory_memberships'))
    def list(self,request,*args,**kwargs):
        if 'export' not in request.query_params:return super().list(request,*args,**kwargs)
        if request.query_params.get('export') not in ('csv','member_codes'):
            from rest_framework.exceptions import ValidationError
            raise ValidationError('قالب خروجی معتبر نیست.')
        import csv,io
        from django.utils import timezone
        # Exactly the same queryset and search backend as the displayed directory;
        # export deliberately does not apply page/page_size.
        rows=self.filter_queryset(self.get_queryset())
        def cell(value):
            value=str(value or '')
            return "'"+value if value.lstrip().startswith(('=','+','-','@','\t','\r','\n')) or value.startswith(('\t','\r','\n')) else value
        output=io.StringIO(newline='');writer=csv.writer(output)
        processed_at=timezone.localtime().isoformat()
        if request.query_params.get('export')=='member_codes':
            # Freeze selected values in one database statement; all rows share
            # one processing timestamp and exports never depend on pagination.
            writer.writerow(['کد عضویت سامانه','نام','نام خانوادگی','نام کامل','زمان پردازش'])
            for pk,first,last in rows.values_list('pk','first_name','last_name').iterator(chunk_size=500):
                writer.writerow([str(pk),cell(first),cell(last),cell((first+' '+last).strip()),processed_at])
        else:
            writer.writerow(['نام','نام خانوادگی','شماره تماس'])
            for first,last,phone in rows.values_list('first_name','last_name','username').iterator(chunk_size=500):
                writer.writerow([cell(first),cell(last),cell(phone)])
        response=HttpResponse('\ufeff'+output.getvalue(),content_type='text/csv; charset=utf-8')
        response['Content-Disposition']='attachment; filename="personnel-members-'+timezone.localtime().strftime('%Y%m%d-%H%M')+'.csv"'
        response['Cache-Control']='private, no-store';response['X-Content-Type-Options']='nosniff'
        return response
    def get_serializer_class(self):
        return PhoneAccountCreateSerializer if self.request.method == "POST" else AdminUserSerializer
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        if values["role"] == "admin" and not request.user.is_superuser:
            return Response({"detail":"فقط مدیر ارشد می‌تواند مدیر اضافه کند."},status=403)
        new_path=None
        try:
            with transaction.atomic():
                user = get_user_model().objects.create_user(
                    username=values["phone_number"], password=None,
                    first_name=values.get("first_name", ""), last_name=values.get("last_name", ""),
                    is_staff=values["role"] == "admin", is_active=True,
                )
                from .profile_data import apply_fields,lock_admin_fields
                from .models import UserProfile
                profile=UserProfile.objects.create(user=user)
                new_path=apply_fields(user,profile,values)
                lock_admin_fields(profile,[key for key,value in values.items() if value not in ('',None)])
                if user.is_staff:
                    from .personnel_models import AdminAccess
                    AdminAccess.objects.create(user=user,grants={})
                from .registration_sms import queue_registration_sms
                queue_registration_sms(user,request.user)
                AuditLog.objects.create(actor=request.user, action="phone_account_created",
                    object_type="auth.User", object_id=str(user.pk),
                    metadata={"role": values["role"], "phone_number": user.username,"fields":sorted(profile.locked_fields),"created_at":user.date_joined.isoformat()})
        except IntegrityError:
            if new_path:new_path.unlink(missing_ok=True)
            return Response({"detail": "برای این شماره قبلاً حساب ساخته شده است."}, status=status.HTTP_409_CONFLICT)
        except Exception:
            if new_path:new_path.unlink(missing_ok=True)
            raise
        return Response({**AdminUserSerializer(user).data, "login_method": "otp"}, status=status.HTTP_201_CREATED)


class AdminVideoList(generics.ListAPIView):
    permission_classes = [ScopedAdmin]
    serializer_class = AdminVideoOptionSerializer
    pagination_class = StaffPagination
    filter_backends = [SearchFilter]
    search_fields = ["title", "lesson__course__title"]
    def get_queryset(self):
        return Video.objects.filter(lesson__course__is_published=True).select_related("lesson__course").order_by("lesson__course__title", "title")

class AdminLessonList(generics.ListAPIView):
    permission_classes = [ScopedAdmin]
    serializer_class = AdminLessonOptionSerializer
    pagination_class = StaffPagination
    filter_backends = [SearchFilter]
    search_fields = ["title", "course__title"]
    def get_queryset(self):
        return Lesson.objects.filter(course__is_published=True).select_related("course").order_by("course__title", "ordering", "title")

def _delete_private_file(storage_key):
    if not storage_key:
        return
    root = Path(settings.VIDEO_ROOT).resolve()
    key = PurePosixPath(storage_key)
    if key.is_absolute() or any(part in ("", ".", "..") for part in key.parts):
        return
    path = (root / str(key)).resolve()
    if path.is_relative_to(root) and path.is_file():
        path.unlink(missing_ok=True)

def _delete_course_media(course):
    for key in Video.objects.filter(lesson__course=course).values_list("storage_key", flat=True):
        transaction.on_commit(lambda storage_key=key: _delete_private_file(storage_key))

def _delete_user_message_media(user):
    for key in DirectMessage.objects.filter(user=user).values_list("audio_storage_key", flat=True):
        transaction.on_commit(lambda storage_key=key: _delete_private_file(storage_key))

class AdminCourseViewSet(viewsets.ModelViewSet):
    permission_classes = [ScopedAdmin]
    serializer_class = AdminCourseSerializer
    queryset = Course.objects.all().order_by("title")
    pagination_class = StaffPagination
    filter_backends = [SearchFilter]
    search_fields = ["title", "description"]
    @transaction.atomic
    def perform_create(self, serializer):
        course = serializer.save()
        AuditLog.objects.create(actor=self.request.user, action="course_created", object_type="learning.Course", object_id=str(course.pk), metadata={"title": course.title})
    @transaction.atomic
    def perform_update(self, serializer):
        changed = sorted(serializer.validated_data)
        course = serializer.save()
        AuditLog.objects.create(actor=self.request.user, action="course_updated", object_type="learning.Course", object_id=str(course.pk), metadata={"changed_fields": changed})
        if "min_coverage_percent" in changed:
            user_ids = set(course.enrollments.values_list("user_id", flat=True)) | set(VideoAssignment.objects.filter(video__lesson__course=course).values_list("user_id", flat=True))
            for user in get_user_model().objects.filter(pk__in=user_ids):
                calculate_course_completion(user, course)
    @transaction.atomic
    def perform_destroy(self, instance):
        AuditLog.objects.create(actor=self.request.user, action="course_deleted", object_type="learning.Course", object_id=str(instance.pk), metadata={"title": instance.title})
        _delete_course_media(instance)
        instance.delete()

class AdminLessonViewSet(viewsets.ModelViewSet):
    permission_classes = [ScopedAdmin]
    serializer_class = AdminLessonSerializer
    queryset = Lesson.objects.select_related("course").all().order_by("course__title", "ordering", "title")
    pagination_class = StaffPagination
    filter_backends = [SearchFilter]
    search_fields = ["title", "course__title"]
    @transaction.atomic
    def perform_create(self, serializer):
        lesson = serializer.save()
        AuditLog.objects.create(actor=self.request.user, action="lesson_created", object_type="learning.Lesson", object_id=str(lesson.pk), metadata={"course_id": str(lesson.course_id), "title": lesson.title})
    @transaction.atomic
    def perform_update(self, serializer):
        changed = sorted(serializer.validated_data)
        lesson = serializer.save()
        AuditLog.objects.create(actor=self.request.user, action="lesson_updated", object_type="learning.Lesson", object_id=str(lesson.pk), metadata={"changed_fields": changed})
    @transaction.atomic
    def perform_destroy(self, instance):
        AuditLog.objects.create(actor=self.request.user, action="lesson_deleted", object_type="learning.Lesson", object_id=str(instance.pk), metadata={"course_id": str(instance.course_id), "title": instance.title})
        for key in Video.objects.filter(lesson=instance).values_list("storage_key", flat=True):
            transaction.on_commit(lambda storage_key=key: _delete_private_file(storage_key))
        instance.delete()

class AdminLibraryVideoViewSet(viewsets.ModelViewSet):
    permission_classes = [ScopedAdmin]
    serializer_class = AdminVideoSerializer
    queryset = Video.objects.select_related("lesson__course").all().order_by("lesson__course__title", "lesson__ordering", "title")
    pagination_class = StaffPagination
    filter_backends = [SearchFilter]
    search_fields = ["title", "lesson__title", "lesson__course__title"]
    @transaction.atomic
    def perform_create(self, serializer):
        video = serializer.save()
        AuditLog.objects.create(actor=self.request.user, action="video_created", object_type="learning.Video", object_id=str(video.pk), metadata={"lesson_id": str(video.lesson_id), "title": video.title, "file_size": video.file_size})
    @transaction.atomic
    def perform_update(self, serializer):
        changed = sorted(serializer.validated_data)
        video = serializer.save()
        AuditLog.objects.create(actor=self.request.user, action="video_updated", object_type="learning.Video", object_id=str(video.pk), metadata={"changed_fields": changed})
    @transaction.atomic
    def perform_destroy(self, instance):
        AuditLog.objects.create(actor=self.request.user, action="video_deleted", object_type="learning.Video", object_id=str(instance.pk), metadata={"title": instance.title})
        transaction.on_commit(lambda storage_key=instance.storage_key: _delete_private_file(storage_key))
        instance.delete()

class AdminWatchSessionList(generics.ListAPIView):
    permission_classes = [ScopedAdmin]
    serializer_class = AdminWatchSessionRowSerializer
    pagination_class = StaffPagination
    filter_backends = [SearchFilter]
    search_fields = ["user__username", "user__first_name", "user__last_name", "video__title", "video__lesson__course__title"]
    def get_queryset(self):
        qs = WatchSession.objects.select_related("user", "video__lesson__course").order_by("-started_at")
        status_filter = self.request.query_params.get("status")
        if status_filter in WatchSession.Status.values:
            qs = qs.filter(status=status_filter)
        user_filter = self.request.query_params.get("user")
        if user_filter:
            qs = qs.filter(user_id=user_filter)
        return qs

class AdminWatchSessionDetail(generics.RetrieveAPIView):
    permission_classes = [ScopedAdmin]
    serializer_class = AdminWatchSessionSerializer
    queryset = WatchSession.objects.select_related("user", "video__lesson__course").all()

class AdminAuditLogList(generics.ListAPIView):
    permission_classes = [ScopedAdmin]
    serializer_class = AdminAuditLogSerializer
    pagination_class = StaffPagination
    filter_backends = [SearchFilter]
    search_fields = ["actor__username", "action", "object_type", "object_id"]
    def get_queryset(self):
        qs = AuditLog.objects.select_related("actor").order_by("-created_at")
        action_filter = self.request.query_params.get("action")
        object_filter = self.request.query_params.get("object_type")
        if action_filter:
            qs = qs.filter(action=action_filter)
        if object_filter:
            qs = qs.filter(object_type=object_filter)
        return qs

@extend_schema(responses=OpenApiTypes.BINARY)
@api_view(["GET"])
@permission_classes([ScopedAdmin])
def admin_audit_report(request):
    qs = AuditLog.objects.select_related("actor").order_by("created_at")
    if request.query_params.get("action"):
        qs = qs.filter(action=request.query_params["action"])
    if request.query_params.get("object_type"):
        qs = qs.filter(object_type=request.query_params["object_type"])
    search = request.query_params.get("search", "").strip()
    if search:
        qs = qs.filter(Q(actor__username__icontains=search) | Q(action__icontains=search) | Q(object_type__icontains=search) | Q(object_id__icontains=search))
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="learning-audit-report.csv"'
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow(["created_at", "actor_phone", "action", "object_type", "object_id", "metadata"])
    for item in qs.iterator():
        writer.writerow([item.created_at.isoformat(), item.actor.username if item.actor else "", item.action, item.object_type, item.object_id, json.dumps(item.metadata, ensure_ascii=False, sort_keys=True)])
    return response


class VideoAssignmentViewSet(viewsets.ModelViewSet):
    permission_classes = [ScopedAdmin]
    serializer_class = VideoAssignmentSerializer
    queryset = VideoAssignment.objects.select_related("user", "video", "video__lesson__course", "assigned_by")
    @transaction.atomic
    def perform_create(self, serializer):
        assignment = serializer.save(assigned_by=self.request.user)
        Notification.objects.get_or_create(
            dedupe_key=f"video-assignment:{assignment.pk}",
            defaults={"user": assignment.user, "kind": "video_assigned",
                "title": "ویدیوی اختصاصی برای شما آماده شد",
                "body": f"ویدیوی «{assignment.video.title}» به مسیر یادگیری شما اضافه شد."},
        )
        AuditLog.objects.create(actor=self.request.user, action="video_assigned",
            object_type="learning.VideoAssignment", object_id=str(assignment.pk),
            metadata={"user_id": assignment.user_id, "video_id": str(assignment.video_id)})
    @transaction.atomic
    def perform_destroy(self, instance):
        AuditLog.objects.create(actor=self.request.user, action="video_assignment_removed",
            object_type="learning.VideoAssignment", object_id=str(instance.pk),
            metadata={"user_id": instance.user_id, "video_id": str(instance.video_id)})
        if not Enrollment.objects.filter(user=instance.user, course=instance.video.lesson.course).exists():
            now = timezone.now()
            active_sessions = list(WatchSession.objects.select_for_update().filter(
                user=instance.user, video=instance.video, status=WatchSession.Status.ACTIVE))
            for session in active_sessions:
                WatchEvent.objects.get_or_create(session=session, idempotency_key=uuid.uuid4(), defaults={
                    "kind": "session_end", "position": session.last_position,
                    "metadata": {"reason": "video_assignment_revoked"},
                })
                session.status = WatchSession.Status.REVOKED
                session.ended_at = now
                session.last_playing = False
            if active_sessions:
                WatchSession.objects.bulk_update(active_sessions, ["status", "ended_at", "last_playing"])
        instance.delete()

class AdminDirectMessageList(generics.ListCreateAPIView):
    permission_classes = [ScopedAdmin]
    pagination_class = StaffPagination
    def get_queryset(self):
        return DirectMessage.objects.select_related("user", "sent_by").all()
    def get_serializer_class(self):
        return AdminDirectMessageSerializer if self.request.method == "GET" else DirectMessageCreateSerializer
    @transaction.atomic
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        message = serializer.save(sent_by=request.user)
        Notification.objects.get_or_create(dedupe_key=f"direct-message:{message.pk}", defaults={
            "user": message.user, "kind": "direct_message", "title": message.title or "پیام تازه از مدیر سامانه",
            "body": (message.body[:180] if message.body else "یک فایل صوتی برای شما ارسال شده است."),
        })
        AuditLog.objects.create(actor=request.user, action="direct_message_sent", object_type="learning.DirectMessage",
            object_id=str(message.pk), metadata={"user_id": message.user_id, "has_audio": bool(message.audio_storage_key)})
        return Response(AdminDirectMessageSerializer(message, context=self.get_serializer_context()).data, status=status.HTTP_201_CREATED)

class DirectMessageList(generics.ListAPIView):
    serializer_class = DirectMessageSerializer
    pagination_class = StaffPagination
    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return DirectMessage.objects.none()
        return DirectMessage.objects.filter(user=self.request.user).order_by("-created_at")

@extend_schema(request=None, responses=DirectMessageSerializer)
@api_view(["POST"])
def direct_message_read(request, message_id):
    message = DirectMessage.objects.filter(pk=message_id, user=request.user).first()
    if not message:
        return Response({"detail": "یافت نشد"}, status=status.HTTP_404_NOT_FOUND)
    if message.read_at is None:
        message.read_at = timezone.now()
        message.save(update_fields=["read_at"])
    return Response(DirectMessageSerializer(message).data)

@extend_schema(responses={200: OpenApiTypes.BINARY})
@api_view(["GET"])
def direct_message_audio(request, message_id):
    message = DirectMessage.objects.filter(pk=message_id, user=request.user).first()
    return _message_audio_response(message, request.headers.get("Range"))


def _local_media_response(path, response_mime, range_header):
    if settings.LMS_ACCEL_MEDIA:
        from urllib.parse import quote
        key = path.relative_to(Path(settings.VIDEO_ROOT).resolve()).as_posix()
        response = HttpResponse(content_type=response_mime)
        response['X-Accel-Redirect'] = '/_private_video/' + quote(key, safe='/')
        return response
    size = path.stat().st_size
    if range_header:
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip())
        try:
            if not match or not any(match.groups()): raise ValueError()
            first, last = match.groups()
            start = int(first) if first else max(0, size-int(last))
            end = min(size-1, int(last)) if first and last else size-1
            if start >= size or start > end or (not first and int(last) == 0): raise ValueError()
        except (ValueError, TypeError):
            response = HttpResponse(status=416)
            response["Content-Range"] = f"bytes */{size}"
            return response
        def chunks():
            with path.open("rb") as source:
                source.seek(start)
                remaining = end-start+1
                while remaining:
                    chunk = source.read(min(64*1024,remaining))
                    if not chunk: break
                    remaining -= len(chunk)
                    yield chunk
        response = StreamingHttpResponse(chunks(),status=206,content_type=response_mime)
        response["Content-Range"] = f"bytes {start}-{end}/{size}"
        response["Content-Length"] = str(end-start+1)
    else:
        response = FileResponse(path.open("rb"), content_type=response_mime)
    response["Accept-Ranges"] = "bytes"
    return response


def _message_audio_response(message, range_header=None):
    if not message or not message.audio_storage_key:
        return JsonResponse({"detail": "یافت نشد"}, status=404)
    key = PurePosixPath(message.audio_storage_key)
    if key.is_absolute() or not key.parts or any(part in ("", ".", "..") for part in key.parts) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", message.audio_storage_key):
        return JsonResponse({"detail": "مسیر رسانه نامعتبر است"}, status=404)
    root = Path(settings.VIDEO_ROOT).resolve()
    path = (root / str(key)).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        return JsonResponse({"detail": "فایل یافت نشد"}, status=404)
    response = _local_media_response(path, message.audio_mime_type or "application/octet-stream", range_header)
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Disposition"] = "inline; filename=message-audio"
    return response

class AdminUserDetail(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [ScopedAdmin]
    queryset = get_user_model().objects.all()
    def get_serializer_class(self):
        return AdminUserUpdateSerializer if self.request.method in ("PATCH", "PUT") else AdminUserSerializer
    @transaction.atomic
    def update(self, request, *args, **kwargs):
        target = get_user_model().objects.select_for_update().get(pk=self.get_object().pk)
        if target.is_staff and target.pk!=request.user.pk and not request.user.is_superuser:
            return Response({"detail": "مدیران ارشد فقط توسط مدیر ارشد قابل ویرایش هستند."}, status=403)
        serializer = self.get_serializer(target, data=request.data, partial=kwargs.pop("partial", False))
        serializer.is_valid(raise_exception=True)
        if target.pk==request.user.pk and (serializer.validated_data.get("is_active") is False or serializer.validated_data.get("is_staff") is False):
            return Response({"detail":"نمی‌توانید دسترسی یا نقش مدیریتی حساب فعلی خود را غیرفعال کنید."},status=400)
        if target.is_superuser and serializer.validated_data.get("is_staff") is False:
            return Response({"detail":"نقش مدیریتی مدیر ارشد قابل حذف نیست."},status=400)
        changed = sorted(serializer.validated_data)
        if "is_staff" in serializer.validated_data and serializer.validated_data["is_staff"] != target.is_staff and not request.user.is_superuser:
            return Response({"detail":"تغییر نقش مدیریت فقط در اختیار مدیر ارشد است."},status=403)
        was_active=target.is_active
        was_admin=target.is_staff
        admin_fields=[key for key,value in serializer.validated_data.items() if value not in ('',None) or value!=getattr(target,key)]
        user = serializer.save()
        from .profile_data import lock_admin_fields
        from .models import UserProfile
        profile,_=UserProfile.objects.get_or_create(user=user)
        lock_admin_fields(profile,admin_fields)
        if "username" in changed:
            from .models import OTPChallenge,ProfilePhoneChallenge
            OTPChallenge.objects.filter(user=user,consumed_at__isnull=True).update(consumed_at=timezone.now())
            ProfilePhoneChallenge.objects.filter(user=user,consumed_at__isnull=True).update(consumed_at=timezone.now())
        if user.is_staff and not was_admin:
            from .personnel_models import AdminAccess
            AdminAccess.objects.update_or_create(user=user,defaults={"grants":{}})
        AuditLog.objects.create(actor=request.user, action="account_updated", object_type="auth.User",
            object_id=str(user.pk), metadata={"changed_fields": changed, "active_before": was_active, "active_after": user.is_active})
        return Response(AdminUserSerializer(user).data)
    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        target = self.get_object()
        if target.pk == request.user.pk:
            return Response({"detail": "حسابی که اکنون با آن وارد شده‌اید قابل حذف نیست."}, status=400)
        if target.is_staff and not request.user.is_superuser:
            return Response({"detail":"فقط مدیر ارشد می‌تواند حساب مدیر را حذف کند."},status=403)
        if target.is_superuser:
            return Response({"detail": "حساب مدیر ارشد برای حفاظت از سامانه حذف‌پذیر نیست."}, status=403)
        from .personnel_models import PersonnelRecord, TeamMembership, SMSOutbox
        from .models import QuizAttempt
        if target.payroll_months.exists() or target.profile_change_requests.exists() or target.reviewed_profile_changes.exists() or QuizAttempt.objects.filter(assignment__user=target).exists() or PersonnelRecord.objects.filter(user=target).exists() or TeamMembership.objects.filter(user=target).exists() or SMSOutbox.objects.filter(user=target).exists():
            return Response({"detail":"این حساب پرونده پرسنلی دارد؛ برای حفظ سوابق، وضعیت حساب را به «پایان همکاری» تغییر دهید."},status=409)
        AuditLog.objects.create(actor=request.user, action="account_deleted", object_type="auth.User",
            object_id=str(target.pk), metadata={"phone_number": target.username})
        _delete_user_message_media(target)
        from django.db.models.deletion import ProtectedError
        try: target.delete()
        except ProtectedError:
            return Response({"detail":"این حساب سوابق حفاظت‌شده دارد؛ وضعیت آن را به «پایان همکاری» تغییر دهید."},status=409)
        return Response(status=status.HTTP_204_NO_CONTENT)

@sensitive_post_parameters("new_password")
@api_view(["POST"])
@permission_classes([ScopedAdmin])
@transaction.atomic
@sensitive_variables()
def admin_reset_password(request, pk):
    from .passwords import NewPasswordSerializer, password_errors
    from django.contrib.auth import update_session_auth_hash
    from .models import OTPChallenge
    target = get_object_or_404(get_user_model().objects.select_for_update(), pk=pk)
    if target.is_staff and target.pk != request.user.pk and not request.user.is_superuser:
        return Response({'detail':'تغییر گذرواژه مدیران فقط توسط مدیر ارشد امکان‌پذیر است.'}, status=403)
    form = NewPasswordSerializer(data=request.data)
    form.is_valid(raise_exception=True)
    password = form.validated_data['new_password']
    error = password_errors(password, target)
    if error is not None:
        return error
    target.set_password(password)
    target.save(update_fields=['password'])
    OTPChallenge.objects.filter(user=target, consumed_at__isnull=True).update(consumed_at=timezone.now())
    AuditLog.objects.create(actor=request.user, action='password_changed', object_type='auth.User',
        object_id=str(target.pk), metadata={'admin_reset': True})
    if target.pk == request.user.pk:
        update_session_auth_hash(request, target)
    return Response(status=204)

class EnrollmentAdminList(generics.ListCreateAPIView):
    permission_classes = [ScopedAdmin]
    pagination_class = StaffPagination
    filterset_fields = ["course", "user"]
    def get_queryset(self):
        return Enrollment.objects.select_related("course", "user", "assigned_by").order_by("-assigned_at")
    def get_serializer_class(self):
        return EnrollmentCreateSerializer if self.request.method == "POST" else EnrollmentSerializer
    @transaction.atomic
    def perform_create(self, serializer):
        enrollment = serializer.save(assigned_by=self.request.user)
        AuditLog.objects.create(actor=self.request.user, action="course_assigned", object_type="learning.Enrollment", object_id=str(enrollment.pk), metadata={"course_id":str(enrollment.course_id),"user_id":enrollment.user_id})

class EnrollmentAdminDetail(generics.DestroyAPIView):
    permission_classes = [ScopedAdmin]
    serializer_class = EnrollmentSerializer
    queryset = Enrollment.objects.select_related("course", "user")

    @transaction.atomic
    def perform_destroy(self, instance):
        AuditLog.objects.create(actor=self.request.user, action="course_assignment_removed",
            object_type="learning.Enrollment", object_id=str(instance.pk),
            metadata={"course_id": str(instance.course_id), "user_id": instance.user_id})
        active_sessions = list(WatchSession.objects.select_for_update().filter(
            user=instance.user, video__lesson__course=instance.course,
            status=WatchSession.Status.ACTIVE,
        ).exclude(video__user_assignments__user=instance.user))
        now = timezone.now()
        for session in active_sessions:
            WatchEvent.objects.get_or_create(session=session, idempotency_key=uuid.uuid4(), defaults={
                "kind": "session_end", "position": session.last_position,
                "metadata": {"reason": "course_assignment_revoked"},
            })
            session.status = WatchSession.Status.REVOKED
            session.ended_at = now
            session.last_playing = False
        if active_sessions:
            WatchSession.objects.bulk_update(active_sessions, ["status", "ended_at", "last_playing"])
        instance.delete()

class AutomationRuleViewSet(viewsets.ModelViewSet):
    permission_classes = [ScopedAdmin]
    serializer_class = AutomationRuleSerializer
    queryset = AutomationRule.objects.select_related("created_by").order_by("name")
    def perform_create(self, serializer):
        rule = serializer.save(created_by=self.request.user)
        AuditLog.objects.create(actor=self.request.user, action="automation_rule_created", object_type="learning.AutomationRule", object_id=str(rule.pk))
    def perform_update(self, serializer):
        rule = serializer.save()
        AuditLog.objects.create(actor=self.request.user, action="automation_rule_updated", object_type="learning.AutomationRule", object_id=str(rule.pk))
    def perform_destroy(self, instance):
        AuditLog.objects.create(actor=self.request.user, action="automation_rule_deleted", object_type="learning.AutomationRule", object_id=str(instance.pk))
        instance.delete()

class NotificationList(generics.ListAPIView):
    serializer_class = NotificationSerializer
    pagination_class = StaffPagination
    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Notification.objects.none()
        return Notification.objects.filter(user=self.request.user).order_by("-created_at")

@extend_schema(request=None, responses=NotificationSerializer)
@api_view(["POST"])
def notification_read(request, notification_id):
    notification = Notification.objects.filter(pk=notification_id, user=request.user).first()
    if not notification: return Response({"detail":"یافت نشد"}, status=404)
    if notification.read_at is None:
        notification.read_at = timezone.now()
        notification.save(update_fields=["read_at"])
    return Response(NotificationSerializer(notification).data)

@extend_schema(responses=OpenApiTypes.BINARY)
@api_view(["GET"])
@permission_classes([ScopedAdmin])
def admin_enrollment_report(request):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="learning-enrollments.csv"'
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow(["username", "course", "assigned_at", "deadline", "verified_seconds", "coverage_percent"])
    rows = Enrollment.objects.select_related("user", "course").prefetch_related("course__lessons__videos").order_by("user__username", "course__title")
    for enrollment in rows:
        videos = [video for lesson in enrollment.course.lessons.all() for video in lesson.videos.all()]
        duration = sum(video.duration_seconds for video in videos)
        coverage = sum(sum(end-start for start,end in coverage_for_video(video, enrollment.user)) for video in videos)
        verified = WatchSession.objects.filter(user=enrollment.user, video__in=videos).aggregate(n=Sum("verified_seconds"))["n"] or 0
        writer.writerow([enrollment.user.get_username(), enrollment.course.title, enrollment.assigned_at.isoformat(), enrollment.deadline.isoformat() if enrollment.deadline else "", verified, round(coverage*100/max(duration,1),1)])
    return response

@extend_schema(responses=CourseProgressResponse)
@api_view(["GET"])
def course_progress(request, course_id):
    course = Course.objects.filter(pk=course_id, is_published=True).filter(
        Q(enrollments__user=request.user) | Q(lessons__videos__user_assignments__user=request.user)
    ).first()
    if not course: return Response({"detail":"یافت نشد"}, status=404)
    record = calculate_course_completion(request.user, course)
    return Response({"completed":record.completed, "reason":record.reason})

@extend_schema(responses=StudentSummarySerializer)
@api_view(["GET"])
def student_summary(request):
    enrollments = {enrollment.course_id: enrollment for enrollment in Enrollment.objects.filter(user=request.user).select_related("course")}
    assignments = list(VideoAssignment.objects.filter(user=request.user).select_related("video__lesson__course"))
    assigned_by_course = defaultdict(set)
    assignment_deadlines = defaultdict(list)
    for assignment in assignments:
        course_id = assignment.video.lesson.course_id
        assigned_by_course[course_id].add(assignment.video_id)
        if assignment.deadline:
            assignment_deadlines[course_id].append(assignment.deadline)
    visible_courses = list(Course.objects.filter(is_published=True).filter(
        Q(enrollments__user=request.user) | Q(lessons__videos__user_assignments__user=request.user)
    ).prefetch_related("lessons__videos").distinct().order_by("title"))
    videos = []
    visible_videos_by_course = {}
    for course in visible_courses:
        enrolled = course.id in enrollments
        allowed_ids = assigned_by_course.get(course.id, set())
        course_videos = [video for lesson in course.lessons.all() for video in lesson.videos.all()
                         if enrolled or video.id in allowed_ids]
        visible_videos_by_course[course.id] = course_videos
        videos.extend(course_videos)
    intervals_by_video = defaultdict(list)
    verified_by_video = {}
    if videos:
        segments = WatchSegment.objects.filter(session__user=request.user, session__video_id__in=[v.id for v in videos]).values_list("session__video_id", "start_second", "end_second")
        for video_id, start, end in segments:
            intervals_by_video[video_id].append((start, end))
        verified_by_video = dict(WatchSession.objects.filter(user=request.user, video_id__in=[v.id for v in videos]).values("video_id").annotate(total=Sum("verified_seconds")).values_list("video_id", "total"))
    courses = []; total_verified = 0
    for course in visible_courses:
        enrollment = enrollments.get(course.id)
        allowed_videos = set(video.id for video in visible_videos_by_course[course.id])
        video_items=[]; unique_total=duration_total=verified=0
        for lesson in course.lessons.all():
            items=[]
            for video in lesson.videos.all():
                if video.id not in allowed_videos:
                    continue
                intervals=merge_intervals(intervals_by_video.get(video.id, []))
                unique=sum(end-start for start,end in intervals)
                watched=verified_by_video.get(video.id,0) or 0
                unique_total+=unique; duration_total+=video.duration_seconds; verified+=watched
                item={"id":str(video.id),"title":video.title,"duration_seconds":video.duration_seconds,"status":video.status,"unique_seconds":round(unique),"coverage_percent":round(unique*100/max(video.duration_seconds,1))}
                items.append(item)
            if enrollment or items:
                video_items.append({"id":str(lesson.id),"title":lesson.title,"required":lesson.required,"videos":items})
        total_verified+=verified
        deadlines = assignment_deadlines.get(course.id, [])
        deadline = enrollment.deadline if enrollment else min(deadlines) if deadlines else None
        courses.append({"id":str(course.id),"title":course.title,"description":course.description,"progress_percent":round(unique_total*100/max(duration_total,1)),"verified_seconds":verified,"deadline":deadline,"lessons":video_items})
    return Response({"course_count":len(courses),"verified_seconds":total_verified,"courses":courses})

@extend_schema(responses=IdentitySerializer)
@api_view(["GET"])
def me(request):
    from .access import grants_for
    from .profile_data import profile_status
    return Response({"profile_completion":profile_status(request.user),"admin_grants":grants_for(request.user),"id":request.user.pk, "username":request.user.get_username(), "is_staff":request.user.is_staff, "is_superuser":request.user.is_superuser,"first_name":request.user.first_name,"last_name":request.user.last_name,"full_name":request.user.get_full_name()})

@extend_schema(request=LoginSerializer, responses=IdentitySerializer)
@api_view(["POST"])
@permission_classes([permissions.AllowAny])
@throttle_classes([AnonRateThrottle])
@authentication_classes([CsrfEnforcingAuthentication])
@sensitive_variables()
def login_view(request):
    form = LoginSerializer(data=request.data)
    form.is_valid(raise_exception=True)
    phone = normalize_phone_number(form.validated_data['username'])
    user = authenticate(request, username=phone or '', password=form.validated_data['password'])
    if not phone or not user:
        return Response({'detail':'شماره تلفن یا گذرواژه درست نیست.'},status=400)
    login(request, user)
    AuditLog.objects.create(actor=user, action='password_login', object_type='auth.User', object_id=str(user.pk))
    return Response({
        'id':user.pk,'username':user.username,'first_name':user.first_name,'last_name':user.last_name,
        'full_name':user.get_full_name(),'is_staff':user.is_staff,'is_superuser':user.is_superuser,
    })

@extend_schema(request=None, responses={204: None})
@api_view(["POST"])
def logout_view(request):
    logout(request); return Response(status=204)

@extend_schema(request=StartSerializer, responses={201: WatchStartResponse})
@api_view(["POST"])
def watch_start(request):
    data = StartSerializer(data=request.data); data.is_valid(raise_exception=True)
    with transaction.atomic():
        # Locking the account serializes concurrent start requests for the same learner.
        account = get_user_model().objects.select_for_update().get(pk=request.user.pk)
        stale_before = timezone.now() - timedelta(seconds=60)
        stale = WatchSession.objects.filter(user=account, status=WatchSession.Status.ACTIVE).filter(
            Q(last_heartbeat_at__lt=stale_before) | Q(last_heartbeat_at__isnull=True, started_at__lt=stale_before)
        )
        stale_ids = list(stale.values_list("id", flat=True))
        if stale_ids:
            WatchEvent.objects.bulk_create([
                WatchEvent(session_id=session_id, idempotency_key=uuid.uuid4(), kind="session_end", metadata={"reason":"heartbeat_timeout"})
                for session_id in stale_ids
            ])
        stale.update(status=WatchSession.Status.FINISHED, ended_at=timezone.now())
        video = Video.objects.select_related("lesson__course").filter(pk=data.validated_data["video_id"], status=Video.Status.READY, lesson__course__is_published=True).first()
        if not video or not (Enrollment.objects.filter(user=account, course=video.lesson.course).exists()
                or VideoAssignment.objects.filter(user=account, video=video).exists()):
            return Response({"detail":"دسترسی مجاز نیست"}, status=404)
        if WatchSession.objects.filter(user=account, status=WatchSession.Status.ACTIVE).count() >= 2:
            return Response({"detail":"حداکثر دو نشست فعال مجاز است"}, status=409)
        session = WatchSession.objects.create(user=account, video=video)
        WatchEvent.objects.create(session=session, idempotency_key=uuid.uuid4(), kind="session_start")
    return Response({"session_id":session.id, "video_id":video.id, "duration":video.duration_seconds, "heartbeat_interval":settings.WATCH_HEARTBEAT_SECONDS, "playback_url":f"/api/watch/stream/{session.id}/"}, status=201)

@extend_schema(responses={200: OpenApiTypes.BINARY})
@api_view(["GET"])
def watch_stream(request, session_id):
    session = WatchSession.objects.select_related("video", "video__lesson__course").filter(
        pk=session_id, user=request.user, status=WatchSession.Status.ACTIVE,
        video__status=Video.Status.READY, video__lesson__course__is_published=True,
    ).filter(Q(video__lesson__course__enrollments__user=request.user) |
             Q(video__user_assignments__user=request.user)).distinct().first()
    if not session: return Response({"detail":"دسترسی مجاز نیست"}, status=404)
    key = PurePosixPath(session.video.storage_key)
    if (key.is_absolute() or not key.parts or any(part in ("", ".", "..") for part in key.parts)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", session.video.storage_key)):
        return Response({"detail":"مسیر رسانه نامعتبر است"}, status=404)
    if settings.DEBUG:
        root = Path(settings.VIDEO_ROOT).resolve()
        media_path = (root / str(key)).resolve()
        if not media_path.is_relative_to(root) or not media_path.is_file():
            return Response({"detail":"فایل ویدیو یافت نشد"}, status=404)
        response = FileResponse(media_path.open("rb"), content_type=session.video.mime_type)
        response["Content-Length"] = str(media_path.stat().st_size)
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
    response = HttpResponse(content_type=session.video.mime_type)
    response["X-Accel-Redirect"] = "/_private_video/" + str(key)
    response["Cache-Control"] = "private, no-store"
    return response

@extend_schema(request=HeartbeatSerializer, responses=HeartbeatResponse)
@api_view(["POST"])
@throttle_classes([UserRateThrottle])
def watch_heartbeat(request):
    data = HeartbeatSerializer(data=request.data); data.is_valid(raise_exception=True)
    try: result = heartbeat(user=request.user, session_id=data.validated_data["session_id"], key=data.validated_data["idempotency_key"], position=data.validated_data["position"], playing=data.validated_data["playing"], playback_rate=data.validated_data["playback_rate"])
    except WatchSession.DoesNotExist: return Response({"detail":"نشست یافت نشد"}, status=404)
    except ValueError as exc: return Response({"detail":str(exc)}, status=409)
    return Response(result)

@extend_schema(request=EventSerializer, responses={201: EventResponse, 200: EventResponse})
@api_view(["POST"])
def watch_event(request):
    data = EventSerializer(data=request.data); data.is_valid(raise_exception=True)
    d = data.validated_data
    session = WatchSession.objects.filter(pk=d["session_id"], user=request.user, status=WatchSession.Status.ACTIVE).first()
    if not session: return Response({"detail":"نشست یافت نشد"}, status=404)
    event, created = WatchEvent.objects.get_or_create(session=session, idempotency_key=d["idempotency_key"], defaults={"kind":d["kind"], "position":d.get("position")})
    if d["kind"] == "session_end":
        session.status=WatchSession.Status.FINISHED; session.ended_at=timezone.now(); session.save(update_fields=["status","ended_at"])
    if d["kind"] == "visibility_hidden": session.last_playing=False; session.save(update_fields=["last_playing"])
    return Response({"accepted":created}, status=201 if created else 200)

@extend_schema(responses=WatchProgressResponse)
@api_view(["GET"])
def watch_progress(request):
    video_id = request.query_params.get("video_id")
    video = Video.objects.filter(pk=video_id).filter(
        Q(lesson__course__enrollments__user=request.user) | Q(user_assignments__user=request.user)
    ).distinct().first()
    if not video: return Response({"detail":"یافت نشد"}, status=404)
    intervals = coverage_for_video(video, request.user)
    unique = sum(end-start for start,end in intervals)
    total = WatchSession.objects.filter(user=request.user, video=video).aggregate(n=Sum("verified_seconds"))["n"] or 0
    return Response({"video_id":video.id, "unique_seconds":unique, "unique_percent":round(unique*100/max(video.duration_seconds,1),1), "verified_playback_seconds":total, "intervals":intervals})

@extend_schema(responses=WatchHistorySerializer(many=True))
@api_view(["GET"])
def watch_history(request):
    rows = WatchSession.objects.filter(user=request.user).select_related("video").order_by("-started_at")[:100]
    return Response([{"id":r.id,"video":r.video.title,"started_at":r.started_at,"ended_at":r.ended_at,"verified_seconds":r.verified_seconds,"status":r.status} for r in rows])

@api_view(["GET","POST"])
@permission_classes([ScopedAdmin])
def admin_scripts(request):
    if request.method=="GET":
        manager=Script.all_objects if request.query_params.get("include_archived")=="1" else Script.objects
        scripts=manager.prefetch_related("resources","assignments")
        return Response([_script_payload(s) | {"assignment_count":s.assignments.count()} for s in scripts])
    data=ScriptInput(data=request.data);data.is_valid(raise_exception=True)
    if data.validated_data.get('learning_policy',{}).get('exam_minutes'):
        return Response({'detail':'برای تعیین زمان اختصاصی، ابتدا آزمون را به اسکریپت اضافه کنید.'},status=400)
    script=Script.objects.create(**data.validated_data)
    AuditLog.objects.create(actor=request.user,action="script_created",object_type="script",object_id=str(script.pk),metadata={"title":script.title})
    return Response(_script_payload(script) | {"assignment_count":0},status=201)

@api_view(["GET","PATCH","DELETE"])
@permission_classes([ScopedAdmin])
@transaction.atomic
def admin_script_detail(request,script_id):
    script=get_object_or_404(Script.all_objects.select_for_update(),pk=script_id)
    if script.archived_at:
        if request.method=='DELETE':return Response(status=204)
        if request.method=='PATCH' and request.data=={'restore':True}:
            script.archived_at=None
            script.save(update_fields=['archived_at'])
            AuditLog.objects.create(actor=request.user,action='script_restored',object_type='script',object_id=str(script.pk),metadata={'title':script.title})
            return Response(_script_payload(script) | {'assignment_count':script.assignments.count()})
        if request.method=='PATCH':return Response({'detail':'ابتدا اسکریپت را از بخش حذف‌شده‌ها بازیابی کنید.'},status=409)
        return Response(_script_payload(script) | {'assignment_count':script.assignments.count()})
    if request.method=="DELETE":
        if script.assignments.exists() or ScriptResource.all_objects.filter(script=script,archived_at__isnull=False).exists():
            if script.is_published:return Response({'detail':'ابتدا اسکریپت را پیش‌نویس کنید؛ سپس می‌توانید آن را با حفظ تمام نتایج حذف کنید.'},status=409)
            from .script_archive import archive_script
            archive_script(script,request.user)
            return Response(status=204)
        from .models import QuizAttempt
        if QuizAttempt.objects.filter(assignment__script=script).exists():return Response({"detail":"این مسیر سابقه آزمون دارد؛ برای حفظ نتایج آن را از انتشار خارج کنید."},status=409)
        keys=list(script.resources.exclude(storage_key="").values_list("storage_key",flat=True))
        AuditLog.objects.create(actor=request.user,action="script_deleted",object_type="script",object_id=str(script.pk),metadata={"title":script.title,"assignment_count":script.assignments.count()})
        script.delete()
        for key in keys: transaction.on_commit(lambda key=key:delete_unused_file(key))
        return Response(status=204)
    if request.method=="PATCH":
        data=ScriptInput(data=request.data,partial=True);data.is_valid(raise_exception=True)
        exam_ids=set(data.validated_data.get('learning_policy',{}).get('exam_minutes',{}))
        valid_exams={str(pk) for pk in ScriptResource.all_objects.filter(script=script,kind='test').values_list('pk',flat=True)}
        if exam_ids-valid_exams:return Response({'detail':'آزمون انتخاب‌شده متعلق به این اسکریپت نیست.'},status=400)
        for key,value in data.validated_data.items():
            if key == 'learning_policy':
                value = {**script.learning_policy, **value}
            setattr(script,key,value)
        script.save()
        if 'learning_policy' in data.validated_data:
            from .daily_stage_targets import synchronize
            for member in script.assignments.select_for_update():
                member.script = script
                synchronize(member)
        if 'include_new_stages' in data.validated_data.get('learning_policy',{}):
            from .script_curriculum import sync_assignments
            sync_assignments(script)
        AuditLog.objects.create(actor=request.user,action="script_updated",object_type="script",object_id=str(script.pk),metadata={"changed_fields":list(data.validated_data)})
    return Response(_script_payload(script) | {"assignment_count":script.assignments.count()})

@api_view(["POST"])
@permission_classes([ScopedAdmin])
@transaction.atomic
def admin_script_clone(request,script_id):
    source=get_object_or_404(Script.objects.select_for_update(),pk=script_id)
    title=request.data.get("title",source.title[:180]+" (نسخه جدید)")
    data=ScriptInput(data={"title":title,"description":source.description,"is_published":False});data.is_valid(raise_exception=True)
    script=Script.objects.create(**data.validated_data, learning_policy=source.learning_policy)
    cloned_times={}
    for index,original in enumerate(source.resources.filter(parent__isnull=True)):
        copy=ScriptResource.objects.create(script=script,title=original.title,kind=original.kind,telegram_config=original.telegram_config,ordering=index,required=original.required,estimated_seconds=original.estimated_seconds,text_content=original.text_content,storage_key=original.storage_key,mime_type=original.mime_type,file_size=original.file_size,quiz=original.quiz,quiz_time_limit_seconds=original.quiz_time_limit_seconds,source_duration_seconds=original.source_duration_seconds)
        if str(original.pk) in source.learning_policy.get('exam_minutes',{}):cloned_times[str(copy.pk)]=source.learning_policy['exam_minutes'][str(original.pk)]
        for child in original.children.all():
            ScriptResource.objects.create(script=script,parent=copy,title=child.title,kind=child.kind,ordering=child.ordering,estimated_seconds=child.estimated_seconds,text_content=child.text_content,storage_key=child.storage_key,mime_type=child.mime_type,file_size=child.file_size,source_duration_seconds=child.source_duration_seconds)
    if 'exam_minutes' in script.learning_policy:
        script.learning_policy={**script.learning_policy,'exam_minutes':cloned_times};script.save(update_fields=['learning_policy'])
    AuditLog.objects.create(actor=request.user,action="script_cloned",object_type="script",object_id=str(script.pk),metadata={"source_script_id":str(source.pk)})
    return Response(_script_payload(script) | {"assignment_count":0},status=201)

@api_view(["POST"])
@permission_classes([ScopedAdmin])
@transaction.atomic
def admin_script_resource_create(request,script_id):
    script=get_object_or_404(Script.objects.select_for_update(),pk=script_id)
    data=ResourceInput(data=request.data);data.is_valid(raise_exception=True)
    assigned = script.assignments.exists()
    if assigned and 'ordering' in data.validated_data:
        return Response({'detail': 'مرحله جدید باید به انتهای مسیر تخصیص‌یافته افزوده شود.'}, status=409)
    from .script_curriculum import freeze_before_addition, sync_assignments
    freeze_before_addition(script)
    resource,_=data.save_resource(script)
    from .script_policy import policy_for
    if assigned and policy_for(script)['include_new_stages']:
        sync_assignments(script)
    AuditLog.objects.create(actor=request.user,action="script_resource_created",object_type="script_resource",object_id=str(resource.pk),metadata={"script":str(script.pk),"kind":resource.kind})
    return Response({"id":str(resource.pk),"title":resource.title,"kind":resource.kind,"ordering":resource.ordering},status=201)

@api_view(["PATCH","DELETE"])
@permission_classes([ScopedAdmin])
@transaction.atomic
def admin_script_resource_detail(request,resource_id):
    resource=get_object_or_404(ScriptResource,pk=resource_id,parent__isnull=True)
    script=get_object_or_404(Script.objects.select_for_update(),pk=resource.script_id)
    resource.refresh_from_db()
    if request.method=='DELETE' and script.assignments.exists():return Response({'detail':'حذف مرحله تخصیص‌یافته مجاز نیست.'},status=409)
    from .script_updates import defer_update, signature, prepare_update, preserve_updated_progress
    from .models import QuizAttempt
    assignments=list(script.assignments.select_for_update().filter(ended_at__isnull=True))
    before=signature(resource)
    old_states={p.assignment_id:p.state for p in resource.progress.all()}

    if request.method=="PATCH":
        data=ResourceInput(resource,data=request.data,partial=True);data.is_valid(raise_exception=True)
        if script.assignments.exists() and data.validated_data.get('ordering',resource.ordering)!=resource.ordering:return Response({'detail':'ترتیب مراحل تخصیص‌یافته قابل تغییر نیست.'},status=409)
        active_attempts = dict(QuizAttempt.objects.filter(
            assignment__script=script, finished_at__isnull=True,
        ).values_list('assignment_id', 'resource_id'))
        if resource.pk in active_attempts.values() and data.validated_data.get('kind', resource.kind) != 'test':
            return Response({'detail':'هنگام برگزاری آزمون می‌توانید پرسش‌ها را ویرایش کنید. تغییر نوع مرحله پس از پایان آزمون ممکن است.'}, status=409)
        preserve_progress = data.validated_data.get('preserve_progress', False)
        resource,old_key=data.save_resource(script)
        if old_key: transaction.on_commit(lambda:delete_unused_file(old_key))
        changed = signature(resource) != before
        AuditLog.objects.create(
            actor=request.user, action="script_step_revised" if assignments and changed else "script_resource_updated",
            object_type="script_resource", object_id=str(resource.pk),
            metadata={"script":str(script.pk), "changed_fields":[key for key in data.validated_data if key != 'preserve_progress'],
                      "preserve_progress":preserve_progress},
        )
        if changed and preserve_progress:
            preserve_updated_progress(resource, assignments, old_states)
        elif changed:
            prepare_update(resource,[a for a in assignments if a.pk not in active_attempts],old_states)
            for assignment in assignments:
                if assignment.pk in active_attempts:
                    defer_update(assignment, resource)
        return Response({"id":str(resource.pk),"title":resource.title})
    key=resource.storage_key
    if str(resource.pk) in script.learning_policy.get('exam_minutes',{}):
        script.learning_policy={**script.learning_policy,'exam_minutes':{key:value for key,value in script.learning_policy['exam_minutes'].items() if key!=str(resource.pk)}}
        script.save(update_fields=['learning_policy'])
    resource.delete()
    transaction.on_commit(lambda:delete_unused_file(key))
    AuditLog.objects.create(actor=request.user,action="script_resource_deleted",object_type="script_resource",object_id=str(resource_id),metadata={"script":str(script.pk)})
    return Response(status=204)

@api_view(['GET'])
@permission_classes([ScopedAdmin])
def admin_script_teams(request,script_id):
    from .personnel_models import Team
    script=get_object_or_404(Script,pk=script_id)
    eligible=Q(memberships__ended_at__isnull=True,memberships__user__is_active=True)
    teams=Team.objects.filter(active=True,deleted_at__isnull=True).annotate(
        eligible_count=Count('memberships__user',filter=eligible,distinct=True),
        already_count=Count('memberships__user',filter=eligible&Q(memberships__user__script_assignments__script=script),distinct=True))
    return Response([{'id':team.pk,'name':team.name,'eligible':team.eligible_count,'already_assigned':team.already_count,'new_members':team.eligible_count-team.already_count} for team in teams])

@api_view(["POST"])
@permission_classes([ScopedAdmin])
@transaction.atomic
def admin_script_assign(request, script_id):
    from rest_framework import serializers
    from .personnel_models import Team,TeamMembership
    class Input(serializers.Serializer):
        user_ids=serializers.ListField(child=serializers.IntegerField(min_value=1),allow_empty=False,required=False)
        team_id=serializers.IntegerField(min_value=1,required=False)
        def validate(self,attrs):
            if ('team_id' in attrs)==('user_ids' in attrs):raise serializers.ValidationError('فقط یک تیم یا فهرست اعضا را انتخاب کنید.')
            return attrs
    values=Input(data=request.data);values.is_valid(raise_exception=True);values=values.validated_data
    script=get_object_or_404(Script.objects.select_for_update(),pk=script_id)
    if not script.resources.exists():return Response({"detail":"ابتدا منابع اسکریپت را اضافه کنید."},status=400)
    team=None
    if 'team_id' in values:
        if not script.is_published:return Response({'detail':'ابتدا اسکریپت را منتشر کنید.'},status=400)
        team=get_object_or_404(Team.objects.select_for_update(),pk=values['team_id'],active=True,deleted_at__isnull=True)
        ids=list(TeamMembership.objects.filter(team=team,ended_at__isnull=True).values_list('user_id',flat=True))
    else:ids=list(set(values['user_ids']))
    users=list(get_user_model().objects.select_for_update().filter(pk__in=ids,is_active=True).order_by('pk'))
    if team:
        # Transfers away can lock the user without locking the original team.
        # Recheck membership in a fresh query after acquiring all user locks.
        current=set(TeamMembership.objects.filter(team=team,user_id__in=[u.pk for u in users],ended_at__isnull=True).values_list('user_id',flat=True))
        users=[u for u in users if u.pk in current]
        if not users:return Response({'detail':'این تیم عضو فعال قابل تخصیص ندارد.'},status=400)
    elif len(ids)!=len(users):return Response({'user_ids':['حساب نامعتبر یا فردی با وضعیت «پایان همکاری» انتخاب شده است.']},status=400)
    resources=list(script.resources.filter(parent__isnull=True).prefetch_related('children'))
    new_count=0
    for user in users:
        assignment,created=ScriptAssignment.objects.get_or_create(script=script,user=user,defaults={'assigned_by':request.user})
        if created:
            from .script_notifications import queue_assignment_notification
            queue_assignment_notification(assignment,request.user)
            new_count+=1;progress=[]
            for i,resource in enumerate(resources):
                progress.append(ScriptResourceProgress(assignment=assignment,resource=resource,state='available' if i==0 else 'locked'))
                progress.extend(ScriptResourceProgress(assignment=assignment,resource=child,state='available' if i==0 and index==0 else 'locked') for index,child in enumerate(resource.children.all()))
            ScriptResourceProgress.objects.bulk_create(progress,batch_size=500)
    metadata={'staff_count':len(users),'assigned':new_count,'already_assigned':len(users)-new_count}
    if team:metadata.update(team_id=team.pk,team_name=team.name)
    AuditLog.objects.create(actor=request.user,action='script_assigned',object_type='script',object_id=str(script.pk),metadata=metadata)
    return Response({'assigned':new_count,'already_assigned':len(users)-new_count,**({'team_id':team.pk,'eligible':len(users)} if team else {})},status=200)

@api_view(["GET"])
@permission_classes([ScopedAdmin])
def admin_script_recipients(request):
    users=get_user_model().objects.filter(is_active=True).order_by('pk')
    paginator=MemberPagination()
    page=paginator.paginate_queryset(users,request)
    return paginator.get_paginated_response([{'id':u.pk,'username':u.username,'first_name':u.first_name,'last_name':u.last_name,'is_active':u.is_active,'is_staff':u.is_staff} for u in page])

@api_view(["GET"])
@permission_classes([ScopedAdmin])
def admin_script_performance(request):
    from .access import allowed
    from .script_updates import exemptions, review_root, revision
    can_exempt = allowed(request.user, 'training', write=True)
    rows=[]
    qs=ScriptAssignment.objects.select_related("script","user").prefetch_related("progress__resource")
    if request.query_params.get("script_id"):
        try: script_id=uuid.UUID(request.query_params["script_id"])
        except (TypeError,ValueError): return Response({"detail":"شناسه اسکریپت نامعتبر است."},status=400)
        qs=qs.filter(script_id=script_id)
    for assignment in qs:
        review = review_root(assignment) if can_exempt and not assignment.ended_at else None
        pending_test = {'id':str(review.pk), 'title':review.title, 'revision':revision(review)} if review and review.kind == 'test' else None
        exempted = exemptions(assignment)
        rows.append({"assignment_id":str(assignment.pk),"script_id":str(assignment.script_id),"script_title":assignment.script.title,"user_id":assignment.user_id,"phone_number":assignment.user.username,"staff_name":" ".join(x for x in (assignment.user.first_name,assignment.user.last_name) if x) or assignment.user.username,"outcome":assignment.outcome,"ended_at":assignment.ended_at,"assigned_at":assignment.assigned_at.isoformat(),**_script_rating(assignment),"pending_test_review":pending_test,"resources":[{"title":p.resource.title,"kind":p.resource.kind,"state":p.state,"page_seconds":math.ceil(max(p.page_seconds,p.engaged_seconds)),"engaged_seconds":round(p.engaged_seconds),"quiz_score":p.quiz_score,"review_exempted":str(p.resource_id) in exempted} for p in assignment.progress.all()]})
    return Response(rows)

@api_view(["POST"])
@permission_classes([ScopedAdmin])
@transaction.atomic
def admin_exempt_test_review(request, assignment_id, resource_id):
    from collections.abc import Mapping
    from .script_updates import exempt_test_review, exemptions, review_root, revision

    requested_revision = request.data.get('revision') if isinstance(request.data, Mapping) else None
    if type(requested_revision) is not int or requested_revision < 1:
        return Response({'detail':'نسخه آزمون معتبر نیست.'}, status=400)
    script_id = get_object_or_404(ScriptAssignment, pk=assignment_id).script_id
    get_object_or_404(Script.objects.select_for_update(), pk=script_id)
    assignment = get_object_or_404(ScriptAssignment.objects.select_for_update(), pk=assignment_id)
    progress = get_object_or_404(
        assignment.progress.select_related('resource'), resource_id=resource_id,
        resource__script_id=script_id, resource__parent__isnull=True, resource__kind='test',
    )
    if revision(progress.resource) != requested_revision:
        return Response({'detail':'نسخه آزمون تغییر کرده است. فهرست اعضا را به‌روزرسانی کنید.'}, status=409)
    if exemptions(assignment).get(str(resource_id)) == requested_revision:
        return Response(status=204)
    if assignment.ended_at or review_root(assignment) != progress.resource:
        return Response({'detail':'این آزمون در انتظار بازبینی این عضو نیست.'}, status=409)
    if assignment.quiz_attempts.filter(finished_at__isnull=True).exists():
        return Response({'detail':'عضو آزمون فعالی دارد. پس از پایان آزمون دوباره تلاش کنید.'}, status=409)

    now = timezone.now()
    exempt_test_review(assignment, progress, requested_revision, request.user, now)
    _advance_script_stage(assignment, progress.resource, now)
    return Response(status=204)

@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def staff_scripts(request):
    assignments=ScriptAssignment.objects.filter(user=request.user,script__is_published=True).select_related("script").prefetch_related("script__resources","progress")
    return Response([{**_script_payload(a.script,assignment=a),"performance":_script_rating(a)} for a in assignments])

@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def staff_script_file(request, resource_id):
    resource=get_object_or_404(ScriptResource,pk=resource_id)
    from .access import allowed
    if not (request.user.is_staff and allowed(request.user,'training')):
        if request.user.is_staff:
            assignment=ScriptAssignment.objects.filter(script=resource.script,user=request.user,script__is_published=True).first()
            if not assignment:return Response({'detail':'دسترسی مشاهده آموزش را ندارید.'},status=403)
        else:
            assignment=get_object_or_404(ScriptAssignment,script=resource.script,user=request.user,script__is_published=True)
        from .script_visibility import can_view
        if not can_view(assignment,resource):return Response({'detail':'این مرحله خارج از محدوده دسترسی شماست.'},status=403)
        progress=ScriptResourceProgress.objects.filter(assignment=assignment,resource=resource).first()
        if not progress or progress.state==ScriptResourceProgress.State.LOCKED: return Response({"detail":"این منبع هنوز در دسترس نیست."},status=403)
    from .models import LibraryFile
    asset=LibraryFile.objects.filter(storage_key=resource.storage_key).first() if resource.storage_key else None
    from .iranhls import is_asset, player_frame
    if is_asset(asset):return player_frame(asset)
    if asset and asset.remote_url:
        from .download_library import approved_url,DownloadError
        from django.http import HttpResponseRedirect
        try:
            if resource.kind in ('video', 'audio'):
                from .download_library import open_media_download
                byte_range = request.headers.get('Range')
                if byte_range:
                    byte_range = byte_range.strip()
                    match = re.fullmatch(r'bytes=([0-9]{0,20})-([0-9]{0,20})', byte_range)
                    if not match or not any(match.groups()):
                        return Response(status=416)
                upstream = open_media_download(asset.remote_url, byte_range) if byte_range else open_media_download(asset.remote_url)
                from .resource_formats import file_metadata
                mime = file_metadata(asset.name, resource.mime_type)[1]
                if upstream.status == 416:
                    response = HttpResponse(status=416)
                    upstream.close()
                else:
                    response = FileResponse(upstream, content_type=mime, status=upstream.status)
                    response['X-Accel-Buffering'] = 'no'
                if upstream.headers.get('Content-Range'):
                    response['Content-Range'] = upstream.headers['Content-Range']
                if upstream.status in (206, 416) or upstream.headers.get('Accept-Ranges') == 'bytes':
                    response['Accept-Ranges'] = 'bytes'
                length = upstream.headers.get('Content-Length', '')
                if upstream.status != 416 and length.isdecimal():
                    response['Content-Length'] = length
                response['X-Content-Type-Options'] = 'nosniff'
                response['Content-Security-Policy'] = 'sandbox'
            else:
                response = HttpResponseRedirect(approved_url(asset.remote_url))
            response['Cache-Control'] = 'private, no-store'
            return response
        except (DownloadError, ValueError) as error:
            return Response({'detail': str(error)}, status=502)
    from pathlib import Path as _Path
    path=(_Path(settings.VIDEO_ROOT)/resource.storage_key).resolve(); root=_Path(settings.VIDEO_ROOT).resolve()
    if not resource.storage_key or root not in path.parents or not path.is_file(): return Response(status=404)
    from .resource_formats import preview_kind
    from django.utils.http import content_disposition_header
    inline=preview_kind(asset.name if asset else path.name,resource.mime_type) in ('video','audio','image','pdf')
    response_mime=resource.mime_type if inline else 'application/octet-stream'
    if resource.kind in ('video', 'audio'):
        response = _local_media_response(path, response_mime, request.headers.get('Range'))
    else:
        response = FileResponse(path.open("rb"), content_type=response_mime)
    response["Content-Disposition"] = content_disposition_header(not inline,asset.name if asset else path.name)
    response["Accept-Ranges"] = "bytes"
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    response["Content-Security-Policy"] = "sandbox"
    response["X-Frame-Options"] = "SAMEORIGIN"
    return response

def _advance_script_stage(assignment,resource,now):
    if resource.parent_id:
        remaining=assignment.progress.filter(resource__parent_id=resource.parent_id).exclude(state='completed').order_by('resource__ordering','resource__id').first()
        if remaining:
            if remaining.state=='locked':remaining.state='available';remaining.save(update_fields=['state'])
            return
        assignment.progress.filter(resource_id=resource.parent_id).update(state='completed',completed_at=now)
    from .script_updates import finish_review, review_root, retry_stages
    if finish_review(assignment,resource):return
    retry_ids=retry_stages(assignment,review_root(assignment))
    locked=assignment.progress.filter(state='locked',resource__parent__isnull=True,resource__archived_at__isnull=True)
    if retry_ids:
        retry_rows = {str(row.resource_id): row for row in locked.filter(resource_id__in=retry_ids)}
        next_progress = next((retry_rows[key] for key in retry_ids if key in retry_rows), None)
    else:
        next_progress=locked.order_by('resource__ordering','resource__id').first()
    if not next_progress and not assignment.progress.filter(resource__parent__isnull=True,resource__archived_at__isnull=True).exclude(state='completed').exists():
        from .script_results import finalize_assignment
        finalize_assignment(assignment,'completed',now)
    if next_progress:
        next_progress.state='available';next_progress.save(update_fields=['state'])
        first=assignment.progress.filter(resource__parent_id=next_progress.resource_id).order_by('resource__ordering','resource__id').first()
        if first and first.state=='locked':first.state='available';first.save(update_fields=['state'])

@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def staff_script_activity(request, assignment_id, resource_id):
    # Network metadata reads must not hold assignment/database write locks.
    action=str(request.data.get('action','heartbeat'))
    if action in ('open','complete'):
        progress=get_object_or_404(ScriptResourceProgress.objects.select_related('resource'),assignment_id=assignment_id,assignment__user=request.user,assignment__script__is_published=True,resource_id=resource_id)
        from .script_visibility import can_view
        if not can_view(progress.assignment,progress.resource):return Response({'detail':'این مرحله خارج از محدوده دسترسی شماست.'},status=403)
        if not progress.assignment.ended_at and progress.state!='locked' and progress.resource.kind in ('video','audio') and not (action=='complete' and progress.state=='completed'):
            from .media_duration import sync_resource_duration, DurationError
            try:sync_resource_duration(progress.resource)
            except DurationError:return Response({'detail':'مدت منبع قابل خواندن نیست. اتصال یا فایل منبع را بررسی و دوباره تلاش کنید.'},status=503)
    return _record_script_activity(request,assignment_id,resource_id)


def _media_progress_reply(assignment,progress):
    from .script_results import terminal_reply
    from .script_updates import revision
    return {'state':progress.state,'position_seconds':progress.position_seconds,'position_saved_at':progress.position_saved_at,
            'resume_revision':(assignment.progress.aggregate(total=Sum('failed_attempts'))['total'] or 0)+max(revision(progress.resource), assignment.result_snapshot.get('admin_restart_revision', 0))*1000000,'server_now':timezone.now(),
            'engaged_seconds':progress.engaged_seconds,'page_seconds':progress.page_seconds,'performance':_script_rating(assignment),
            'minimum_seconds':progress.resource.source_duration_seconds*.8 if progress.resource.source_duration_seconds is not None else (progress.resource.estimated_seconds*80+99)//100,
            'estimated_seconds':progress.resource.estimated_seconds,**terminal_reply(assignment)}

@transaction.atomic
def _record_script_activity(request, assignment_id, resource_id):
    script_id=get_object_or_404(ScriptAssignment,pk=assignment_id,user=request.user).script_id
    get_object_or_404(Script.objects.select_for_update(),pk=script_id)
    assignment=get_object_or_404(ScriptAssignment.objects.select_for_update(),pk=assignment_id,user=request.user,script__is_published=True)
    progress=get_object_or_404(ScriptResourceProgress.objects.select_for_update().select_related("resource"),assignment=assignment,resource_id=resource_id)
    from .script_visibility import can_view
    if not can_view(assignment,progress.resource):return Response({'detail':'این مرحله خارج از محدوده دسترسی شماست.'},status=403)
    from .script_updates import review_root,revision,retry_stages
    action_name=str(request.data.get("action","heartbeat"))
    current_revision=max(revision(progress.resource), assignment.result_snapshot.get('admin_restart_revision', 0))
    if current_revision and request.data.get('content_revision')!=current_revision:
        continuing_attempt = (
            progress.resource.kind == 'test' and action_name != 'quiz_start'
            and assignment.quiz_attempts.filter(resource=progress.resource, finished_at__isnull=True).exists()
        )
        if not continuing_attempt:
            return Response({'detail':'این مرحله به‌روزرسانی شده است. صفحه را تازه کنید و نسخه جدید را مرور کنید.'},status=409)
    if action_name in ('complete','skip','quiz_start','quiz_defer'):
        from .telegram_steps import require_verified
        require_verified(request.user,progress.resource)
        if progress.resource.parent_id:
            require_verified(request.user,progress.resource.parent)
    root=review_root(assignment)
    retry_ids=retry_stages(assignment,root)
    if root and not retry_ids and request.data.get('action')=='skip':return Response({'detail':'مرحله به‌روزرسانی‌شده باید دوباره مرور شود و قابل رد کردن نیست.'},status=400)
    if root and str(progress.resource.parent_id or progress.resource_id) not in (retry_ids or [str(root.pk)]):return Response({'detail':'ابتدا مرحله به‌روزرسانی‌شده را مرور کنید.'},status=409)
    if action_name=='skip' and progress.resource.kind=='test':
        return Response({'detail':'آزمون قابل رد کردن نیست؛ باید آن را با موفقیت بگذرانید.'},status=400)
    if progress.resource.kind=='test':
        from .quiz_flow import quiz_activity
        return quiz_activity(request,assignment,progress)
    from .script_results import terminal_reply
    from .models import QuizAttempt
    if QuizAttempt.objects.filter(assignment=assignment,finished_at__isnull=True).exists() and action_name not in ('close','visibility_hidden','visibility_visible'):
        return Response({'detail':'ابتدا آزمون فعال را به پایان برسانید.'},status=409)
    reviewing=bool(assignment.ended_at and assignment.outcome=='completed')
    if assignment.ended_at and assignment.outcome=='failed':
        if action_name in ('heartbeat','close','visibility_hidden','visibility_visible'):
            return Response({'state':progress.state,**terminal_reply(assignment)})
        return Response({'detail':'این مسیر پس از دو تلاش ناموفق پایان یافته است. نتیجه در پرونده شما ثبت شده است.',**terminal_reply(assignment)},status=409)
    if progress.state==ScriptResourceProgress.State.LOCKED: return Response({"detail":"این مرحله هنوز قفل است."},status=403)
    if action_name=='skip':
        from .script_policy import policy_for
        if not policy_for(assignment.script, assignment)['allow_skip']:
            return Response({'detail':'عبور از مراحل در تنظیمات این اسکریپت غیرفعال است.'},status=403)
        if request.data.get('confirmed') is not True:
            return Response({'detail':'برای عبور از آموزش، تأیید شما الزامی است.'},status=400)
        if not assignment.acknowledged_at:
            return Response({'detail':'ابتدا راهنمای مسیر را تأیید کنید.'},status=400)
        if progress.state=='completed':return Response(_media_progress_reply(assignment,progress))
        children=list(assignment.progress.select_related('resource').filter(resource__parent_id=progress.resource_id))
        if any(child.resource.kind=='test' for child in children):
            return Response({'detail':'مرحله دارای آزمون قابل رد کردن نیست.'},status=400)
        now=timezone.now()
        for row in [progress,*children]:
            if row.state=='completed':continue
            row.state='completed';row.completed_at=now;row.last_heartbeat_at=None;row.last_page_heartbeat_at=None
            row.save(update_fields=['state','completed_at','last_heartbeat_at','last_page_heartbeat_at'])
            ScriptActivityEvent.objects.create(assignment=assignment, resource=row.resource, action='skip', metadata={
                'confirmed': True, 'reason': 'already_known', 'stage_id': str(progress.resource_id),
                'resource_title': row.resource.title, 'resource_kind': row.resource.kind,
                'parent_title': row.resource.parent.title if row.resource.parent_id else None,
            })
        _advance_script_stage(assignment,progress.resource,now)
        return Response(_media_progress_reply(assignment,progress))
    if progress.resource.kind=='collection':return Response({'detail':'زیرمنابع این مرحله را به‌ترتیب تکمیل کنید.'},status=400)
    if progress.resource.parent_id:
        ScriptResourceProgress.objects.filter(assignment=assignment,resource_id=progress.resource.parent_id,state='available').update(state='in_progress')
    if action_name == "complete" and progress.resource.kind == "test":
        return Response({"detail":"برای تکمیل این مرحله باید آزمون را بگذرانید."}, status=400)
    if action_name == "quiz_submit" and progress.resource.kind != "test":
        return Response({"detail":"این مرحله آزمون نیست."}, status=400)
    try:
        raw_position = float(request.data.get("position_seconds", progress.position_seconds) or 0)
        if not math.isfinite(raw_position) or raw_position < 0: raise ValueError()
        position = min(10_000_000, raw_position)
    except (TypeError, ValueError, OverflowError):
        return Response({"detail":"موقعیت پخش معتبر نیست."}, status=400)
    if progress.state == ScriptResourceProgress.State.COMPLETED and action_name in {"complete", "quiz_submit"}:
        return Response({"state":progress.state,"score":progress.quiz_score,"passed":True,
            "engaged_seconds":progress.engaged_seconds,"performance":_script_rating(assignment)})
    session_id = request.data.get('session_id')
    sequence=request.data.get('sequence')
    if sequence is not None and (type(sequence) is not int or not 1<=sequence<=9_007_199_254_740_991 or not session_id):
        return Response({'detail':'ترتیب رویداد معتبر نیست.'},status=400)
    if session_id:
        try:token=uuid.UUID(str(session_id))
        except (ValueError,TypeError):return Response({'detail':'شناسه نشست نامعتبر است.'},status=400)
        if action_name=='open' and assignment.tracking_token!=token:
            assignment.tracking_token=token;assignment.tracking_sequence=0
            assignment.save(update_fields=['tracking_token','tracking_sequence'])
        elif assignment.tracking_token!=token:
            return Response({'detail':'این اسکریپت در صفحه دیگری باز شده است. برای ادامه، این صفحه را بازخوانی کنید.'},status=409)
        if sequence is not None:
            if sequence<=assignment.tracking_sequence:return Response({**_media_progress_reply(assignment,progress),'stale':True})
            assignment.tracking_sequence=sequence;assignment.save(update_fields=['tracking_sequence'])
    position_ready=request.data.get('position_ready',True) is not False
    if action_name=='open' or not position_ready:position=progress.position_seconds
    now=timezone.now(); active=0
    if reviewing:
        if progress.resource.kind in ('video','audio') and position_ready and action_name in ('heartbeat','close','pause','seek','ended','visibility_hidden','visibility_visible','play','playing','resume','waiting','ratechange'):
            progress.position_seconds=position;progress.position_saved_at=now
            progress.save(update_fields=['position_seconds','position_saved_at'])
        return Response(_media_progress_reply(assignment,progress))
    if action_name=="heartbeat":
        visible=request.data.get("visible",True) in (True,"true","1",1)
        page_active = max(0, min(15, (now-progress.last_page_heartbeat_at).total_seconds())) if visible and progress.last_page_heartbeat_at else 0
        progress.page_seconds += page_active
        progress.last_page_heartbeat_at = now if visible else None
        playing=position_ready and request.data.get("playing",False) in (True,"true","1",1)
        tracking=visible and (playing if progress.resource.kind in ("video","audio") else True)
        if tracking and progress.last_heartbeat_at:
            active=max(0,min(15,(now-progress.last_heartbeat_at).total_seconds()))
        if progress.resource.kind in ("video", "audio"):
            active = min(active, max(0, position - progress.position_seconds))
        progress.engaged_seconds+=active; progress.page_seconds=max(progress.page_seconds,progress.engaged_seconds); progress.position_seconds=position
        if position_ready and progress.resource.kind in ("video","audio"):progress.position_saved_at=now
        progress.last_heartbeat_at=now if tracking else None
        if progress.state!=ScriptResourceProgress.State.COMPLETED: progress.state=ScriptResourceProgress.State.IN_PROGRESS
        if not progress.started_at: progress.started_at=now
        progress.save()
        ScriptActivityEvent.objects.create(assignment=assignment,resource=progress.resource,action="heartbeat",active_seconds=active,position_seconds=progress.position_seconds,metadata={"visible":visible,"playing":playing,"page_seconds":page_active})
    else:
        if action_name=="complete":
            estimate=progress.resource.estimated_seconds
            minimum=progress.resource.source_duration_seconds*.8 if progress.resource.kind in ("video","audio") and progress.resource.source_duration_seconds is not None else (estimate*80+99)//100 if estimate else 0
            if estimate and progress.resource.kind in ("video","audio") and (progress.engaged_seconds<minimum or progress.position_seconds<minimum):
                ScriptActivityEvent.objects.create(assignment=assignment,resource=progress.resource,action="complete_denied",active_seconds=active,position_seconds=progress.position_seconds,metadata={"required_seconds":minimum,"engaged_seconds":progress.engaged_seconds})
                return Response({"detail":f"برای عبور به مرحله بعد، دست‌کم {minimum} ثانیه از منبع را پخش کنید."},status=400)
            if estimate and progress.resource.kind not in ("video","audio") and progress.engaged_seconds<minimum:
                ScriptActivityEvent.objects.create(assignment=assignment,resource=progress.resource,action="complete_denied",active_seconds=active,position_seconds=progress.position_seconds,metadata={"required_seconds":minimum,"engaged_seconds":progress.engaged_seconds})
                return Response({"detail":f"برای تکمیل مرحله، دست‌کم {minimum} ثانیه زمان مطالعه ثبت کنید."},status=400)
            progress.state=ScriptResourceProgress.State.COMPLETED; progress.completed_at=now; progress.last_heartbeat_at=None; progress.save()
            _advance_script_stage(assignment,progress.resource,now)
        else:
            if action_name == "answer":
                answers = request.data.get("answers", [])
                if progress.resource.kind != "test" or not isinstance(answers, list) or len(answers) > len(progress.resource.quiz) or any(a is not None and (type(a) is not int or not 0 <= a < len(progress.resource.quiz[i]["options"])) for i,a in enumerate(answers)):
                    return Response({"detail":"پاسخ نامعتبر است."}, status=400)
                progress.quiz_answers = answers
            allowed={"open","close","play","pause","seek","resume","visibility_hidden","visibility_visible","ended","download","answer","waiting","ratechange","playing"}
            if action_name not in allowed: return Response({"detail":"رویداد نامعتبر است."},status=400)
            if action_name in {"pause", "close", "visibility_hidden", "ended", "waiting"}:
                page_active = max(0, min(15, (now-progress.last_page_heartbeat_at).total_seconds())) if progress.last_page_heartbeat_at else 0
                progress.page_seconds += page_active
                if progress.last_heartbeat_at:
                    active = max(0, min(15, (now-progress.last_heartbeat_at).total_seconds()))
                    if progress.resource.kind in ("video", "audio"):
                        active = min(active, max(0, position-progress.position_seconds))
                    progress.engaged_seconds += active
                    progress.page_seconds=max(progress.page_seconds,progress.engaged_seconds)
                progress.last_page_heartbeat_at = None if action_name in {"close", "visibility_hidden"} else now
            if action_name in {"pause", "seek", "close", "visibility_hidden", "ended", "waiting", "ratechange"}:
                progress.last_heartbeat_at = None
                if action_name in {"close", "visibility_hidden"}: progress.last_page_heartbeat_at = None
            elif action_name in {"open", "play", "playing", "resume", "visibility_visible"}:
                progress.last_heartbeat_at = now
                progress.last_page_heartbeat_at = now
            progress.position_seconds = position
            if position_ready and action_name!='open' and progress.resource.kind in ("video","audio"):progress.position_saved_at=now
            if not progress.started_at: progress.started_at=now
            if progress.state!=ScriptResourceProgress.State.COMPLETED: progress.state=ScriptResourceProgress.State.IN_PROGRESS
            progress.save(update_fields=["started_at","state","last_heartbeat_at","last_page_heartbeat_at","position_seconds","quiz_answers","engaged_seconds","page_seconds","position_saved_at"])
        ScriptActivityEvent.objects.create(assignment=assignment,resource=progress.resource,action=action_name,active_seconds=active,position_seconds=progress.position_seconds,metadata={k:v for k,v in request.data.items() if k not in {"answers"}})
    return Response(_media_progress_reply(assignment,progress))

@extend_schema(responses=AdminDashboardSerializer)
@api_view(["GET"])
@permission_classes([ScopedAdmin])
def admin_dashboard(request):
    from .dashboard import summary
    response=Response(summary(request.user))
    response['Cache-Control']='private, no-store'
    return response

@api_view(["GET"])
@permission_classes([ScopedAdmin])
def admin_dashboard_details(request):
    from .dashboard import detail
    return detail(request)

@api_view(["GET"])
@permission_classes([ScopedAdmin])
def admin_dashboard_team_members(request):
    from .dashboard_personnel import members
    return members(request)

@api_view(["GET"])
@permission_classes([ScopedAdmin])
def admin_script_activity_log(request, assignment_id):
    assignment = get_object_or_404(ScriptAssignment, pk=assignment_id)
    events = assignment.activity_events.select_related("resource").order_by("-created_at", "-id")
    paginator = PageNumberPagination()
    paginator.page_size = 100
    page = paginator.paginate_queryset(events, request)
    return paginator.get_paginated_response([{
        "id": e.pk, "resource": e.resource.title if e.resource else None,
        "action": e.action, "active_seconds": e.active_seconds,
        "position_seconds": e.position_seconds, "metadata": e.metadata,
        "created_at": e.created_at,
    } for e in page])

@api_view(["POST"])
@permission_classes([ScopedAdmin])
@transaction.atomic
def admin_script_reorder(request, script_id):
    script = get_object_or_404(Script.objects.select_for_update(), pk=script_id)
    ids = request.data.get("resource_ids")
    resources = {str(r.pk): r for r in script.resources.filter(parent__isnull=True)}
    expected = request.data.get("previous_resource_ids")
    if expected is not None and expected != list(resources):
        return Response({"detail":"ترتیب مراحل تغییر کرده است. فهرست را به‌روزرسانی کنید."}, status=409)
    if not isinstance(ids, list) or len(ids) != len(resources) or set(map(str, ids)) != set(resources):
        return Response({"detail":"فهرست مراحل باید همه منابع همین اسکریپت را بدون تکرار داشته باشد."}, status=400)
    if ids == list(resources):
        return Response(_script_payload(script))
    preserve_progress = request.data.get("preserve_progress") is True
    if script.assignments.exists() and not preserve_progress:
        return Response({"detail":"برای جابه‌جایی مراحل مسیر تخصیص‌یافته، گزینه حفظ پیشرفت را فعال کنید."}, status=409)
    for index, resource_id in enumerate(ids):
        resource = resources[str(resource_id)]
        resource.ordering = index
    # Reordering must not move a running exam beyond its member's boundary.
    from .script_visibility import visible_resource_ids
    proposed = list(resources.values()) + list(script.resources.filter(parent__isnull=False))
    for assignment in script.assignments.exclude(visible_through__isnull=True):
        visible = visible_resource_ids(assignment, proposed)
        if assignment.quiz_attempts.filter(finished_at__isnull=True).exclude(resource_id__in=visible).exists():
            return Response({'detail':'این ترتیب، آزمون فعال یک عضو را خارج از محدوده مشاهده می‌برد. پس از پایان آزمون دوباره تلاش کنید.'}, status=409)
    ScriptResource.objects.bulk_update(resources.values(), ["ordering"])
    if preserve_progress:
        from .script_updates import reconcile_reordered_progress
        reconcile_reordered_progress(script, ids)
    AuditLog.objects.create(actor=request.user, action="script_resources_reordered", object_type="script", object_id=str(script.pk), metadata={"resource_ids":ids,"preserve_progress":preserve_progress})
    return Response(_script_payload(script))


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated])
@transaction.atomic
def acknowledge_script(request,assignment_id):
    assignment=get_object_or_404(ScriptAssignment.objects.select_for_update(),pk=assignment_id,user=request.user,script__is_published=True)
    if assignment.ended_at and assignment.result_snapshot.get('reason') != 'admin_completed':
        from .script_results import terminal_reply
        return Response({'acknowledged_at':assignment.acknowledged_at.isoformat() if assignment.acknowledged_at else None,**terminal_reply(assignment)})
    if not assignment.acknowledged_at:
        assignment.acknowledged_at=timezone.now()
        assignment.save(update_fields=['acknowledged_at'])
        ScriptActivityEvent.objects.create(assignment=assignment,action='path_acknowledged')
    return Response({'acknowledged_at':assignment.acknowledged_at.isoformat()})
