from datetime import time, date
import uuid
from django.utils import timezone
from django.conf import settings
from django.db import models
from django.core.validators import MaxValueValidator, MinValueValidator

from .payroll_compensation import BASE_SALARY_TOMANS

class Course(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    is_published = models.BooleanField(default=False)
    min_coverage_percent = models.PositiveSmallIntegerField(default=80, validators=[MinValueValidator(1), MaxValueValidator(100)])
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["title"]
        constraints = [models.CheckConstraint(condition=models.Q(min_coverage_percent__gte=1, min_coverage_percent__lte=100), name="course_coverage_percent_valid")]

class Lesson(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    course = models.ForeignKey(Course, related_name="lessons", on_delete=models.CASCADE)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    ordering = models.PositiveIntegerField(default=0)
    required = models.BooleanField(default=True)
    class Meta: ordering = ["ordering", "title"]

class Video(models.Model):
    class Status(models.TextChoices): READY = "ready", "آماده"; PROCESSING = "processing", "در حال پردازش"; FAILED = "failed", "ناموفق"
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lesson = models.ForeignKey(Lesson, related_name="videos", on_delete=models.CASCADE)
    title = models.CharField(max_length=200)
    duration_seconds = models.PositiveIntegerField()
    storage_key = models.CharField(max_length=500)
    mime_type = models.CharField(max_length=100, default="video/mp4")
    file_size = models.PositiveBigIntegerField(default=0)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PROCESSING)
    normal_speed_only = models.BooleanField(default=True)

class Enrollment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="enrollments", on_delete=models.CASCADE)
    course = models.ForeignKey(Course, related_name="enrollments", on_delete=models.CASCADE)
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, related_name="assigned_enrollments", on_delete=models.SET_NULL)
    assigned_at = models.DateTimeField(auto_now_add=True)
    deadline = models.DateTimeField(null=True, blank=True)
    class Meta: constraints = [models.UniqueConstraint(fields=["user", "course"], name="unique_course_enrollment")]

class VideoAssignment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="video_assignments", on_delete=models.CASCADE)
    video = models.ForeignKey("Video", related_name="user_assignments", on_delete=models.CASCADE)
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, related_name="assigned_videos", on_delete=models.SET_NULL)
    assigned_at = models.DateTimeField(auto_now_add=True)
    deadline = models.DateTimeField(null=True, blank=True)
    class Meta:
        ordering = ["-assigned_at"]
        constraints = [models.UniqueConstraint(fields=["user", "video"], name="unique_user_video_assignment")]

class DirectMessage(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="direct_learning_messages", on_delete=models.CASCADE)
    sent_by = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="sent_learning_messages", null=True, on_delete=models.SET_NULL)
    title = models.CharField(max_length=200, blank=True)
    body = models.TextField(blank=True)
    audio_storage_key = models.CharField(max_length=500, blank=True)
    audio_mime_type = models.CharField(max_length=100, blank=True)
    audio_file_size = models.PositiveBigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)
    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "read_at", "created_at"])]

class WatchSession(models.Model):
    class Status(models.TextChoices): ACTIVE = "active", "فعال"; FINISHED = "finished", "پایان‌یافته"; REVOKED = "revoked", "لغوشده"
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="watch_sessions", on_delete=models.CASCADE)
    video = models.ForeignKey(Video, related_name="watch_sessions", on_delete=models.CASCADE)
    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    last_position = models.FloatField(default=0)
    verified_seconds = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE)
    last_heartbeat_at = models.DateTimeField(null=True, blank=True)
    last_playing = models.BooleanField(default=False)
    last_speed = models.FloatField(default=1)
    class Meta: indexes = [models.Index(fields=["user", "video", "status"])]

class WatchEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(WatchSession, related_name="events", on_delete=models.CASCADE)
    idempotency_key = models.UUIDField()
    kind = models.CharField(max_length=40)
    position = models.FloatField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    accepted = models.BooleanField(default=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["session", "idempotency_key"], name="unique_session_event_key")]
        indexes = [models.Index(fields=["session", "created_at"])]

class WatchSegment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(WatchSession, related_name="segments", on_delete=models.CASCADE)
    start_second = models.FloatField()
    end_second = models.FloatField()
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta: indexes = [models.Index(fields=["session", "start_second", "end_second"])]

class CompletionRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    course = models.ForeignKey(Course, on_delete=models.CASCADE)
    completed = models.BooleanField(default=False)
    decided_at = models.DateTimeField(auto_now=True)
    reason = models.JSONField(default=dict)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "course"], name="unique_user_course_completion")]

class AuditLog(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=80)
    object_type = models.CharField(max_length=80)
    object_id = models.CharField(max_length=80)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

class AutomationRule(models.Model):
    class Kind(models.TextChoices):
        NOT_STARTED = "not_started", "یادآوری شروع دوره"
        LOW_PROGRESS = "low_progress", "یادآوری پیشرفت"
        OVERDUE = "overdue", "دوره سررسید گذشته"
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=160, unique=True)
    kind = models.CharField(max_length=24, choices=Kind.choices)
    enabled = models.BooleanField(default=True)
    after_hours = models.PositiveSmallIntegerField(default=24, validators=[MinValueValidator(1), MaxValueValidator(720)])
    min_progress_percent = models.PositiveSmallIntegerField(default=50, validators=[MinValueValidator(0), MaxValueValidator(100)])
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(after_hours__gte=1, after_hours__lte=720), name="automation_interval_valid"),
                       models.CheckConstraint(condition=models.Q(min_progress_percent__gte=0, min_progress_percent__lte=100), name="automation_progress_percent_valid")]

class Notification(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="learning_notifications", on_delete=models.CASCADE)
    enrollment = models.ForeignKey(Enrollment, null=True, blank=True, related_name="notifications", on_delete=models.CASCADE)
    rule = models.ForeignKey(AutomationRule, null=True, blank=True, related_name="notifications", on_delete=models.SET_NULL)
    kind = models.CharField(max_length=32)
    title = models.CharField(max_length=200)
    body = models.TextField()
    dedupe_key = models.CharField(max_length=200, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "read_at", "created_at"])]

class ActiveScriptManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(archived_at__isnull=True)


class Script(models.Model):
    objects = ActiveScriptManager()
    all_objects = models.Manager()
    archived_at = models.DateTimeField(null=True, blank=True)
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    is_published = models.BooleanField(default=True)
    learning_policy = models.JSONField(default=dict, db_default={}, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["-created_at"]
        base_manager_name = "all_objects"

class ActiveStageManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(archived_at__isnull=True)

class ScriptResource(models.Model):
    telegram_config = models.JSONField(default=dict, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    objects = ActiveStageManager()
    all_objects = models.Manager()
    class Kind(models.TextChoices):
        VIDEO = "video", "Video"; AUDIO = "audio", "Audio"; TEXT = "text", "Text"; IMAGE = "image", "Image"; DOCUMENT = "document", "Document"; TEST = "test", "Test"; COLLECTION = "collection", "Collection"
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    script = models.ForeignKey(Script, related_name="resources", on_delete=models.CASCADE)
    parent = models.ForeignKey("self", null=True, blank=True, related_name="children", on_delete=models.CASCADE)
    title = models.CharField(max_length=200)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    ordering = models.PositiveIntegerField(default=0)
    required = models.BooleanField(default=True)
    estimated_seconds = models.PositiveIntegerField(default=0)
    quiz_time_limit_seconds = models.PositiveIntegerField(default=0)
    source_duration_seconds = models.FloatField(null=True, blank=True)
    text_content = models.TextField(blank=True)
    storage_key = models.CharField(max_length=500, blank=True, db_index=True)
    mime_type = models.CharField(max_length=120, blank=True)
    file_size = models.PositiveBigIntegerField(default=0)
    quiz = models.JSONField(default=list, blank=True)
    class Meta:
        ordering = ["ordering", "id"]
        base_manager_name = "all_objects"

class ScriptAssignment(models.Model):
    learning_overrides = models.JSONField(default=dict, blank=True)
    settings_revision = models.PositiveIntegerField(default=0)
    visible_through = models.UUIDField(null=True, blank=True)
    outcome = models.CharField(max_length=12, default='active', choices=[('active','Active'),('completed','Completed'),('failed','Failed')])
    ended_at = models.DateTimeField(null=True, blank=True)
    result_snapshot = models.JSONField(default=dict, blank=True)
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    script = models.ForeignKey(Script, related_name="assignments", on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="script_assignments", on_delete=models.CASCADE)
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    assigned_at = models.DateTimeField(auto_now_add=True)
    tracking_token = models.UUIDField(null=True, blank=True)
    tracking_sequence = models.PositiveBigIntegerField(default=0)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["script", "user"], name="unique_script_staff_assignment")]
        ordering = ["-assigned_at"]

class ScriptResourceProgress(models.Model):
    class State(models.TextChoices): LOCKED = "locked", "Locked"; AVAILABLE = "available", "Available"; IN_PROGRESS = "in_progress", "In progress"; COMPLETED = "completed", "Completed"; FAILED = "failed", "Failed"; STOPPED = "stopped", "Stopped"
    position_saved_at = models.DateTimeField(null=True, blank=True)
    assignment = models.ForeignKey(ScriptAssignment, related_name="progress", on_delete=models.CASCADE)
    resource = models.ForeignKey(ScriptResource, related_name="progress", on_delete=models.CASCADE)
    state = models.CharField(max_length=12, choices=State.choices, default=State.LOCKED)
    page_seconds = models.FloatField(default=0, validators=[MinValueValidator(0)])
    last_page_heartbeat_at = models.DateTimeField(null=True, blank=True)
    engaged_seconds = models.FloatField(default=0, validators=[MinValueValidator(0)])
    position_seconds = models.FloatField(default=0, validators=[MinValueValidator(0)])
    started_at = models.DateTimeField(null=True, blank=True)
    last_heartbeat_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    failed_attempts = models.PositiveIntegerField(default=0)
    quiz_score = models.FloatField(null=True, blank=True)
    quiz_answers = models.JSONField(default=list, blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["assignment", "resource"], name="unique_script_resource_progress")]

class ScriptActivityEvent(models.Model):
    assignment = models.ForeignKey(ScriptAssignment, related_name="activity_events", on_delete=models.CASCADE)
    resource = models.ForeignKey(ScriptResource, related_name="activity_events", null=True, blank=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=40)
    active_seconds = models.FloatField(default=0, validators=[MinValueValidator(0)])
    position_seconds = models.FloatField(null=True, blank=True, validators=[MinValueValidator(0)])
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

class OTPChallenge(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.CASCADE, related_name="otp_challenges")
    phone_number = models.CharField(max_length=16, db_index=True)
    code_hash = models.CharField(max_length=256)
    session_hash = models.CharField(max_length=64)
    mode = models.CharField(max_length=12)
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    class Meta:
        ordering = ["-created_at"]

class LibraryFolder(models.Model):
    path = models.CharField(max_length=500,unique=True)

class LibraryFile(models.Model):
    folder_path = models.CharField(max_length=500,blank=True)
    duration_seconds = models.FloatField(null=True, blank=True)
    remote_url = models.URLField(max_length=2048, blank=True)
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    kind = models.CharField(max_length=12)
    storage_key = models.CharField(max_length=500, unique=True)
    mime_type = models.CharField(max_length=120)
    file_size = models.PositiveBigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ['-created_at', 'id']


class ScriptPenalty(models.Model):
    assignment = models.ForeignKey(ScriptAssignment, related_name='penalties', on_delete=models.CASCADE)
    resource = models.ForeignKey(ScriptResource, null=True, on_delete=models.SET_NULL)
    amount_tomans = models.PositiveIntegerField(default=500000)
    created_at = models.DateTimeField(auto_now_add=True)

from .personnel_models import Team, TeamMembership, AdminAccess, PersonnelRecord, PersonnelAttachment, PersonnelBroadcast, SMSOutbox  # noqa: E402,F401

class QuizAttempt(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    assignment=models.ForeignKey(ScriptAssignment,on_delete=models.CASCADE,related_name='quiz_attempts')
    resource=models.ForeignKey(ScriptResource,on_delete=models.PROTECT,related_name='quiz_attempts')
    started_at=models.DateTimeField()
    expires_at=models.DateTimeField(db_index=True)
    last_seen_at=models.DateTimeField(default=timezone.now,db_index=True)
    away_since=models.DateTimeField(null=True,blank=True,db_index=True)
    finished_at=models.DateTimeField(null=True,blank=True)
    reason=models.CharField(max_length=20,blank=True)
    questions=models.JSONField(default=list)
    answers=models.JSONField(default=list)
    answer_revision=models.PositiveBigIntegerField(default=0)
    question_index=models.PositiveIntegerField(default=0)
    resume_seconds=models.PositiveIntegerField(null=True, blank=True)
    resume_version=models.PositiveIntegerField(default=0)
    score=models.FloatField(null=True)
    passed=models.BooleanField(default=False)
    correct=models.PositiveIntegerField(default=0)
    wrong=models.PositiveIntegerField(default=0)
    unanswered=models.PositiveIntegerField(default=0)
    failure_number=models.PositiveIntegerField(default=0)
    resource_snapshot=models.JSONField(default=list)
    penalty=models.OneToOneField(ScriptPenalty,on_delete=models.SET_NULL,null=True,blank=True,related_name='attempt')
    class Meta:
        ordering=['-started_at','-pk']
        constraints=[models.UniqueConstraint(fields=['assignment'],condition=models.Q(finished_at__isnull=True),name='one_active_quiz_per_assignment')]

from .profile_models import UserProfile, ProfilePhoneChallenge, ProfileChangeRequest  # noqa: E402,F401

class LessonImage(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    storage_key=models.CharField(max_length=500,unique=True)
    mime_type=models.CharField(max_length=80)
    created_at=models.DateTimeField(auto_now_add=True)
from .personnel_models import EquipmentItem, EquipmentDocument  # noqa: E402,F401
from .personnel_models import MemberBulkAction  # noqa: E402,F401

class ClockIdentity(models.Model):
    source = models.CharField(max_length=80)
    serial_number = models.CharField(max_length=80)
    enrollid = models.BigIntegerField()
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['source', 'serial_number', 'enrollid'], name='unique_clock_identity')]

class ClockEvent(models.Model):
    source = models.CharField(max_length=80)
    serial_number = models.CharField(max_length=80)
    external_id = models.CharField(max_length=160)
    enrollid = models.BigIntegerField()
    name = models.CharField(max_length=300, blank=True)
    time = models.DateTimeField(db_index=True)
    mode = models.IntegerField()
    inout = models.IntegerField()
    event = models.IntegerField()
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)
    attendance_at = models.DateTimeField(null=True, blank=True, db_index=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['source', 'serial_number', 'external_id'], name='unique_clock_event')]


def checkout_policy_start():
    return date(2026, 11, 22)


class AttendancePolicy(models.Model):
    leave_options = models.JSONField(default=dict, blank=True)
    leave_sos_monthly_limit = models.PositiveIntegerField(default=1)
    departure_times = models.JSONField(default=dict, blank=True)
    checkout_enabled = models.BooleanField(default=True)
    checkout_deadline = models.TimeField(default=time(21))
    checkout_penalty_tomans = models.PositiveIntegerField(default=150000)
    checkout_effective_date = models.DateField(default=checkout_policy_start, null=True, blank=True)
    checkout_exempt_users = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name='+')
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    start_time = models.TimeField(default=time(10))
    late_threshold_minutes = models.PositiveSmallIntegerField(default=7)
    base_penalty_tomans = models.PositiveIntegerField(default=32000)
    extra_penalty_tomans = models.PositiveIntegerField(default=4600)
    leave_return_penalty_tomans = models.PositiveIntegerField(default=4600)
    tardiness_exempt_users = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="+")

    leave_blocked_users = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="+")
    leave_blocked_teams = models.ManyToManyField("Team", blank=True, related_name="+")
    leave_review_admins = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="+")
    active_script_hourly_leave = models.BooleanField(default=True)
    leave_auto_approve = models.BooleanField(default=False)
    leave_auto_daily_limit = models.PositiveSmallIntegerField(default=3)

    class Meta:
        constraints = [models.CheckConstraint(
            condition=models.Q(leave_auto_daily_limit__gte=1, leave_auto_daily_limit__lte=1000),
            name='attendance_leave_auto_limit_range')]

    absence_penalty_tomans = models.PositiveIntegerField(default=2208000)
    absence_effective_date = models.DateField(null=True, blank=True)
    absence_exempt_users = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="+")


class QuizQuestionReport(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    attempt_id = models.UUIDField()
    question_index = models.PositiveIntegerField()
    script_title = models.CharField(max_length=255)
    quiz_title = models.CharField(max_length=255)
    question = models.JSONField()
    description = models.CharField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    reviewed_at = models.DateTimeField(null=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        related_name='reviewed_quiz_question_reports',
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['attempt_id', 'question_index'], name='one_report_per_quiz_question'),
        ]


class AttendanceRecovery(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    day = models.DateField()
    serial = models.CharField(max_length=80)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    state = models.CharField(max_length=16, default='queued')
    # The vendor uses one shared history callback. Allow only one active job.
    active_slot = models.BooleanField(null=True, default=True, unique=True)
    scanned = models.PositiveIntegerField(default=0)
    restored = models.PositiveIntegerField(default=0)
    corrected = models.PositiveIntegerField(default=0)
    existing = models.PositiveIntegerField(default=0)
    unmapped = models.PositiveIntegerField(default=0)
    message = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    class Meta:
        ordering = ['-created_at']


class TrainingPresence(models.Model):
    baseline_interaction_seconds = models.FloatField(default=0)
    baseline_page_seconds = models.FloatField(default=0)
    assignment = models.OneToOneField(ScriptAssignment, on_delete=models.CASCADE, related_name='presence')
    resource = models.ForeignKey(ScriptResource, null=True, on_delete=models.SET_NULL)
    session_id = models.UUIDField()
    sequence = models.PositiveBigIntegerField(default=0)
    last_seen = models.DateTimeField()
    state = models.CharField(max_length=16, default='away')
    visible = models.BooleanField(default=False)


class TrainingTimeInterval(models.Model):
    assignment = models.ForeignKey(ScriptAssignment, on_delete=models.CASCADE, related_name='time_intervals')
    resource = models.ForeignKey(ScriptResource, null=True, on_delete=models.SET_NULL)
    start = models.DateTimeField(db_index=True)
    end = models.DateTimeField()
    state = models.CharField(max_length=16)
    visible = models.BooleanField(default=False)
    work_seconds = models.FloatField(default=0)
    pause_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['-start', '-pk']
        indexes = [models.Index(fields=['assignment', 'start'], name='training_time_assignment_start')]


class AttendanceSuspension(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='attendance_suspensions')
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user'], condition=models.Q(end_date__isnull=True), name='one_active_attendance_suspension'),
            models.CheckConstraint(condition=models.Q(end_date__isnull=True) | models.Q(end_date__gte=models.F('start_date')), name='attendance_suspension_valid_dates'),
        ]


class AttendanceHoliday(models.Model):
    day = models.DateField(unique=True)
    title = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['day']


class AttendanceLeaveRule(models.Model):
    request_key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    title = models.CharField(max_length=120)
    start_date = models.DateField()
    end_date = models.DateField()
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    weekdays = models.JSONField(default=list)
    action = models.CharField(max_length=10, choices=[('block','Block requests'),('manual','Manager approval')])
    audience = models.JSONField(default=dict)
    enabled = models.BooleanField(default=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at','-pk']
        constraints = [
            models.CheckConstraint(condition=models.Q(end_date__gte=models.F('start_date')),name='leave_rule_valid_dates'),
            models.CheckConstraint(condition=(models.Q(start_time__isnull=True,end_time__isnull=True) |
                models.Q(start_time__isnull=False,end_time__isnull=False,end_time__gt=models.F('start_time'))),name='leave_rule_valid_times'),
        ]


class TelegramIdentity(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    telegram_id = models.PositiveBigIntegerField(null=True, unique=True)
    verified_at = models.DateTimeField(null=True)
    requested_id = models.PositiveBigIntegerField(null=True)
    nonce_hash = models.CharField(max_length=64, blank=True, db_index=True)
    nonce_expires_at = models.DateTimeField(null=True)


class TelegramStepCheck(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    resource = models.ForeignKey(ScriptResource, on_delete=models.CASCADE)
    verified_id = models.PositiveBigIntegerField(null=True)
    config_hash = models.CharField(max_length=64)
    passed = models.BooleanField(default=False)
    results = models.JSONField(default=list)
    checked_at = models.DateTimeField(auto_now=True)
    expires_at = models.DateTimeField()
    class Meta:
        constraints = [models.UniqueConstraint(fields=['user','resource'], name='unique_telegram_step_check')]


class TelegramBotSession(models.Model):
    telegram_id=models.PositiveBigIntegerField(unique=True)
    state=models.JSONField(default=dict)
    updated_at=models.DateTimeField(auto_now=True)


class TelegramBotUpdate(models.Model):
    update_id=models.BigIntegerField(unique=True)
    response=models.JSONField(default=dict)
    created_at=models.DateTimeField(auto_now_add=True)


class TelegramManagedChat(models.Model):
    chat_id=models.BigIntegerField(unique=True)
    title=models.CharField(max_length=200)
    username=models.CharField(max_length=80,blank=True)
    bot_admin=models.BooleanField(default=False)
    updated_at=models.DateTimeField(auto_now=True)

class DailyStageRuleState(models.Model):
    assignment = models.OneToOneField(ScriptAssignment, on_delete=models.CASCADE, related_name='daily_stage_rule')
    configuration = models.JSONField(default=dict)
    next_day = models.DateField()

class PayrollPayment(models.Model):
    worksheet = models.OneToOneField('PayrollMonth', on_delete=models.PROTECT, related_name='payment')
    completed_at = models.DateTimeField(null=True, blank=True)
    completed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    snapshot = models.JSONField(default=dict)
    account_holder = models.CharField(max_length=200, blank=True)
    bank_name = models.CharField(max_length=200, blank=True)
    iban = models.CharField(max_length=26, blank=True)
    receipt = models.JSONField(default=dict)
    payslip = models.JSONField(default=dict)
    reference = models.CharField(max_length=200, blank=True)
    notes = models.TextField(blank=True)
    revision = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)


class PayrollMonth(models.Model):
    rewards = models.JSONField(null=True, blank=True)
    working_days_override = models.PositiveSmallIntegerField(null=True, blank=True)
    seniority_allowance = models.DecimalField(max_digits=14, decimal_places=1, default=0, validators=[MinValueValidator(0)])
    leave_bonus_override_rials = models.PositiveBigIntegerField(null=True, blank=True)
    shortfall_override_rials = models.PositiveBigIntegerField(null=True, blank=True)
    work_shortfall_minutes = models.PositiveIntegerField(default=0)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='payroll_months')
    month = models.CharField(max_length=7)
    base_salary = models.PositiveBigIntegerField(default=BASE_SALARY_TOMANS)
    ai_sales = models.PositiveBigIntegerField(default=0)
    trading_sales = models.PositiveBigIntegerField(default=0)
    extra_bonus = models.PositiveBigIntegerField(default=0)
    leave_taken_override_minutes = models.PositiveIntegerField(null=True, blank=True)
    leave_override_reason = models.CharField(max_length=2000, blank=True)
    leave_allowance_minutes = models.PositiveIntegerField(default=1200)
    leave_day_minutes = models.PositiveIntegerField(default=480)
    leave_day_bonus = models.PositiveBigIntegerField(default=551000)
    notes = models.TextField(blank=True)
    revision = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['user','month'],name='unique_payroll_user_month')]


class PayrollPolicy(models.Model):
    month = models.CharField(max_length=7, unique=True)
    values = models.JSONField(default=dict)
    revision = models.PositiveIntegerField(default=0)
