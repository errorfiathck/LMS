from .test_access_utils import grant_legacy_admin
import json
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings
from django.db.utils import OperationalError
from django.utils import timezone
from rest_framework.test import APIClient
from .models import Course, Lesson, Video, Enrollment, VideoAssignment, WatchSession, WatchEvent, WatchSegment, CompletionRecord, AutomationRule, Notification, AuditLog, DirectMessage, Script, ScriptResource, ScriptAssignment, ScriptResourceProgress, ScriptActivityEvent
from .services import heartbeat, coverage_for_video, run_automation_rules
from .phones import normalize_phone_number

class SQLiteBusyMiddlewareTests(SimpleTestCase):
    def test_database_lock_returns_retryable_json_instead_of_server_error_page(self):
        from config.middleware import SQLiteBusyMiddleware
        response = SQLiteBusyMiddleware(lambda request: None).process_exception(
            RequestFactory().post("/api/admin/courses/"), OperationalError("database is locked"))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response["Retry-After"], "2")
        self.assertIn("پایگاه‌داده", json.loads(response.content)["detail"])

    def test_unrelated_database_errors_are_not_hidden(self):
        from config.middleware import SQLiteBusyMiddleware
        response = SQLiteBusyMiddleware(lambda request: None).process_exception(
            RequestFactory().post("/api/admin/courses/"), OperationalError("no such table"))
        self.assertIsNone(response)

class TrackingTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="student", password="A-long-test-password-123")
        self.course = Course.objects.create(title="دوره", is_published=True)
        self.lesson = Lesson.objects.create(course=self.course, title="درس")
        self.video = Video.objects.create(lesson=self.lesson, title="ویدیو", duration_seconds=1800, storage_key="private/test.mp4", status=Video.Status.READY)
        Enrollment.objects.create(user=self.user, course=self.course)
        self.session = WatchSession.objects.create(user=self.user, video=self.video)

    def test_coverage_merges_replayed_ranges(self):
        WatchSegment.objects.create(session=self.session, start_second=0, end_second=300)
        WatchSegment.objects.create(session=self.session, start_second=300, end_second=600)
        WatchSegment.objects.create(session=self.session, start_second=400, end_second=500)
        WatchSegment.objects.create(session=self.session, start_second=1200, end_second=1500)
        self.assertEqual(coverage_for_video(self.video, self.user), [[0, 600], [1200, 1500]])

    def test_duplicate_heartbeat_is_not_credited_twice(self):
        key = uuid.uuid4()
        first = heartbeat(user=self.user, session_id=self.session.id, key=key, position=0, playing=True)
        second = heartbeat(user=self.user, session_id=self.session.id, key=key, position=10, playing=True)
        self.assertEqual(first["credited"], 0)
        self.assertTrue(second["duplicate"])
        self.assertEqual(WatchEvent.objects.filter(session=self.session).count(), 1)

    def test_heartbeat_requires_enrollment(self):
        Enrollment.objects.filter(user=self.user, course=self.course).delete()
        with self.assertRaises(ValueError):
            heartbeat(user=self.user, session_id=self.session.id, key=uuid.uuid4(), position=0, playing=True)

    def test_heartbeat_credits_only_server_bounded_continuous_playback(self):
        baseline = timezone.now()
        self.session.last_heartbeat_at = baseline
        self.session.last_position = 30
        self.session.last_playing = True
        self.session.save()
        with patch("learning.services.timezone.now", return_value=baseline + timedelta(seconds=10)):
            result = heartbeat(user=self.user, session_id=self.session.id, key=uuid.uuid4(), position=40, playing=True)
        self.session.refresh_from_db()
        self.assertEqual(result["credited"], 10)
        self.assertEqual(self.session.verified_seconds, 10)
        self.assertEqual(coverage_for_video(self.video, self.user), [[30, 40]])

    def test_jump_is_not_credited_as_watched_coverage(self):
        baseline = timezone.now()
        self.session.last_heartbeat_at = baseline
        self.session.last_position = 30
        self.session.last_playing = True
        self.session.save()
        with patch("learning.services.timezone.now", return_value=baseline + timedelta(seconds=10)):
            result = heartbeat(user=self.user, session_id=self.session.id, key=uuid.uuid4(), position=500, playing=True)
        self.assertEqual(result["credited"], 0)
        self.assertEqual(coverage_for_video(self.video, self.user), [])

    def test_coverage_update_recalculates_completion_on_server(self):
        self.video.duration_seconds = 10
        self.video.save(update_fields=["duration_seconds"])
        baseline = timezone.now()
        self.session.last_heartbeat_at = baseline
        self.session.last_position = 0
        self.session.last_playing = True
        self.session.save()
        with patch("learning.services.timezone.now", return_value=baseline + timedelta(seconds=10)):
            heartbeat(user=self.user, session_id=self.session.id, key=uuid.uuid4(), position=10, playing=True)
        self.assertTrue(CompletionRecord.objects.get(user=self.user, course=self.course).completed)

    def test_automation_reminder_is_deduplicated(self):
        enrollment = Enrollment.objects.get(user=self.user, course=self.course)
        WatchSession.objects.filter(user=self.user, video__lesson__course=self.course).delete()
        now = timezone.now()
        Enrollment.objects.filter(pk=enrollment.pk).update(assigned_at=now-timedelta(hours=2))
        rule = AutomationRule.objects.create(name="Start reminder", kind=AutomationRule.Kind.NOT_STARTED, after_hours=1)
        self.assertEqual(run_automation_rules(now=now), 1)
        self.assertEqual(run_automation_rules(now=now), 0)
        self.assertEqual(Notification.objects.filter(rule=rule, user=self.user).count(), 1)


class PhoneAccountTests(TestCase):
    def test_phone_numbers_normalize_e164_digits_and_separators(self):
        self.assertEqual(normalize_phone_number("+98 912-123-4567"), "+989121234567")
        self.assertEqual(normalize_phone_number("+۹۸ (۹۱۲) ۱۲۳-۴۵۶۷"), "+989121234567")
        self.assertIsNone(normalize_phone_number("learner"))

    def test_password_login_accepts_normalized_phone(self):
        get_user_model().objects.create_user(username="+989121234567", password="A-long-test-password-123")
        client = APIClient(enforce_csrf_checks=True)
        client.get("/api/auth/csrf/")
        token = client.cookies["csrftoken"].value
        response = client.post("/api/auth/login/", {
            "username": "+۹۸ (۹۱۲) ۱۲۳-۴۵۶۷", "password": "A-long-test-password-123"
        }, format="json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(client.get("/api/auth/me/").data["username"], "+989121234567")


class ScriptLearningTests(TestCase):
    def setUp(self):
        self.admin=get_user_model().objects.create_superuser(username="admin-script",password="Password-test-9321")
        self.staff=get_user_model().objects.create_user(username="staff-script",password="Password-test-9321")
        self.client=APIClient()

    def test_admin_builds_script_assigns_staff_and_tracks_ordered_engagement(self):
        self.client.force_authenticate(self.admin)
        created=self.client.post("/api/admin/scripts/",{"title":"Team onboarding","description":"Role roadmap"},format="json")
        self.assertEqual(created.status_code,201,created.data)
        script_id=created.data["id"]
        first=self.client.post(f"/api/admin/scripts/{script_id}/resources/",{"title":"Welcome","kind":"text","ordering":0,"text_content":"Read carefully","estimated_seconds":5},format="json")
        second=self.client.post(f"/api/admin/scripts/{script_id}/resources/",{"title":"Knowledge check","kind":"test","ordering":1,"estimated_seconds":10,"quiz":[{"question":"Ready?","options":["Yes","No"],"answer_index":0,"pass_percent":80}]},format="json")
        self.assertEqual(first.status_code,201,first.data); self.assertEqual(second.status_code,201,second.data)
        assigned=self.client.post(f"/api/admin/scripts/{script_id}/assign/",{"user_ids":[self.staff.pk]},format="json")
        self.assertEqual(assigned.status_code,200,assigned.data)
        assignment=ScriptAssignment.objects.get(script_id=script_id,user=self.staff)
        self.client.force_authenticate(self.staff)
        student=self.client.get("/api/scripts/")
        self.assertEqual(student.status_code,200); self.assertEqual(student.data[0]["resources"][1]["state"],"locked")
        base=timezone.now()
        with patch("learning.views.timezone.now",return_value=base):
            self.client.post(f"/api/scripts/{assignment.pk}/resources/{first.data['id']}/activity/",{"action":"open"},format="json")
            self.client.post(f"/api/scripts/{assignment.pk}/resources/{first.data['id']}/activity/",{"action":"heartbeat","visible":True},format="json")
        with patch("learning.views.timezone.now",return_value=base+timedelta(seconds=7)):
            beat=self.client.post(f"/api/scripts/{assignment.pk}/resources/{first.data['id']}/activity/",{"action":"heartbeat","visible":True},format="json")
        self.assertEqual(beat.data["engaged_seconds"],7)
        completed=self.client.post(f"/api/scripts/{assignment.pk}/resources/{first.data['id']}/activity/",{"action":"complete"},format="json")
        self.assertEqual(completed.status_code,200)
        progress=ScriptResourceProgress.objects.get(assignment=assignment,resource_id=second.data["id"])
        self.assertEqual(progress.state,ScriptResourceProgress.State.AVAILABLE)
        self.client.post(f'/api/scripts/{assignment.pk}/acknowledge/',{},format='json')
        key=str(__import__('uuid').uuid4());self.client.post(f"/api/scripts/{assignment.pk}/resources/{second.data['id']}/activity/",{'action':'quiz_start','attempt_id':key},format='json')
        passed=self.client.post(f"/api/scripts/{assignment.pk}/resources/{second.data['id']}/activity/",{"action":"quiz_submit","answers":[0],"attempt_id":key},format="json")
        self.assertEqual(passed.data["passed"],True)
        actions = ScriptActivityEvent.objects.filter(assignment=assignment).values_list('action', flat=True)
        self.assertCountEqual(actions, [
            'open', 'heartbeat', 'heartbeat', 'complete', 'path_acknowledged',
            'quiz_started', 'exam_presence', 'quiz_passed', 'script_completed',
        ])
        self.client.force_authenticate(self.admin)
        report=self.client.get("/api/admin/script-performance/")
        self.assertEqual(report.status_code,200); self.assertEqual(report.data[0]["rating"],"excellent")

    def test_staff_cannot_read_unassigned_scripts_or_admin_reports(self):
        script=Script.objects.create(title="Private")
        resource=ScriptResource.objects.create(script=script,title="First step",kind=ScriptResource.Kind.TEXT,text_content="Secret")
        self.client.force_authenticate(self.staff)
        self.assertEqual(self.client.get("/api/scripts/").data,[])
        self.assertEqual(self.client.get("/api/admin/script-performance/").status_code,403)


class HomeRouteTests(TestCase):
    @override_settings(DEBUG=True)
    def test_development_root_serves_the_frontend_and_assets(self):
        with TemporaryDirectory() as directory:
            dist = Path(directory)
            (dist / "assets").mkdir()
            (dist / "fonts").mkdir()
            (dist / "index.html").write_text('<div id="root"></div><script src="/assets/app.js"></script>')
            (dist / "assets" / "app.js").write_text("window.hamrahReady = true;")
            (dist / "fonts" / "noto.ttf").write_bytes(b"font asset")
            with patch("config.urls.FRONTEND_DIST", dist):
                page = self.client.get("/")
                asset = self.client.get("/assets/app.js")
                font = self.client.get("/fonts/noto.ttf")
                try:
                    self.assertEqual(page.status_code, 200)
                    self.assertContains(page, 'id="root"')
                    self.assertEqual(asset.status_code, 200)
                    self.assertContains(asset, "hamrahReady")
                    self.assertEqual(font.status_code, 200)
                    self.assertEqual(b"".join(font.streaming_content), b"font asset")
                finally:
                    page.close();asset.close();font.close()

    @override_settings(DEBUG=True)
    def test_development_root_explains_when_frontend_build_is_missing(self):
        with TemporaryDirectory() as directory, patch("config.urls.FRONTEND_DIST", Path(directory)):
            response = self.client.get("/")
        self.assertEqual(response.status_code, 503)
        self.assertContains(response, "npm run build", status_code=503)

    @override_settings(DEBUG=False, SECURE_SSL_REDIRECT=False)
    def test_production_root_returns_service_links(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("api_docs", response.json())


@override_settings(SECURE_SSL_REDIRECT=False)
class AdminEvidenceTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(username="evidence-admin", password="A-long-test-password-123")
        self.client = Client()
        self.client.force_login(self.admin)

    def test_attendance_and_completion_records_cannot_be_created_in_admin(self):
        for model in ("watchsession", "watchevent", "watchsegment", "completionrecord", "auditlog", "notification"):
            with self.subTest(model=model):
                response = self.client.get(f"/django-admin/learning/{model}/add/")
                self.assertEqual(response.status_code, 403)

@override_settings(SECURE_SSL_REDIRECT=False)
class APIPermissionTests(TestCase):
    def setUp(self):
        self.student = get_user_model().objects.create_user(username="learner", password="A-long-test-password-123")
        self.other = get_user_model().objects.create_user(username="other", password="A-long-test-password-123")
        self.course = Course.objects.create(title="Assigned", is_published=True)
        self.other_course = Course.objects.create(title="Private to another learner", is_published=True)
        self.lesson = Lesson.objects.create(course=self.course, title="Lesson")
        self.video = Video.objects.create(lesson=self.lesson, title="Lesson video", duration_seconds=90, storage_key="lesson/video.mp4", status=Video.Status.READY)
        Enrollment.objects.create(user=self.student, course=self.course)
        Enrollment.objects.create(user=self.other, course=self.other_course)
        self.client = APIClient()

    def test_course_list_is_scoped_to_enrollment(self):
        self.client.force_authenticate(self.student)
        response = self.client.get("/api/courses/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["title"] for item in response.data["results"]] if isinstance(response.data, dict) else [item["title"] for item in response.data], ["Assigned"])

    def test_student_cannot_start_unassigned_video_or_read_other_progress(self):
        self.client.force_authenticate(self.other)
        response = self.client.post("/api/watch/start/", {"video_id": str(self.video.id)}, format="json")
        self.assertEqual(response.status_code, 404)
        response = self.client.get(f"/api/courses/{self.course.id}/progress/")
        self.assertEqual(response.status_code, 404)

    @override_settings(DEBUG=False, SECURE_SSL_REDIRECT=False)
    def test_stream_uses_internal_redirect_and_checks_session_owner(self):
        self.client.force_authenticate(self.student)
        started = self.client.post("/api/watch/start/", {"video_id":str(self.video.id)}, format="json")
        self.assertEqual(started.status_code, 201)
        stream_url = started.data["playback_url"]
        stream = self.client.get(stream_url)
        self.assertEqual(stream.status_code, 200)
        self.assertEqual(stream["X-Accel-Redirect"], "/_private_video/lesson/video.mp4")
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(stream_url).status_code, 404)

    def test_debug_stream_reads_private_file_without_nginx(self):
        self.client.force_authenticate(self.student)
        with TemporaryDirectory() as directory, override_settings(DEBUG=True, VIDEO_ROOT=Path(directory)):
            media = Path(directory) / self.video.storage_key
            media.parent.mkdir(parents=True, exist_ok=True)
            media.write_bytes(b"local development video bytes")
            started = self.client.post("/api/watch/start/", {"video_id":str(self.video.id)}, format="json")
            stream = self.client.get(started.data["playback_url"])
            self.assertEqual(stream.status_code, 200)
            self.assertEqual(b"".join(stream.streaming_content), b"local development video bytes")

    def test_login_requires_csrf_even_for_anonymous_users(self):
        client = APIClient(enforce_csrf_checks=True)
        client.get("/api/auth/csrf/")
        payload = {"username":"learner", "password":"A-long-test-password-123"}
        denied = client.post("/api/auth/login/", payload, format="json")
        self.assertEqual(denied.status_code, 403)
        token = client.cookies["csrftoken"].value
        allowed = client.post("/api/auth/login/", payload, format="json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(allowed.status_code, 400)

    def test_student_cannot_read_admin_dashboard(self):
        self.client.force_authenticate(self.student)
        response = self.client.get("/api/admin/dashboard/")
        self.assertEqual(response.status_code, 403)

    def test_student_cannot_mark_another_users_notification_read(self):
        notification = Notification.objects.get(user=self.student, kind="course_assigned")
        self.client.force_authenticate(self.other)
        response = self.client.post(f"/api/notifications/{notification.id}/read/")
        self.assertEqual(response.status_code, 404)

    def test_staff_can_assign_course_and_welcome_notification_is_created(self):
        staff = get_user_model().objects.create_user(username="admin", password="A-long-test-password-123", is_staff=True)
        grant_legacy_admin(staff)
        new_user = get_user_model().objects.create_user(username="new-learner", password="A-long-test-password-123")
        self.client.force_authenticate(staff)
        response = self.client.post("/api/admin/enrollments/", {"user":new_user.pk,"course":str(self.course.id)}, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertTrue(Enrollment.objects.filter(user=new_user, course=self.course, assigned_by=staff).exists())
        self.assertTrue(Notification.objects.filter(user=new_user, kind="course_assigned").exists())

    def test_staff_can_list_course_assignments_and_revoke_course_access(self):
        staff = get_user_model().objects.create_user(username="course-admin", password="A-long-test-password-123", is_staff=True)
        grant_legacy_admin(staff)
        learner = get_user_model().objects.create_user(username="course-learner", password="A-long-test-password-123")
        self.client.force_authenticate(staff)
        created = self.client.post("/api/admin/enrollments/", {"user": learner.pk, "course": str(self.course.id)}, format="json")
        self.assertEqual(created.status_code, 201)
        listed = self.client.get("/api/admin/enrollments/")
        self.assertEqual(listed.status_code, 200)
        enrollment = next(row for row in listed.data["results"] if row["id"] == created.data["id"])
        self.assertEqual(enrollment["phone_number"], learner.username)
        self.assertEqual(enrollment["course_title"], self.course.title)
        session = WatchSession.objects.create(user=learner, video=self.video)
        revoked = self.client.delete(f"/api/admin/enrollments/{created.data['id']}/")
        self.assertEqual(revoked.status_code, 204)
        session.refresh_from_db()
        self.assertEqual(session.status, WatchSession.Status.REVOKED)
        self.assertTrue(AuditLog.objects.filter(actor=staff, action="course_assignment_removed", object_id=str(created.data["id"])).exists())

    def test_revoking_course_preserves_active_session_with_individual_video_grant(self):
        staff = get_user_model().objects.create_user(username="course-admin-2", password="A-long-test-password-123", is_staff=True)
        grant_legacy_admin(staff)
        learner = get_user_model().objects.create_user(username="course-learner-2", password="A-long-test-password-123")
        enrollment = Enrollment.objects.create(user=learner, course=self.course, assigned_by=staff)
        VideoAssignment.objects.create(user=learner, video=self.video, assigned_by=staff)
        session = WatchSession.objects.create(user=learner, video=self.video)
        self.client.force_authenticate(staff)
        response = self.client.delete(f"/api/admin/enrollments/{enrollment.id}/")
        self.assertEqual(response.status_code, 204)
        session.refresh_from_db()
        self.assertEqual(session.status, WatchSession.Status.ACTIVE)

    def test_student_cannot_manage_course_assignments(self):
        self.client.force_authenticate(self.student)
        self.assertEqual(self.client.get("/api/admin/enrollments/").status_code, 403)
        self.assertEqual(self.client.post("/api/admin/enrollments/", {"user": self.student.pk, "course": str(self.other_course.id)}, format="json").status_code, 403)

    def test_staff_can_manage_automation_rules_and_mutations_are_audited(self):
        staff = get_user_model().objects.create_user(username="rules-admin", password="A-long-test-password-123", is_staff=True)
        grant_legacy_admin(staff)
        self.client.force_authenticate(staff)
        response = self.client.post("/api/admin/automation-rules/", {"name":"Weekly nudge","kind":"low_progress","enabled":True,"after_hours":168,"min_progress_percent":50}, format="json")
        self.assertEqual(response.status_code, 201)
        rule_id = response.data["id"]
        response = self.client.patch(f"/api/admin/automation-rules/{rule_id}/", {"enabled":False}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(AuditLog.objects.filter(actor=staff, object_type="learning.AutomationRule").count(), 2)

    def test_superuser_can_create_phone_account_with_otp_login(self):
        admin = get_user_model().objects.create_superuser(username="phone-admin", password="A-long-test-password-123")
        self.client.force_authenticate(admin)
        response = self.client.post("/api/admin/users/", {
            "phone_number": "+98 912-123-4567", "first_name": "Learner", "role": "learner"
        }, format="json")
        self.assertEqual(response.status_code, 201)
        user = get_user_model().objects.get(username="+989121234567")
        self.assertFalse(user.has_usable_password())
        self.assertEqual(response.data["login_method"], "otp")
        self.assertFalse(user.is_staff)
        self.assertFalse(AuditLog.objects.filter(object_id=str(user.pk), metadata__has_key="password").exists())
        duplicate = self.client.post("/api/admin/users/", {"phone_number":"+989121234567"}, format="json")
        self.assertEqual(duplicate.status_code, 400)

    def test_video_assignment_grants_only_that_video_and_revokes_access_on_delete(self):
        staff = get_user_model().objects.create_user(username="video-admin", password="A-long-test-password-123", is_staff=True, is_superuser=True)
        grant_legacy_admin(staff)
        assigned_video = self.video
        assigned_video.status = Video.Status.READY
        assigned_video.save(update_fields=["status"])
        hidden_video = Video.objects.create(lesson=self.lesson, title="Unassigned video", duration_seconds=60, storage_key="lesson/hidden.mp4", status=Video.Status.READY)
        self.client.force_authenticate(staff)
        created = self.client.post("/api/admin/video-assignments/", {"user":self.other.pk,"video":str(assigned_video.pk)}, format="json")
        self.assertEqual(created.status_code, 201)
        self.assertTrue(VideoAssignment.objects.filter(user=self.other, video=assigned_video).exists())
        self.assertTrue(Notification.objects.filter(user=self.other, kind="video_assigned").exists())

        self.client.force_authenticate(self.other)
        summary = self.client.get("/api/student/summary/")
        assigned_course = next(item for item in summary.data["courses"] if item["id"] == str(self.course.id))
        visible = [video["id"] for lesson in assigned_course["lessons"] for video in lesson["videos"]]
        self.assertEqual(visible, [str(assigned_video.id)])
        outline = self.client.get(f"/api/courses/{self.course.id}/")
        outline_videos = [video["id"] for lesson in outline.data["lessons"] for video in lesson["videos"]]
        self.assertEqual(outline_videos, [str(assigned_video.id)])
        started = self.client.post("/api/watch/start/", {"video_id":str(assigned_video.id)}, format="json")
        self.assertEqual(started.status_code, 201)
        self.assertEqual(self.client.post("/api/watch/start/", {"video_id":str(hidden_video.id)}, format="json").status_code, 404)

        self.client.force_authenticate(staff)
        assignment = VideoAssignment.objects.get(user=self.other, video=assigned_video)
        removed = self.client.delete(f"/api/admin/video-assignments/{assignment.id}/")
        self.assertEqual(removed.status_code, 204)
        self.assertEqual(WatchSession.objects.get(pk=started.data["session_id"]).status, WatchSession.Status.REVOKED)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(f"/api/courses/{self.course.id}/").status_code, 404)

    def test_staff_can_upload_and_assign_a_private_video_file(self):
        staff = get_user_model().objects.create_superuser(username="upload-admin", password="A-long-test-password-123")
        with TemporaryDirectory() as directory:
            with override_settings(VIDEO_ROOT=Path(directory), DEBUG=True):
                self.client.force_authenticate(staff)
                video_bytes = b"\x00\x00\x00\x18ftypmp42" + b"test"
                upload = SimpleUploadedFile("lesson.mp4", video_bytes, content_type="video/mp4")
                response = self.client.post("/api/admin/video-assignments/", {
                    "user": self.other.pk, "lesson": str(self.lesson.pk), "title": "Uploaded lesson",
                    "duration_seconds": "120", "uploaded_file": upload,
                }, format="multipart")
                self.assertEqual(response.status_code, 201, response.data)
                video = Video.objects.get(pk=response.data["video"])
                self.assertEqual(video.status, Video.Status.READY)
                self.assertEqual(video.file_size, len(video_bytes))
                self.assertTrue((Path(directory) / video.storage_key).is_file())
                self.assertTrue(VideoAssignment.objects.filter(user=self.other, video=video).exists())
                self.client.force_authenticate(self.other)
                started = self.client.post("/api/watch/start/", {"video_id": str(video.pk)}, format="json")
                self.assertEqual(started.status_code, 201)
                stream = self.client.get(started.data["playback_url"])
                self.assertEqual(b"".join(stream.streaming_content), video_bytes)

    def test_admin_can_send_text_and_private_audio_only_to_selected_user(self):
        staff = get_user_model().objects.create_superuser(username="message-admin", password="A-long-test-password-123")
        with TemporaryDirectory() as directory:
            with override_settings(VIDEO_ROOT=Path(directory)):
                self.client.force_authenticate(staff)
                audio_bytes = b"ID3 private test audio"
                upload = SimpleUploadedFile("note.mp3", audio_bytes, content_type="audio/mpeg")
                sent = self.client.post("/api/admin/direct-messages/", {
                    "user": self.student.pk, "title": "Important note", "body": "Please review this message.", "audio_file": upload,
                }, format="multipart")
                self.assertEqual(sent.status_code, 201, sent.data)
                self.assertEqual(sent.data["phone_number"], self.student.username)
                self.assertTrue(Notification.objects.filter(user=self.student, kind="direct_message").exists())

                self.client.force_authenticate(self.student)
                inbox = self.client.get("/api/messages/")
                self.assertEqual(inbox.status_code, 200)
                self.assertEqual(inbox.data["results"][0]["body"], "Please review this message.")
                audio = self.client.get(sent.data["audio_url"])
                self.assertEqual(audio.status_code, 200)
                self.assertEqual(b"".join(audio.streaming_content), audio_bytes)
                probe = self.client.get(sent.data["audio_url"], HTTP_RANGE="bytes=0-1")
                self.assertEqual(probe.status_code, 206)
                self.assertEqual(probe["Content-Range"], f"bytes 0-1/{len(audio_bytes)}")
                self.assertEqual(b"".join(probe.streaming_content), audio_bytes[:2])
                with override_settings(LMS_ACCEL_MEDIA=True):
                    private = self.client.get(sent.data["audio_url"], HTTP_RANGE="bytes=0-1")
                    self.assertTrue(private["X-Accel-Redirect"].startswith("/_private_video/"))
                    self.assertEqual(private["Cache-Control"], "private, no-store")

                read = self.client.post(f"/api/messages/{sent.data['id']}/read/")
                self.assertEqual(read.status_code, 200)
                self.assertIsNotNone(read.data["read_at"])

                self.client.force_authenticate(self.other)
                self.assertEqual(self.client.get("/api/messages/").data["results"], [])
                self.assertEqual(self.client.get(sent.data["audio_url"]).status_code, 404)
                self.assertEqual(self.client.post(f"/api/messages/{sent.data['id']}/read/").status_code, 404)

    def test_direct_message_requires_text_or_audio(self):
        staff = get_user_model().objects.create_superuser(username="message-validation-admin", password="A-long-test-password-123")
        self.client.force_authenticate(staff)
        response = self.client.post("/api/admin/direct-messages/", {"user": self.student.pk}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_superuser_creates_admin_staff_edits_learner_and_superuser_deletes_admin(self):
        staff = get_user_model().objects.create_user(username="account-manager", password="A-long-test-password-123", is_staff=True)
        grant_legacy_admin(staff)
        self.client.force_authenticate(staff)
        denied = self.client.post("/api/admin/users/", {"phone_number": "+15555550991", "first_name": "Admin", "role": "admin"}, format="json")
        self.assertEqual(denied.status_code,403)
        root=get_user_model().objects.create_superuser(username="account-root",password=None)
        self.client.force_authenticate(root)
        created = self.client.post("/api/admin/users/", {"phone_number": "+15555550991", "first_name": "Admin", "role": "admin"}, format="json")
        self.assertEqual(created.status_code, 201)
        account = get_user_model().objects.get(pk=created.data["id"])
        self.assertTrue(account.is_staff)
        self.assertFalse(account.has_usable_password())

        self.client.force_authenticate(staff)
        updated = self.client.patch(f"/api/admin/users/{self.other.pk}/", {
            "phone_number": "+15555550992", "first_name": "Edited", "last_name": "Learner", "is_active": False,
        }, format="json")
        self.assertEqual(updated.status_code, 200)
        self.other.refresh_from_db()
        self.assertEqual(self.other.username, "+15555550992")
        self.assertEqual(self.other.first_name, "Edited")
        self.assertFalse(self.other.is_active)

        reset = self.client.post(f"/api/admin/users/{account.pk}/reset-password/")
        self.assertEqual(reset.status_code, 403)
        account.refresh_from_db()
        self.assertFalse(account.has_usable_password())

        self.assertEqual(self.client.delete(f"/api/admin/users/{account.pk}/").status_code,403)
        self.client.force_authenticate(root)
        deleted = self.client.delete(f"/api/admin/users/{account.pk}/")
        self.assertEqual(deleted.status_code, 204)
        self.assertFalse(get_user_model().objects.filter(pk=account.pk).exists())
        self.assertTrue(AuditLog.objects.filter(action="account_deleted", object_id=str(account.pk)).exists())

    def test_admin_account_deletion_protects_self_and_superusers(self):
        staff = get_user_model().objects.create_user(username="protected-manager", password="A-long-test-password-123", is_staff=True)
        grant_legacy_admin(staff)
        root = get_user_model().objects.create_superuser(username="protected-root", password="A-long-test-password-123")
        self.client.force_authenticate(staff)
        self.assertEqual(self.client.delete(f"/api/admin/users/{staff.pk}/").status_code, 400)
        self.assertEqual(self.client.delete(f"/api/admin/users/{root.pk}/").status_code, 403)

    def test_admin_course_lesson_and_video_crud_is_audited(self):
        staff = get_user_model().objects.create_user(username="content-manager", password="A-long-test-password-123", is_staff=True)
        grant_legacy_admin(staff)
        with TemporaryDirectory() as directory, override_settings(VIDEO_ROOT=Path(directory)):
            self.client.force_authenticate(staff)
            course_response = self.client.post("/api/admin/courses/", {"title": "Managed course", "description": "Course detail", "is_published": True, "min_coverage_percent": 70}, format="json")
            self.assertEqual(course_response.status_code, 201, course_response.data)
            course_id = course_response.data["id"]
            lesson_response = self.client.post("/api/admin/lessons-manage/", {"course": course_id, "title": "Managed lesson", "description": "Lesson detail", "ordering": 1, "required": True}, format="json")
            self.assertEqual(lesson_response.status_code, 201, lesson_response.data)
            lesson_id = lesson_response.data["id"]
            video_bytes = b"\x00\x00\x00\x18ftypmp42video"
            video_response = self.client.post("/api/admin/library-videos/", {
                "lesson": lesson_id, "title": "Managed video", "duration_seconds": 60,
                "uploaded_file": SimpleUploadedFile("managed.mp4", video_bytes, content_type="video/mp4"),
            }, format="multipart")
            self.assertEqual(video_response.status_code, 201, video_response.data)
            video_id = video_response.data["id"]
            video_path = Path(directory) / Video.objects.get(pk=video_id).storage_key
            self.assertTrue(video_path.is_file())
            self.assertEqual(self.client.patch(f"/api/admin/library-videos/{video_id}/", {"title": "Renamed video"}, format="json").status_code, 200)
            self.assertEqual(self.client.patch(f"/api/admin/lessons-manage/{lesson_id}/", {"title": "Renamed lesson"}, format="json").status_code, 200)
            self.assertEqual(self.client.patch(f"/api/admin/courses/{course_id}/", {"description": "Updated course"}, format="json").status_code, 200)
            self.assertEqual(AuditLog.objects.filter(actor=staff, object_type__in=["learning.Course", "learning.Lesson", "learning.Video"]).count(), 6)
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.client.delete(f"/api/admin/courses/{course_id}/").status_code, 204)
            self.assertFalse(video_path.exists())

    def test_admin_can_filter_and_review_sessions_and_export_audit(self):
        staff = get_user_model().objects.create_user(username="review-manager", password="A-long-test-password-123", is_staff=True)
        grant_legacy_admin(staff)
        session = WatchSession.objects.create(user=self.student, video=self.video)
        event = WatchEvent.objects.create(session=session, idempotency_key=uuid.uuid4(), kind="play", position=3)
        WatchSegment.objects.create(session=session, start_second=0, end_second=3)
        self.client.force_authenticate(staff)
        listing = self.client.get("/api/admin/watch-sessions/?status=active&search=Lesson%20video")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.data["results"][0]["id"], str(session.pk))
        detail = self.client.get(f"/api/admin/watch-sessions/{session.pk}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["events"][0]["id"], str(event.pk))
        self.assertEqual(len(detail.data["segments"]), 1)
        audit = self.client.get("/api/admin/audit-logs/?search=review-manager")
        self.assertEqual(audit.status_code, 200)
        self.assertGreaterEqual(audit.data["count"], 0)
        export = self.client.get("/api/admin/audit-logs.csv")
        self.assertEqual(export.status_code, 200)
        self.assertIn("learning-audit-report.csv", export["Content-Disposition"])
        self.client.force_authenticate(self.student)
        self.assertEqual(self.client.get("/api/admin/watch-sessions/").status_code, 403)
        self.assertEqual(self.client.get("/api/admin/audit-logs/").status_code, 403)

class ScriptWorkflowRegressionTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_user(username='script-manager', is_staff=True)
        grant_legacy_admin(self.admin)
        self.staff = get_user_model().objects.create_user(username='script-staff')
        self.other = get_user_model().objects.create_user(username='script-other')
        self.client = APIClient()
        self.script = Script.objects.create(title='Support onboarding')
        self.first = ScriptResource.objects.create(script=self.script, title='Read', kind='text', text_content='Private reading', ordering=0)
        self.quiz = ScriptResource.objects.create(script=self.script, title='Test', kind='test', ordering=0, quiz=[{'question':'Ready?', 'options':['Yes','No'], 'answer_index':0}])
        # Match deterministic ordering even for resources sharing an ordering number.
        self.first.ordering = 0
        self.quiz.ordering = 1
        self.quiz.save()
        self.client.force_authenticate(self.admin)
        self.client.post(f'/api/admin/scripts/{self.script.pk}/assign/', {'user_ids':[self.staff.pk]}, format='json')
        self.assignment = ScriptAssignment.objects.get(script=self.script)
        self.client.force_authenticate(self.staff)

    def activity(self, resource, **data):
        from .models import QuizAttempt
        if resource.kind=='test' and data.get('action') in ('answer','quiz_submit','quiz_cheat'):
            attempt=QuizAttempt.objects.filter(assignment=self.assignment,resource=resource,finished_at__isnull=True).first()
            if not attempt:
                self.client.post(f'/api/scripts/{self.assignment.pk}/acknowledge/',{},format='json')
                key=str(__import__('uuid').uuid4())
                self.client.post(f'/api/scripts/{self.assignment.pk}/resources/{resource.pk}/activity/',{'action':'quiz_start','attempt_id':key},format='json')
                data['attempt_id']=key
            else:data['attempt_id']=str(attempt.pk)
        return self.client.post(f'/api/scripts/{self.assignment.pk}/resources/{resource.pk}/activity/', data, format='json')

    def test_quiz_cannot_be_bypassed_and_locked_content_is_redacted(self):
        payload = self.client.get('/api/scripts/').data[0]
        self.assertEqual(payload['resources'][1]['quiz'], [])
        self.assertEqual(self.activity(self.quiz, action='complete').status_code, 403)
        self.assertEqual(self.activity(self.first, action='quiz_submit', answers=[]).status_code, 400)
        self.assertEqual(self.activity(self.first, action='complete').status_code, 200)
        self.assertEqual(self.activity(self.quiz, action='complete').status_code, 400)
        self.assertFalse(self.activity(self.quiz, action='quiz_submit', answers=[1]).data['passed'])
        self.activity(self.first,action='complete')
        self.activity(self.first,action='seek',position_seconds=2.75)
        self.assertTrue(self.activity(self.quiz, action='quiz_submit', answers=[0]).data['passed'])

    def test_fractional_seconds_and_visibility_and_log_access(self):
        base = timezone.now()
        with patch('learning.views.timezone.now', return_value=base):
            self.activity(self.first, action='open')
        with patch('learning.views.timezone.now', return_value=base+timedelta(seconds=.8)):
            self.activity(self.first, action='heartbeat', visible=True)
        with patch('learning.views.timezone.now', return_value=base+timedelta(seconds=1.6)):
            self.activity(self.first, action='heartbeat', visible=True)
            self.activity(self.first, action='visibility_hidden')
        with patch('learning.views.timezone.now', return_value=base+timedelta(seconds=60)):
            self.activity(self.first, action='heartbeat', visible=False)
        progress = ScriptResourceProgress.objects.get(assignment=self.assignment, resource=self.first)
        self.assertAlmostEqual(progress.engaged_seconds, 1.6)
        self.assertAlmostEqual(progress.page_seconds, 1.6)
        url = f'/api/admin/script-assignments/{self.assignment.pk}/activity/'
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_authenticate(self.admin)
        log = self.client.get(url)
        self.assertEqual(log.status_code, 200)
        self.assertEqual(log.data['count'], 5)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.activity(self.first, action='open').status_code, 404)

    def test_assignment_is_idempotent_and_incremental_stages_preserve_progress(self):
        self.client.force_authenticate(self.admin)
        result = self.client.post(f'/api/admin/scripts/{self.script.pk}/assign/', {'user_ids':[self.staff.pk]}, format='json')
        self.assertEqual(result.data, {'assigned':0, 'already_assigned':1})
        self.assertEqual(self.client.delete(f'/api/admin/script-resources/{self.first.pk}/').status_code, 409)
        before=list(self.assignment.progress.values_list('resource_id','state','engaged_seconds'))
        self.assertEqual(self.client.post(f'/api/admin/scripts/{self.script.pk}/resources/', {'title':'Added', 'kind':'text','text_content':'New lesson'}, format='json').status_code, 201)
        for resource_id,state,engaged in before:
            row=self.assignment.progress.get(resource_id=resource_id)
            self.assertEqual((row.state,row.engaged_seconds),(state,engaged))

    def test_tied_ordering_unlocks_next_resource(self):
        self.quiz.ordering = 0
        self.quiz.save()
        self.assertEqual(self.activity(self.first, action='complete').status_code, 200)
        self.assertEqual(ScriptResourceProgress.objects.get(assignment=self.assignment, resource=self.quiz).state, 'available')

    @patch('learning.media_duration.probe_duration',return_value=100)
    def test_paused_media_tracks_page_time_without_playback_credit(self,probe):
        self.first.kind = 'audio'
        self.first.estimated_seconds = 100
        self.first.save()
        base = timezone.now()
        with patch('learning.views.timezone.now', return_value=base):
            self.activity(self.first, action='open')
        with patch('learning.views.timezone.now', return_value=base+timedelta(seconds=3)):
            self.activity(self.first, action='heartbeat', visible=True, playing=False, position_seconds=0)
        progress = ScriptResourceProgress.objects.get(assignment=self.assignment, resource=self.first)
        self.assertEqual(progress.page_seconds, 3)
        self.assertEqual(progress.engaged_seconds, 0)
        self.assertEqual(self.activity(self.first, action='complete').status_code, 400)
        self.assertEqual(self.activity(self.first, action='heartbeat', position_seconds='invalid').status_code, 400)

    def test_repeated_completion_does_not_unlock_later_stages(self):
        third = ScriptResource.objects.create(script=self.script, title='Third', kind='text', ordering=2)
        ScriptResourceProgress.objects.create(assignment=self.assignment, resource=third, state='locked')
        self.assertEqual(self.activity(self.first, action='complete').status_code, 200)
        self.assertEqual(self.activity(self.first, action='complete').status_code, 200)
        self.assertEqual(ScriptResourceProgress.objects.get(assignment=self.assignment, resource=third).state, 'locked')

    def test_quiz_choices_and_fractional_media_position_survive_reload(self):
        self.activity(self.first, action='complete')
        saved = self.activity(self.quiz, action='answer', answers=[1])
        self.assertEqual(saved.status_code, 200)
        payload = self.client.get('/api/scripts/').data[0]
        self.assertEqual(payload['resources'][1]['quiz_answers'], [1])
        failed = self.activity(self.quiz, action='quiz_submit', answers=[1])
        self.assertFalse(failed.data['passed'])
        self.assertEqual(self.assignment.quiz_attempts.first().answers,[1])
        self.activity(self.first,action='complete')
        self.activity(self.first,action='seek',position_seconds=2.75)
        self.assertTrue(self.activity(self.quiz, action='quiz_submit', answers=[0]).data['passed'])
        self.assertEqual(self.client.get('/api/scripts/').data[0]['resources'][1]['quiz_answers'], [0])
        self.activity(self.first, action='seek', position_seconds=2.75)
        self.assertEqual(self.client.get('/api/scripts/').data[0]['resources'][0]['position_seconds'], 2.75)

    @patch('learning.media_duration.probe_duration',return_value=5)
    def test_terminal_event_saves_last_playback_interval_without_heartbeat(self,probe):
        self.first.kind='audio';self.first.estimated_seconds=5;self.first.save()
        base=timezone.now()
        with patch('learning.views.timezone.now', return_value=base):
            self.activity(self.first, action='play', position_seconds=0)
        with patch('learning.views.timezone.now', return_value=base+timedelta(seconds=4.25)):
            response=self.activity(self.first, action='pause', position_seconds=4.25)
        self.assertEqual(response.status_code,200)
        progress=ScriptResourceProgress.objects.get(assignment=self.assignment,resource=self.first)
        self.assertAlmostEqual(progress.engaged_seconds,4.25)
        self.assertAlmostEqual(progress.page_seconds,4.25)
        self.assertEqual(self.activity(self.first,action='complete').status_code,200)

    def test_other_browser_session_cannot_keep_crediting_time(self):
        first_session=str(uuid.uuid4()); second_session=str(uuid.uuid4())
        self.assertEqual(self.activity(self.first, action='open', session_id=first_session).status_code,200)
        self.assertEqual(self.activity(self.first, action='open', session_id=second_session).status_code,200)
        self.assertEqual(self.activity(self.first, action='heartbeat', session_id=first_session).status_code,409)
        self.assertEqual(self.activity(self.first, action='heartbeat', session_id=second_session).status_code,200)

    def test_reorder_is_atomic_complete_and_frozen_after_assignment(self):
        self.client.force_authenticate(self.admin)
        url=f'/api/admin/scripts/{self.script.pk}/reorder/'
        self.assertEqual(self.client.post(url,{'resource_ids':[str(self.quiz.pk),str(self.first.pk)]},format='json').status_code,409)
        draft=Script.objects.create(title='Draft')
        a=ScriptResource.objects.create(script=draft,title='A',kind='text')
        b=ScriptResource.objects.create(script=draft,title='B',kind='text')
        url=f'/api/admin/scripts/{draft.pk}/reorder/'
        self.assertEqual(self.client.post(url,{'resource_ids':[str(a.pk),str(a.pk)]},format='json').status_code,400)
        self.assertEqual(self.client.post(url,{'resource_ids':[str(b.pk),str(a.pk)]},format='json').status_code,200)
        self.assertEqual(list(draft.resources.values_list('title',flat=True)),['B','A'])

    def test_private_upload_is_previewable_by_manager_and_gated_for_staff(self):
        with TemporaryDirectory() as directory, override_settings(VIDEO_ROOT=Path(directory)):
            draft=Script.objects.create(title='Documents')
            self.client.force_authenticate(self.admin)
            asset=self.client.post('/api/admin/files/',{'kind':'document','file':SimpleUploadedFile('guide.pdf',b'%PDF-1.4\n%%EOF',content_type='application/pdf')},format='multipart')
            created=self.client.post(f'/api/admin/scripts/{draft.pk}/resources/',{'title':'PDF','kind':'document','library_file_id':asset.data['id']},format='json')
            self.assertEqual(created.status_code,201)
            url=f"/api/scripts/resources/{created.data['id']}/file/"
            response=self.client.get(url)
            self.assertEqual(response.status_code,200)
            self.assertEqual(response['X-Frame-Options'],'SAMEORIGIN')
            self.assertEqual(b''.join(response.streaming_content),b'%PDF-1.4\n%%EOF')
            self.client.force_authenticate(self.other)
            self.assertEqual(self.client.get(url).status_code,404)

    def test_invalid_answers_and_non_finite_positions_are_rejected(self):
        self.activity(self.first,action='complete')
        self.assertEqual(self.activity(self.quiz,action='answer',answers=[False]).status_code,400)
        self.assertEqual(self.activity(self.quiz,action='quiz_submit',answers=[False]).status_code,400)
        self.activity(self.quiz,action='quiz_submit',answers=[0])
        self.assertEqual(self.activity(self.first,action='heartbeat',position_seconds='NaN').status_code,400)
        self.assertEqual(self.activity(self.first,action='heartbeat',position_seconds='Infinity').status_code,400)

    def test_media_byte_ranges_support_resume_and_remain_private(self):
        with TemporaryDirectory() as directory, override_settings(VIDEO_ROOT=Path(directory)):
            path=Path(directory)/'audio.wav'
            contents=b'RIFF1234WAVE'+bytes(range(100))
            path.write_bytes(contents)
            self.first.kind='audio';self.first.storage_key='audio.wav';self.first.mime_type='audio/wav';self.first.save()
            url=f'/api/scripts/resources/{self.first.pk}/file/'
            response=self.client.get(url,HTTP_RANGE='bytes=10-19')
            self.assertEqual(response.status_code,206)
            self.assertEqual(response['Content-Range'],f'bytes 10-19/{len(contents)}')
            self.assertEqual(response['Content-Length'],'10')
            self.assertEqual(b''.join(response.streaming_content),contents[10:20])
            suffix=self.client.get(url,HTTP_RANGE='bytes=-5')
            self.assertEqual(b''.join(suffix.streaming_content),contents[-5:])
            self.assertEqual(self.client.get(url,HTTP_RANGE='bytes=999-').status_code,416)
            self.client.force_authenticate(self.other)
            self.assertEqual(self.client.get(url,HTTP_RANGE='bytes=10-19').status_code,404)

    @patch('learning.media_duration.probe_duration',return_value=1)
    def test_open_preserves_resume_position_and_does_not_complete_by_rounding(self,probe):
        progress=ScriptResourceProgress.objects.get(assignment=self.assignment,resource=self.first)
        self.first.kind='audio';self.first.estimated_seconds=1;self.first.save()
        progress.position_seconds=.75;progress.engaged_seconds=.75;progress.save()
        self.activity(self.first,action='open',position_seconds=0)
        progress.refresh_from_db()
        self.assertEqual(progress.position_seconds,.75)
        self.assertEqual(self.activity(self.first,action='complete').status_code,400)
