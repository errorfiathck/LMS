from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserCreationForm,UserChangeForm
from django import forms
from .models import Course, Lesson, Video, Enrollment, WatchSession, WatchEvent, WatchSegment, CompletionRecord, AuditLog, AutomationRule, Notification
from .services import calculate_course_completion
from .phones import normalize_phone_number


class PhoneUserCreationForm(UserCreationForm):
    username = forms.CharField(label="شماره تلفن (قالب بین‌المللی)", max_length=40,
        help_text="شماره به قالب E.164 وارد شود؛ نمونه: ‎+989121234567.")

    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ("username", "is_staff", "is_superuser")

    def clean_username(self):
        phone = normalize_phone_number(self.cleaned_data["username"])
        if not phone:
            raise forms.ValidationError("شماره را با قالب بین‌المللی وارد کنید؛ مانند ‎+989121234567.")
        return phone


class PhoneUserChangeForm(UserChangeForm):
    def clean_username(self):
        phone=normalize_phone_number(self.cleaned_data['username'])
        if not phone:raise forms.ValidationError('شماره تلفن معتبر وارد کنید.')
        return phone


admin.site.unregister(get_user_model())


@admin.register(get_user_model())
class PhoneUserAdmin(UserAdmin):
    form=PhoneUserChangeForm
    readonly_fields=('date_joined','last_login')
    add_form = PhoneUserCreationForm
    add_fieldsets = ((None, {"classes": ("wide",), "fields": ("username", "password1", "password2", "is_staff", "is_superuser")}),)
    list_display = ("username", "first_name", "last_name", "is_staff", "is_active")
    search_fields = ("username", "first_name", "last_name", "email")

    def save_model(self,request,obj,form,change):
        from django.db import transaction
        from django.utils import timezone
        from .models import UserProfile,OTPChallenge,ProfilePhoneChallenge
        from .profile_data import lock_admin_fields
        with transaction.atomic():
            if change:get_user_model().objects.select_for_update().get(pk=obj.pk)
            super().save_model(request,obj,form,change)
            profile,_=UserProfile.objects.get_or_create(user=obj)
            fields=list(form.changed_data)
            lock_admin_fields(profile,fields)
            if change and 'username' in fields:
                OTPChallenge.objects.filter(user=obj,consumed_at__isnull=True).update(consumed_at=timezone.now())
                ProfilePhoneChallenge.objects.filter(user=obj,consumed_at__isnull=True).update(consumed_at=timezone.now())
            if not change:
                from .registration_sms import queue_registration_sms
                queue_registration_sms(obj,request.user)
            AuditLog.objects.create(actor=request.user,action='account_updated' if change else 'phone_account_created',object_type='auth.User',object_id=str(obj.pk),metadata={'changed_fields':fields,'fields':profile.locked_fields,'created_at':obj.date_joined.isoformat()})


class AuditedAdmin(admin.ModelAdmin):
    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        AuditLog.objects.create(
            actor=request.user,
            action="update" if change else "create",
            object_type=obj._meta.label,
            object_id=str(obj.pk),
            metadata={"changed_fields": sorted(form.changed_data)},
        )

    def delete_model(self, request, obj):
        AuditLog.objects.create(actor=request.user, action="delete", object_type=obj._meta.label, object_id=str(obj.pk))
        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        records = [{"object_type": obj._meta.label, "object_id": str(obj.pk)} for obj in queryset]
        super().delete_queryset(request, queryset)
        AuditLog.objects.bulk_create([AuditLog(actor=request.user, action="delete", **record) for record in records])


class ReadOnlyEvidenceAdmin(admin.ModelAdmin):
    """Keep attendance evidence immutable from the administrative interface."""
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False

@admin.register(Course)
class CourseAdmin(AuditedAdmin):
    list_display = ("title", "is_published", "min_coverage_percent", "created_at")
    list_filter = ("is_published",)
    search_fields = ("title", "description")
    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if change and "min_coverage_percent" in form.changed_data:
            for user_id in obj.enrollments.values_list("user_id", flat=True).iterator():
                calculate_course_completion(get_user_model().objects.get(pk=user_id), obj)

@admin.register(Lesson)
class LessonAdmin(AuditedAdmin):
    list_display = ("title", "course", "ordering", "required")
    list_filter = ("required", "course")
    search_fields = ("title", "course__title")

@admin.register(Video)
class VideoAdmin(AuditedAdmin):
    list_display = ("title", "lesson", "duration_seconds", "status", "file_size")
    list_filter = ("status",)
    search_fields = ("title", "lesson__title", "lesson__course__title")
    readonly_fields = ("file_size", "mime_type")

@admin.register(Enrollment)
class EnrollmentAdmin(AuditedAdmin):
    list_display = ("user", "course", "assigned_at", "deadline")
    list_filter = ("course",)
    search_fields = ("user__username", "course__title")

@admin.register(WatchSession)
class WatchSessionAdmin(ReadOnlyEvidenceAdmin):
    list_display = ("user", "video", "started_at", "ended_at", "verified_seconds", "status")
    list_filter = ("status",)
    search_fields = ("user__username", "video__title")
    readonly_fields = ("user", "video", "started_at", "ended_at", "last_position", "verified_seconds", "status", "last_heartbeat_at", "last_playing", "last_speed")

@admin.register(WatchEvent)
class WatchEventAdmin(ReadOnlyEvidenceAdmin):
    list_display = ("session", "kind", "created_at", "accepted")
    list_filter = ("kind", "accepted")
    readonly_fields = ("session", "idempotency_key", "kind", "position", "metadata", "created_at", "accepted")

@admin.register(WatchSegment)
class WatchSegmentAdmin(ReadOnlyEvidenceAdmin):
    list_display = ("session", "start_second", "end_second", "created_at")
    readonly_fields = ("session", "start_second", "end_second", "created_at")

@admin.register(CompletionRecord)
class CompletionRecordAdmin(ReadOnlyEvidenceAdmin):
    list_display = ("user", "course", "completed", "decided_at")
    list_filter = ("completed", "course")
    readonly_fields = ("user", "course", "completed", "decided_at", "reason")

@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("actor", "action", "object_type", "object_id", "created_at")
    list_filter = ("action", "object_type")
    readonly_fields = ("actor", "action", "object_type", "object_id", "metadata", "created_at")
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False

@admin.register(AutomationRule)
class AutomationRuleAdmin(AuditedAdmin):
    list_display = ("name", "kind", "enabled", "after_hours", "min_progress_percent", "updated_at")
    list_filter = ("kind", "enabled")
    search_fields = ("name",)

@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("user", "kind", "title", "created_at", "read_at", "delivered_at")
    list_filter = ("kind", "created_at")
    search_fields = ("user__username", "title", "body")
    readonly_fields = ("user", "enrollment", "rule", "kind", "title", "body", "dedupe_key", "created_at", "read_at", "delivered_at")
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False

from .models import ClockEvent, ClockIdentity

@admin.register(ClockIdentity)
class ClockIdentityAdmin(admin.ModelAdmin):
    list_display = ('source', 'serial_number', 'enrollid', 'user')
    search_fields = ('serial_number', 'user__username')
    raw_id_fields = ('user',)

@admin.register(ClockEvent)
class ClockEventAdmin(admin.ModelAdmin):
    list_display = ('serial_number', 'external_id', 'enrollid', 'time', 'user', 'received_at')
    list_filter = ('source', 'serial_number')
    search_fields = ('external_id', 'serial_number')
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False
