from django.db import transaction
from django.conf import settings
from django.utils import timezone
from .models import WatchSession, WatchEvent, WatchSegment, Lesson, CompletionRecord, Enrollment, VideoAssignment, Notification, AuditLog, AutomationRule, Video

MAX_HEARTBEAT_GAP = settings.WATCH_HEARTBEAT_SECONDS * 2
MAX_FORWARD_DRIFT = 2.0

def merge_intervals(intervals):
    merged = []
    for start, end in sorted(intervals):
        if end <= start:
            continue
        if not merged or start > merged[-1][1]:
            merged.append([start, end])
        else:
            merged[-1][1] = max(merged[-1][1], end)
    return merged

def coverage_for_video(video, user):
    intervals = list(WatchSegment.objects.filter(session__video=video, session__user=user).order_by("start_second").values_list("start_second", "end_second"))
    return merge_intervals(intervals)

@transaction.atomic
def heartbeat(*, user, session_id, key, position, playing, playback_rate=1.0):
    session = WatchSession.objects.select_for_update().select_related("video", "video__lesson__course").get(pk=session_id, user=user)
    if session.status != WatchSession.Status.ACTIVE: raise ValueError("session_inactive")
    if not Enrollment.objects.filter(user=user, course=session.video.lesson.course).exists() and not VideoAssignment.objects.filter(user=user, video=session.video).exists():
        raise ValueError("not_assigned")
    event, created = WatchEvent.objects.get_or_create(session=session, idempotency_key=key, defaults={"kind":"heartbeat", "position":position})
    if not created: return {"credited": 0, "duplicate": True}
    now = timezone.now(); credited = 0; coverage_changed = False
    valid = (0 <= position <= session.video.duration_seconds and 0.5 <= playback_rate <= 2.0
             and (not session.video.normal_speed_only or playback_rate == 1.0))
    if session.last_heartbeat_at and session.last_playing and playing and valid:
        elapsed = (now - session.last_heartbeat_at).total_seconds()
        delta = position - session.last_position
        if 0 < elapsed <= MAX_HEARTBEAT_GAP and -0.25 <= delta <= elapsed * playback_rate + MAX_FORWARD_DRIFT:
            credited = min(int(elapsed), int(max(0, delta + 0.5)), MAX_HEARTBEAT_GAP)
            if delta > 0:
                WatchSegment.objects.create(session=session, start_second=max(0, session.last_position), end_second=min(position, session.video.duration_seconds))
                coverage_changed = True
    event.accepted = valid; event.save(update_fields=["accepted"])
    session.last_position = position if valid else session.last_position
    session.last_heartbeat_at = now
    session.last_playing = bool(playing and valid)
    session.last_speed = playback_rate
    session.verified_seconds += credited
    session.save(update_fields=["last_position", "last_heartbeat_at", "last_playing", "last_speed", "verified_seconds"])
    if coverage_changed:
        calculate_course_completion(user, session.video.lesson.course)
    return {"credited": credited, "duplicate": False}

@transaction.atomic
def calculate_course_completion(user, course):
    enrolled = Enrollment.objects.select_for_update().filter(user=user, course=course).exists()
    assigned_video_ids = set()
    if not enrolled:
        assigned_video_ids = set(VideoAssignment.objects.select_for_update().filter(
            user=user, video__lesson__course=course
        ).values_list("video_id", flat=True))
        if not assigned_video_ids:
            raise Enrollment.DoesNotExist
    required = Lesson.objects.filter(course=course, required=True).prefetch_related("videos")
    details = []; completed = True
    for lesson in required:
        lesson_ok = True
        for video in lesson.videos.all():
            if not enrolled and video.id not in assigned_video_ids:
                continue
            ranges = coverage_for_video(video, user)
            seconds = sum(end-start for start, end in ranges)
            percent = seconds * 100 / max(1, video.duration_seconds)
            lesson_ok &= percent >= course.min_coverage_percent
        if enrolled or any(video.id in assigned_video_ids for video in lesson.videos.all()):
            details.append({"lesson": str(lesson.id), "complete": bool(lesson_ok)})
        completed &= lesson_ok
    was_complete = CompletionRecord.objects.filter(user=user, course=course, completed=True).exists()
    record, _ = CompletionRecord.objects.update_or_create(user=user, course=course, defaults={"completed": bool(completed and details), "reason":{"lessons":details, "minimum_coverage":course.min_coverage_percent}})
    if record.completed and not was_complete:
        Notification.objects.get_or_create(
            dedupe_key=f"completion:{user.pk}:{course.pk}",
            defaults={"user":user,"kind":"course_completed","title":"دوره تکمیل شد",
                      "body":f"شرایط تکمیل دوره «{course.title}» با موفقیت برآورده شد."},
        )
    return record

def course_progress_percent(user, course):
    videos = list(Video.objects.filter(lesson__course=course))
    duration = sum(video.duration_seconds for video in videos)
    covered = sum(sum(end-start for start, end in coverage_for_video(video, user)) for video in videos)
    return round(covered * 100 / max(duration, 1))

@transaction.atomic
def run_automation_rules(now=None):
    """Create deduplicated in-app reminders. Call periodically from a scheduler."""
    now = now or timezone.now()
    created = 0
    rules = AutomationRule.objects.filter(enabled=True).order_by("id")
    enrollments = Enrollment.objects.select_related("course", "user").all()
    for rule in rules:
        interval = max(rule.after_hours, 1) * 3600
        for enrollment in enrollments.iterator():
            if (now - enrollment.assigned_at).total_seconds() < interval:
                continue
            elapsed_bucket = int((now - enrollment.assigned_at).total_seconds() // interval)
            if rule.kind == AutomationRule.Kind.NOT_STARTED:
                if WatchSession.objects.filter(user=enrollment.user, video__lesson__course=enrollment.course).exists():
                    continue
                title, body = "یادآوری شروع دوره", f"دوره «{enrollment.course.title}» هنوز شروع نشده است."
            elif rule.kind == AutomationRule.Kind.LOW_PROGRESS:
                if CompletionRecord.objects.filter(user=enrollment.user, course=enrollment.course, completed=True).exists():
                    continue
                progress = course_progress_percent(enrollment.user, enrollment.course)
                if progress >= rule.min_progress_percent:
                    continue
                title, body = "یادآوری ادامه یادگیری", f"پیشرفت دوره «{enrollment.course.title}» اکنون {progress}٪ است."
            elif rule.kind == AutomationRule.Kind.OVERDUE:
                if not enrollment.deadline or enrollment.deadline >= now:
                    continue
                if CompletionRecord.objects.filter(user=enrollment.user, course=enrollment.course, completed=True).exists():
                    continue
                title, body = "مهلت دوره گذشته است", f"مهلت تکمیل دوره «{enrollment.course.title}» به پایان رسیده است."
                elapsed_bucket = int((now - enrollment.deadline).total_seconds() // interval)
            else:
                continue
            key = f"automation:{rule.pk}:{enrollment.pk}:{elapsed_bucket}"
            notification, was_created = Notification.objects.get_or_create(
                dedupe_key=key,
                defaults={"user":enrollment.user,"enrollment":enrollment,"rule":rule,"kind":rule.kind,"title":title,"body":body},
            )
            if was_created:
                created += 1
                AuditLog.objects.create(actor=None, action="automation_notification", object_type="learning.Notification", object_id=str(notification.pk), metadata={"rule_id":str(rule.pk),"kind":rule.kind})
    return created
