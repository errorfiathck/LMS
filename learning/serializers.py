from rest_framework import serializers
from django.db import transaction
from drf_spectacular.utils import extend_schema_field
from django.contrib.auth import get_user_model
from .models import Course, Lesson, Video, Enrollment, WatchSession, WatchEvent, WatchSegment, VideoAssignment, AutomationRule, Notification, DirectMessage, AuditLog
from .phones import normalize_phone_number
from .uploads import MAX_AUDIO_BYTES, MAX_VIDEO_BYTES, store_private_upload, validate_private_upload

class VideoSerializer(serializers.ModelSerializer):
    class Meta: model = Video; fields = ["id", "title", "duration_seconds", "status"]
class LessonSerializer(serializers.ModelSerializer):
    videos = serializers.SerializerMethodField()
    class Meta: model = Lesson; fields = ["id", "title", "description", "ordering", "required", "videos"]
    @extend_schema_field(VideoSerializer(many=True))
    def get_videos(self, obj):
        request = self.context.get("request")
        if not request or not request.user.is_authenticated:
            return []
        if Enrollment.objects.filter(user=request.user, course=obj.course).exists():
            videos = obj.videos.all()
        else:
            videos = obj.videos.filter(user_assignments__user=request.user)
        return VideoSerializer(videos.distinct(), many=True, context=self.context).data
class CourseSerializer(serializers.ModelSerializer):
    lessons = LessonSerializer(many=True, read_only=True)
    class Meta: model = Course; fields = ["id", "title", "description", "min_coverage_percent", "lessons"]
class StartSerializer(serializers.Serializer):
    video_id = serializers.UUIDField()
class HeartbeatSerializer(serializers.Serializer):
    session_id = serializers.UUIDField()
    idempotency_key = serializers.UUIDField()
    position = serializers.FloatField(min_value=0)
    playing = serializers.BooleanField()
    playback_rate = serializers.FloatField(min_value=0.5, max_value=2, default=1)
class EventSerializer(serializers.Serializer):
    session_id = serializers.UUIDField()
    idempotency_key = serializers.UUIDField()
    kind = serializers.ChoiceField(choices=["play", "pause", "resume", "seek", "ended", "visibility_hidden", "visibility_visible", "buffering", "playback_error", "session_end"])
    position = serializers.FloatField(min_value=0, required=False)
class EnrollmentSerializer(serializers.ModelSerializer):
    course_title = serializers.CharField(source="course.title", read_only=True)
    phone_number = serializers.CharField(source="user.username", read_only=True)
    user_name = serializers.SerializerMethodField()
    class Meta: model = Enrollment; fields = ["id", "user", "phone_number", "user_name", "course", "course_title", "assigned_at", "deadline"]
    def get_user_name(self, obj) -> str:
        return " ".join(part for part in (obj.user.first_name, obj.user.last_name) if part) or obj.user.get_username()

class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=1024, trim_whitespace=False, write_only=True)

class IdentitySerializer(serializers.Serializer):
    first_name = serializers.CharField(required=False, allow_blank=True)
    last_name = serializers.CharField(required=False, allow_blank=True)
    full_name = serializers.CharField(required=False, allow_blank=True)
    id = serializers.IntegerField()
    username = serializers.CharField()
    is_staff = serializers.BooleanField(required=False)
    is_superuser = serializers.BooleanField(required=False)

class CourseProgressResponse(serializers.Serializer):
    completed = serializers.BooleanField()
    reason = serializers.JSONField()

class WatchStartResponse(serializers.Serializer):
    session_id = serializers.UUIDField()
    video_id = serializers.UUIDField()
    duration = serializers.IntegerField()
    heartbeat_interval = serializers.IntegerField()
    playback_url = serializers.CharField()

class HeartbeatResponse(serializers.Serializer):
    credited = serializers.IntegerField()
    duplicate = serializers.BooleanField()

class EventResponse(serializers.Serializer):
    accepted = serializers.BooleanField()

class WatchProgressResponse(serializers.Serializer):
    video_id = serializers.UUIDField()
    unique_seconds = serializers.FloatField()
    unique_percent = serializers.FloatField()
    verified_playback_seconds = serializers.IntegerField()
    intervals = serializers.ListField(child=serializers.ListField(child=serializers.FloatField(), min_length=2, max_length=2))

class WatchHistorySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    video = serializers.CharField()
    started_at = serializers.DateTimeField()
    ended_at = serializers.DateTimeField(allow_null=True)
    verified_seconds = serializers.IntegerField()
    status = serializers.CharField()

class AdminDashboardSerializer(serializers.Serializer):
    generated_at = serializers.DateTimeField()
    sections = serializers.ListField(child=serializers.DictField())
    users = serializers.IntegerField()
    assignments = serializers.IntegerField()
    video_assignments = serializers.IntegerField()
    completed = serializers.IntegerField()
    incomplete = serializers.IntegerField()
    verified_seconds = serializers.IntegerField()
    sessions = serializers.IntegerField()

class VideoSummarySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    title = serializers.CharField()
    duration_seconds = serializers.IntegerField()
    status = serializers.CharField()
    unique_seconds = serializers.FloatField()
    coverage_percent = serializers.IntegerField()

class LessonSummarySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    title = serializers.CharField()
    required = serializers.BooleanField()
    videos = VideoSummarySerializer(many=True)

class StudentCourseSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    title = serializers.CharField()
    description = serializers.CharField()
    progress_percent = serializers.IntegerField()
    verified_seconds = serializers.IntegerField()
    deadline = serializers.DateTimeField(allow_null=True)
    lessons = LessonSummarySerializer(many=True)

class StudentSummarySerializer(serializers.Serializer):
    course_count = serializers.IntegerField()
    verified_seconds = serializers.IntegerField()
    courses = StudentCourseSerializer(many=True)

class AutomationRuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = AutomationRule
        fields = ["id", "name", "kind", "enabled", "after_hours", "min_progress_percent", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]

class EnrollmentCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Enrollment
        fields = ["id", "user", "course", "deadline"]
        read_only_fields = ["id"]

class AdminUserSerializer(serializers.ModelSerializer):
    last_login = serializers.SerializerMethodField()
    def get_last_login(self,obj):
        if hasattr(obj,'last_confirmed_login'):audit=obj.last_confirmed_login
        elif obj.last_login is None:
            from .models import AuditLog
            audit=AuditLog.objects.filter(actor=obj,action__in=['otp_login','login']).order_by('-created_at').values_list('created_at',flat=True).first()
        else:audit=None
        return max([v for v in [obj.last_login,audit] if v],default=None)

    teams = serializers.SerializerMethodField()
    team = serializers.SerializerMethodField()
    def get_teams(self,obj):
        return [{"id":m.team_id,"name":m.team.name} for m in (obj.directory_memberships if hasattr(obj,'directory_memberships') else obj.team_memberships.filter(ended_at__isnull=True,team__deleted_at__isnull=True).select_related('team').order_by('team__name','team_id'))]
    def get_team(self,obj):
        return next(iter(self.get_teams(obj)),None)

    phone_number = serializers.CharField(source="username", read_only=True)
    class Meta:
        model = get_user_model()
        fields = ["id", "username", "phone_number", "first_name", "last_name", "is_active", "is_staff", "is_superuser", "last_login", "date_joined", "team", "teams"]

class AdminUserUpdateSerializer(serializers.ModelSerializer):
    phone_number = serializers.CharField(source="username", max_length=40, required=False)
    class Meta:
        model = get_user_model()
        fields = ["phone_number", "first_name", "last_name", "is_active", "is_staff"]
    def validate_phone_number(self, value):
        phone = normalize_phone_number(value)
        if not phone:
            raise serializers.ValidationError("شماره تلفن باید در قالب بین‌المللی E.164 باشد.")
        if get_user_model().objects.filter(username=phone).exclude(pk=self.instance.pk).exists():
            raise serializers.ValidationError("این شماره قبلاً ثبت شده است.")
        return phone

class TemporaryPasswordSerializer(serializers.Serializer):
    phone_number = serializers.CharField()
    temporary_password = serializers.CharField()

from .profile_data import ProfileFields

class PhoneAccountCreateSerializer(ProfileFields):
    phone_number = serializers.CharField(max_length=40)
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    role = serializers.ChoiceField(choices=[("learner", "فراگیر"), ("admin", "مدیر")], default="learner")

    def validate_phone_number(self, value):
        phone = normalize_phone_number(value)
        if not phone:
            raise serializers.ValidationError("شماره را با قالب بین‌المللی وارد کنید؛ مانند ‎+989121234567.")
        if get_user_model().objects.filter(username=phone).exists():
            raise serializers.ValidationError("برای این شماره قبلاً حساب ساخته شده است.")
        return phone

class AdminVideoOptionSerializer(serializers.ModelSerializer):
    course_title = serializers.CharField(source="lesson.course.title", read_only=True)
    class Meta:
        model = Video
        fields = ["id", "title", "duration_seconds", "status", "course_title"]

class AdminLessonOptionSerializer(serializers.ModelSerializer):
    course_title = serializers.CharField(source="course.title", read_only=True)
    class Meta:
        model = Lesson
        fields = ["id", "title", "course_title"]

class AdminCourseSerializer(serializers.ModelSerializer):
    class Meta:
        model = Course
        fields = ["id", "title", "description", "is_published", "min_coverage_percent", "created_at"]
        read_only_fields = ["id", "created_at"]

class AdminLessonSerializer(serializers.ModelSerializer):
    course_title = serializers.CharField(source="course.title", read_only=True)
    class Meta:
        model = Lesson
        fields = ["id", "course", "course_title", "title", "description", "ordering", "required"]
        read_only_fields = ["id", "course_title"]

class AdminVideoSerializer(serializers.ModelSerializer):
    uploaded_file = serializers.FileField(required=False, write_only=True)
    course_title = serializers.CharField(source="lesson.course.title", read_only=True)
    lesson_title = serializers.CharField(source="lesson.title", read_only=True)
    class Meta:
        model = Video
        fields = ["id", "lesson", "lesson_title", "course_title", "title", "duration_seconds", "status", "normal_speed_only", "file_size", "mime_type", "uploaded_file"]
        read_only_fields = ["id", "file_size", "mime_type", "lesson_title", "course_title"]
    def validate(self, attrs):
        upload = attrs.get("uploaded_file")
        if not self.instance and not upload:
            raise serializers.ValidationError({"uploaded_file": "برای ساخت ویدیو، فایل ویدیو را بارگذاری کنید."})
        if upload:
            attrs["_video_extension"] = validate_private_upload(upload,
                allowed_extensions={".mp4", ".webm"},
                allowed_mime_types={"video/mp4", "video/webm", "application/octet-stream"},
                max_bytes=MAX_VIDEO_BYTES)
        return attrs
    def create(self, validated_data):
        upload = validated_data.pop("uploaded_file")
        extension = validated_data.pop("_video_extension")
        storage_key, path = store_private_upload(upload, category="videos", extension=extension)
        validated_data["storage_key"] = storage_key
        validated_data["mime_type"] = upload.content_type if upload.content_type != "application/octet-stream" else ("video/webm" if extension == ".webm" else "video/mp4")
        validated_data["file_size"] = upload.size
        validated_data["status"] = Video.Status.READY
        try:
            with transaction.atomic():
                return Video.objects.create(**validated_data)
        except Exception:
            path.unlink(missing_ok=True)
            raise

class AdminSessionEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = WatchEvent
        fields = ["id", "kind", "position", "metadata", "created_at", "accepted"]

class AdminSessionSegmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = WatchSegment
        fields = ["id", "start_second", "end_second", "created_at"]

class AdminWatchSessionRowSerializer(serializers.ModelSerializer):
    phone_number = serializers.CharField(source="user.username", read_only=True)
    user_name = serializers.SerializerMethodField()
    video_title = serializers.CharField(source="video.title", read_only=True)
    course_title = serializers.CharField(source="video.lesson.course.title", read_only=True)
    class Meta:
        model = WatchSession
        fields = ["id", "phone_number", "user_name", "video_title", "course_title", "started_at", "ended_at", "verified_seconds", "status", "last_position"]
    def get_user_name(self, obj) -> str:
        return " ".join(part for part in [obj.user.first_name, obj.user.last_name] if part) or obj.user.username

class AdminWatchSessionSerializer(serializers.ModelSerializer):
    phone_number = serializers.CharField(source="user.username", read_only=True)
    user_name = serializers.SerializerMethodField()
    video_title = serializers.CharField(source="video.title", read_only=True)
    course_title = serializers.CharField(source="video.lesson.course.title", read_only=True)
    events = serializers.SerializerMethodField()
    segments = serializers.SerializerMethodField()
    event_count = serializers.SerializerMethodField()
    class Meta:
        model = WatchSession
        fields = ["id", "phone_number", "user_name", "video_title", "course_title", "started_at", "ended_at", "last_position", "verified_seconds", "status", "last_heartbeat_at", "last_playing", "last_speed", "event_count", "events", "segments"]
    def get_user_name(self, obj) -> str:
        return " ".join(part for part in [obj.user.first_name, obj.user.last_name] if part) or obj.user.username
    @extend_schema_field(AdminSessionEventSerializer(many=True))
    def get_events(self, obj) -> list[dict]:
        return AdminSessionEventSerializer(obj.events.order_by("created_at"), many=True).data
    @extend_schema_field(AdminSessionSegmentSerializer(many=True))
    def get_segments(self, obj) -> list[dict]:
        return AdminSessionSegmentSerializer(obj.segments.order_by("start_second"), many=True).data
    def get_event_count(self, obj) -> int:
        return obj.events.count()

class AdminAuditLogSerializer(serializers.ModelSerializer):
    actor_username = serializers.CharField(source="actor.username", read_only=True, allow_null=True)
    class Meta:
        model = AuditLog
        fields = ["id", "actor_username", "action", "object_type", "object_id", "metadata", "created_at"]

class VideoAssignmentSerializer(serializers.ModelSerializer):
    user = serializers.PrimaryKeyRelatedField(queryset=get_user_model().objects.filter(is_active=True))
    video = serializers.PrimaryKeyRelatedField(queryset=Video.objects.filter(lesson__course__is_published=True), required=False)
    lesson = serializers.PrimaryKeyRelatedField(queryset=Lesson.objects.filter(course__is_published=True), required=False, write_only=True)
    uploaded_file = serializers.FileField(required=False, write_only=True)
    title = serializers.CharField(max_length=200, required=False, write_only=True)
    duration_seconds = serializers.IntegerField(min_value=1, required=False, write_only=True)
    phone_number = serializers.CharField(source="user.username", read_only=True)
    user_name = serializers.SerializerMethodField()
    video_title = serializers.CharField(source="video.title", read_only=True)
    course_title = serializers.CharField(source="video.lesson.course.title", read_only=True)
    class Meta:
        model = VideoAssignment
        fields = ["id", "user", "phone_number", "user_name", "video", "lesson", "uploaded_file", "title", "duration_seconds", "video_title", "course_title", "assigned_at", "deadline"]
        read_only_fields = ["id", "phone_number", "user_name", "video_title", "course_title", "assigned_at"]
        validators = []

    def get_user_name(self, obj) -> str:
        return " ".join(part for part in [obj.user.first_name, obj.user.last_name] if part) or obj.user.username

    def validate(self, attrs):
        user = attrs.get("user", getattr(self.instance, "user", None))
        video = attrs.get("video", getattr(self.instance, "video", None))
        upload = attrs.get("uploaded_file")
        if not self.instance:
            if upload:
                if video:
                    raise serializers.ValidationError({"video": "یک ویدیو را انتخاب یا فایل جدید بارگذاری کنید."})
                if not all(attrs.get(key) for key in ("lesson", "title", "duration_seconds")):
                    raise serializers.ValidationError("برای فایل جدید، سرفصل، عنوان و مدت ویدیو را وارد کنید.")
                attrs["_video_extension"] = validate_private_upload(upload,
                    allowed_extensions={".mp4", ".webm"},
                    allowed_mime_types={"video/mp4", "video/webm", "application/octet-stream"},
                    max_bytes=MAX_VIDEO_BYTES)
            elif not video:
                raise serializers.ValidationError({"video": "یک ویدیوی موجود یا فایل ویدیویی جدید انتخاب کنید."})
        if user and video and VideoAssignment.objects.filter(user=user, video=video).exclude(pk=getattr(self.instance, "pk", None)).exists():
            raise serializers.ValidationError({"video": "این ویدیو قبلاً به این کاربر تخصیص داده شده است."})
        return attrs

    def create(self, validated_data):
        upload = validated_data.pop("uploaded_file", None)
        if not upload:
            validated_data.pop("lesson", None)
            validated_data.pop("title", None)
            validated_data.pop("duration_seconds", None)
            validated_data.pop("_video_extension", None)
            return super().create(validated_data)
        extension = validated_data.pop("_video_extension")
        lesson = validated_data.pop("lesson")
        title = validated_data.pop("title")
        duration_seconds = validated_data.pop("duration_seconds")
        assigned_by = validated_data.pop("assigned_by", None)
        storage_key, path = store_private_upload(upload, category="videos", extension=extension)
        try:
            with transaction.atomic():
                video = Video.objects.create(lesson=lesson, title=title, duration_seconds=duration_seconds,
                    storage_key=storage_key, mime_type=upload.content_type if upload.content_type != "application/octet-stream" else ("video/webm" if extension == ".webm" else "video/mp4"),
                    file_size=upload.size, status=Video.Status.READY)
                return VideoAssignment.objects.create(user=validated_data["user"], video=video,
                    assigned_by=assigned_by, deadline=validated_data.get("deadline"))
        except Exception:
            path.unlink(missing_ok=True)
            raise

class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = ["id", "kind", "title", "body", "created_at", "read_at"]
        read_only_fields = fields

class DirectMessageCreateSerializer(serializers.ModelSerializer):
    user = serializers.PrimaryKeyRelatedField(queryset=get_user_model().objects.filter(is_active=True))
    audio_file = serializers.FileField(required=False, write_only=True)
    class Meta:
        model = DirectMessage
        fields = ["id", "user", "title", "body", "audio_file"]
        read_only_fields = ["id"]
    def validate(self, attrs):
        upload = attrs.get("audio_file")
        if not attrs.get("body", "").strip() and not upload:
            raise serializers.ValidationError("متن پیام بنویسید یا یک فایل صوتی پیوست کنید.")
        if upload:
            attrs["_audio_extension"] = validate_private_upload(upload,
                allowed_extensions={".mp3", ".wav", ".ogg", ".m4a", ".aac", ".webm"},
                allowed_mime_types={"audio/mpeg", "audio/mp3", "audio/wav", "audio/x-wav", "audio/ogg", "audio/mp4", "audio/aac", "audio/webm", "application/octet-stream"},
                max_bytes=MAX_AUDIO_BYTES)
        return attrs
    def create(self, validated_data):
        upload = validated_data.pop("audio_file", None)
        extension = validated_data.pop("_audio_extension", None)
        sender = validated_data.pop("sent_by", None)
        if not upload:
            return DirectMessage.objects.create(sent_by=sender, **validated_data)
        storage_key, path = store_private_upload(upload, category="audio", extension=extension)
        mime_type = upload.content_type if upload.content_type != "application/octet-stream" else "audio/mpeg"
        try:
            with transaction.atomic():
                return DirectMessage.objects.create(sent_by=sender, audio_storage_key=storage_key,
                    audio_mime_type=mime_type, audio_file_size=upload.size, **validated_data)
        except Exception:
            path.unlink(missing_ok=True)
            raise

class DirectMessageSerializer(serializers.ModelSerializer):
    audio_url = serializers.SerializerMethodField()
    class Meta:
        model = DirectMessage
        fields = ["id", "title", "body", "audio_url", "audio_mime_type", "created_at", "read_at"]
        read_only_fields = fields
    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_audio_url(self, obj) -> str | None:
        return f"/api/messages/{obj.pk}/audio/" if obj.audio_storage_key else None

class AdminDirectMessageSerializer(serializers.ModelSerializer):
    phone_number = serializers.CharField(source="user.username", read_only=True)
    audio_url = serializers.SerializerMethodField()
    class Meta:
        model = DirectMessage
        fields = ["id", "phone_number", "title", "body", "audio_url", "created_at"]
        read_only_fields = fields
    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_audio_url(self, obj) -> str | None:
        return f"/api/messages/{obj.pk}/audio/" if obj.audio_storage_key else None
