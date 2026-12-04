from . import admin_absence_leave
from . import attendance_schedule
from . import absence_resolution
from . import attendance_overview
from . import fine_management
from . import payroll_payments
from . import payroll
from . import payroll_settings
from . import leave_rules
from .attendance_holidays import holidays
from .attendance_suspension import suspensions
from . import attendance_recovery
from . import leave_requests, leave_access
from . import attendance_roster
from . import attendance_report
from . import iranhls
from django.urls import path
from rest_framework.routers import DefaultRouter
from . import attendance
from . import penalties
from .script_overview import overview as script_overview, recent_progress
from . import member_bulk
from . import admin_notifications, question_reports
from . import passwords, views, otp, accounts, file_library, download_library, panel_preview, personnel, profiles, profile_requests, equipment
router = DefaultRouter()
router.register("admin/automation-rules", views.AutomationRuleViewSet, basename="admin-automation-rules")
router.register("admin/video-assignments", views.VideoAssignmentViewSet, basename="admin-video-assignments")
router.register("admin/courses", views.AdminCourseViewSet, basename="admin-courses")
router.register("admin/lessons-manage", views.AdminLessonViewSet, basename="admin-lessons-manage")
router.register("admin/library-videos", views.AdminLibraryVideoViewSet, basename="admin-library-videos")
from .registration_date_edit import registration_date
from .script_ranking import ranking_member_attempts, script_ranking
from .script_restart import script_restart
from .script_visibility import settings as script_visibility_settings
from .script_progress import member_progress, script_progress
from .member_script_settings import member_settings
from . import training_time

urlpatterns = [
 path("admin/personnel/payroll/<int:user_id>/fines/manage/",fine_management.manage),
 path("admin/personnel/payroll/<int:user_id>/payment/",payroll_payments.payment),
 path("admin/personnel/payroll/<int:user_id>/payment/receipts/",payroll_payments.receipts),
 path("admin/personnel/payroll/<int:user_id>/payment/<str:document>/",payroll_payments.document),
 path("admin/personnel/payroll/<int:user_id>/months/",payroll.months),
 path("admin/personnel/payroll/settings/",payroll_settings.settings_view),
 path("admin/personnel/payroll/",payroll.payroll),
 path("admin/personnel/payroll/<int:user_id>/",payroll.payroll),
 path("admin/scripts/<uuid:script_id>/members/<int:user_id>/settings/", member_settings),
 path("admin/iranhls/connection/", iranhls.connection),
 path("admin/iranhls/browse/", iranhls.browse),
 path("admin/iranhls/import/", iranhls.import_video),
 path("admin/users/<int:pk>/learning-paths/<uuid:assignment_id>/time/", training_time.profile_time_report),
 path("scripts/<uuid:assignment_id>/activity-report/", training_time.own_time_report),
 path("scripts/monitoring/", training_time.monitoring_summary),
 path("scripts/<uuid:assignment_id>/time/", training_time.pulse),
 path("admin/scripts/<uuid:script_id>/progress/<uuid:assignment_id>/time/", training_time.time_report),
 path("admin/scripts/<uuid:script_id>/visibility/", script_visibility_settings),
 path("admin/scripts/<uuid:script_id>/progress/", script_progress),
 path("admin/scripts/<uuid:script_id>/progress/<uuid:assignment_id>/", member_progress),
 path("admin/scripts/<uuid:script_id>/restart/", script_restart),
 path("admin/scripts/<uuid:script_id>/ranking/members/<int:user_id>/", ranking_member_attempts),
 path("admin/scripts/<uuid:script_id>/ranking/", script_ranking),
 path("admin/attendance/leave/suspensions/", suspensions),
 path("admin/attendance/holidays/", holidays),
 path("admin/attendance/leave/rules/", leave_rules.management),
 path("admin/attendance/leave/settings/", leave_access.settings),
 path("admin/attendance/leave/people/", leave_access.people),
 path("leave/requests/", leave_requests.employee_requests),
 path("admin/attendance/leave/record/", admin_absence_leave.record_leave),
 path("admin/attendance/leave/", leave_requests.management),
 path("admin/attendance/overview/resolve/", absence_resolution.resolve),
 path("admin/attendance/overview/review/", attendance_overview.review),
 path("admin/attendance/overview/", attendance_overview.overview),
 path("admin/attendance/roster/", attendance_roster.roster),
 path("admin/attendance/mappings/", attendance_report.mappings),
 path("admin/attendance/recovery/", attendance_recovery.recovery),
 path("admin/attendance/", attendance_report.report),
 path("admin/attendance/people/<int:user_id>/settings/", attendance_report.personal_settings),
 path("admin/attendance/date-hours/", attendance_schedule.settings),
 path("admin/attendance/policy/", attendance_report.policy_settings),
 path("admin/attendance/policy/exemptions/", attendance_report.penalty_exemptions),
 path("integrations/attendance/", attendance.intake),
 path("admin/users/<int:pk>/registration-date/", registration_date),
 path("admin/personnel/penalty-tags/",penalties.tags),
 path("admin/personnel/member-bulk/preview/",member_bulk.preview),
 path("admin/personnel/member-bulk/commit/",member_bulk.commit),
 path("admin/notifications/",admin_notifications.inbox),
 path("admin/notifications/question-reports/<uuid:pk>/review/",question_reports.review),
 path("quiz-attempts/<uuid:attempt_id>/question-reports/",question_reports.submit),
 path("admin/notifications/leaves/<uuid:pk>/review/",admin_notifications.review_leave),
 path("profile/change-requests/",profile_requests.own_requests),
 path("profile/change-requests/<uuid:pk>/cancel/",profile_requests.cancel_request),
 path("profile/change-requests/<uuid:pk>/document/",profile_requests.own_document),
 path("admin/profile-change-requests/",profile_requests.admin_requests),
 path("admin/profile-change-requests/<uuid:pk>/review/",profile_requests.review_request),
 path("admin/profile-change-requests/<uuid:pk>/document/",profile_requests.admin_document),
 path("profile/",profiles.own_profile),
 path("profile/identity-document/",profiles.own_document),
 path("profile/phone/request/",profiles.phone_request),
 path("profile/phone/verify/",profiles.phone_verify),
 path("admin/users/<int:pk>/personal-profile/",profiles.admin_profile),
 path("admin/users/<int:pk>/personal-profile/identity-document/",profiles.admin_document),
 path("admin/personnel/capabilities/",personnel.capabilities),
 path("admin/personnel/inventory/",equipment.inventory),
 path("admin/personnel/inventory/people/",equipment.people),
 path("admin/personnel/inventory/recipients/",equipment.recipients),
 path("admin/personnel/inventory/recipients/<int:user_id>/",equipment.recipients),
 path("admin/personnel/inventory/<uuid:item_id>/history/",equipment.history_event),
 path("admin/personnel/inventory/<uuid:item_id>/history/<uuid:event_id>/",equipment.history_event),
 path("admin/personnel/inventory/<uuid:item_id>/assignments/",equipment.assignment_history),
 path("admin/personnel/inventory/<uuid:item_id>/assignments/<uuid:assignment_id>/",equipment.assignment_history),
 path("admin/personnel/inventory/<uuid:item_id>/assignments/<uuid:assignment_id>/documents/",equipment.upload_document),
 path("admin/personnel/inventory/import/",equipment.import_items),
 path("admin/personnel/inventory/evidence/<uuid:document_id>/",equipment.document_content,{'ledger':True}),
 path("admin/personnel/inventory/documents/<uuid:document_id>/",equipment.document_content),
 path("admin/personnel/inventory/<uuid:item_id>/",equipment.item_detail),
 path("admin/personnel/inventory/<uuid:item_id>/assign/",equipment.assign),
 path("admin/personnel/inventory/<uuid:item_id>/documents/",equipment.upload_document),
 path("admin/personnel/teams/",personnel.teams),
 path("admin/personnel/teams/<int:team_id>/",personnel.team_detail),
 path("admin/personnel/teams/<int:team_id>/members/",personnel.team_members),
 path("admin/personnel/users/<int:pk>/team/",personnel.membership),
 path("admin/personnel/users/<int:pk>/records/",personnel.records),
 path("admin/personnel/users/<int:pk>/equipment/",personnel.equipment_handover),
 path("admin/personnel/users/<int:pk>/access/",personnel.admin_access),
 path("admin/personnel/records/<uuid:record_id>/",personnel.record_detail),
 path("admin/personnel/records/<uuid:record_id>/transfer/",personnel.transfer),
 path("admin/personnel/records/<uuid:record_id>/attachments/",personnel.attachments),
 path("admin/personnel/attachments/<uuid:attachment_id>/",personnel.attachment_content),
 path("admin/personnel/reports/",personnel.report),
 path("admin/personnel/broadcasts/",personnel.broadcasts),
 path("integrations/sales/",personnel.sales_import),
 path("admin/users/<int:pk>/staff-panel/",panel_preview.staff_panel),
 path("admin/users/<int:pk>/staff-panel/messages/<uuid:message_id>/audio/",panel_preview.message_audio),
 path("admin/download-library/",download_library.browse),
 path("admin/download-library/import/",download_library.import_file),
 path("admin/download-library/preview/",download_library.preview),
 path("admin/files/",file_library.library),
 path("admin/files/<uuid:file_id>/",file_library.delete_file),
 path("admin/files/<uuid:file_id>/content/",file_library.content),
 path("auth/password/recovery/request/", passwords.request_recovery),
 path("auth/password/recovery/verify/", passwords.verify_recovery),
 path("auth/password/recovery/reset/", passwords.reset_password),
 path("profile/password/", passwords.own_password),
 path("auth/otp/request/", otp.request_otp), path("auth/otp/verify/", otp.verify_otp),
 path("auth/csrf/", views.csrf_cookie), path("auth/login/", views.login_view), path("auth/me/", views.me), path("auth/logout/", views.logout_view),
 path("courses/", views.CourseList.as_view()), path("courses/<uuid:id>/", views.CourseDetail.as_view()),
 path("courses/<uuid:course_id>/progress/", views.course_progress),
 path("student/summary/", views.student_summary),
 path("watch/start/", views.watch_start), path("watch/heartbeat/", views.watch_heartbeat),
 path("watch/stream/<uuid:session_id>/", views.watch_stream),
 path("watch/event/", views.watch_event), path("watch/progress/", views.watch_progress), path("watch/history/", views.watch_history),
 path("admin/dashboard/", views.admin_dashboard),
 path("admin/dashboard/details/", views.admin_dashboard_details),
 path("admin/dashboard/teams/", views.admin_dashboard_team_members),
 path("admin/users/", views.AdminUserList.as_view()),
 path("admin/users/summary/", accounts.account_summary),
 path("admin/users/<int:pk>/profile/", accounts.account_profile),
 path("admin/users/<int:pk>/learning-paths/<uuid:assignment_id>/", accounts.account_learning_path),
 path("admin/users/<int:pk>/activity/", accounts.account_activity),
 path("admin/users/<int:pk>/", views.AdminUserDetail.as_view()),
 path("admin/users/<int:pk>/reset-password/", views.admin_reset_password),
 path("admin/videos/", views.AdminVideoList.as_view()),
 path("admin/lessons/", views.AdminLessonList.as_view()),
 path("admin/direct-messages/", views.AdminDirectMessageList.as_view()),
 path("admin/enrollments/", views.EnrollmentAdminList.as_view()),
 path("admin/enrollments/<uuid:pk>/", views.EnrollmentAdminDetail.as_view()),
 path("admin/watch-sessions/", views.AdminWatchSessionList.as_view()),
 path("admin/watch-sessions/<uuid:pk>/", views.AdminWatchSessionDetail.as_view()),
 path("admin/audit-logs/", views.AdminAuditLogList.as_view()),
 path("admin/audit-logs.csv", views.admin_audit_report),
 path("admin/script-recipients/", views.admin_script_recipients),
 path("admin/scripts/overview/progress/",recent_progress),
 path("admin/scripts/overview/", script_overview),
 path("admin/scripts/performance/", views.admin_script_performance),
 path("admin/scripts/", views.admin_scripts),
 path("admin/scripts/<uuid:script_id>/", views.admin_script_detail),
 path("admin/scripts/<uuid:script_id>/resources/", views.admin_script_resource_create),
 path("admin/script-resources/<uuid:resource_id>/", views.admin_script_resource_detail),
 path("admin/scripts/<uuid:script_id>/clone/", views.admin_script_clone),
 path("admin/scripts/<uuid:script_id>/reorder/", views.admin_script_reorder),
 path("admin/scripts/<uuid:script_id>/assign/", views.admin_script_assign),
 path("admin/scripts/<uuid:script_id>/teams/", views.admin_script_teams),
 path("admin/script-assignments/<uuid:assignment_id>/activity/", views.admin_script_activity_log),
 path("admin/script-assignments/<uuid:assignment_id>/test-reviews/<uuid:resource_id>/exempt/", views.admin_exempt_test_review),
 path("admin/script-performance/", views.admin_script_performance),
 path("scripts/", views.staff_scripts),
 path("scripts/<uuid:assignment_id>/acknowledge/",views.acknowledge_script),
 path("scripts/resources/<uuid:resource_id>/file/", views.staff_script_file),
 path("scripts/<uuid:assignment_id>/resources/<uuid:resource_id>/activity/", views.staff_script_activity),
 path("admin/reports/enrollments.csv", views.admin_enrollment_report),
 path("notifications/", views.NotificationList.as_view()),
 path("notifications/<uuid:notification_id>/read/", views.notification_read),
 path("messages/", views.DirectMessageList.as_view()),
 path("messages/<uuid:message_id>/read/", views.direct_message_read),
 path("messages/<uuid:message_id>/audio/", views.direct_message_audio),
]
urlpatterns += [path('admin/files/<uuid:file_id>/duration/', file_library.duration_metadata)]
urlpatterns += router.urls

urlpatterns += [path('admin/library-folders/',file_library.folders),path('admin/files/<uuid:file_id>/folder/',file_library.move_file)]

from . import lesson_images
urlpatterns += [path('admin/lesson-images/',lesson_images.upload),path('lesson-images/<uuid:pk>/',lesson_images.content)]

from . import stage_archives
urlpatterns += [path('admin/stage-archives/',stage_archives.library),path('admin/script-resources/<uuid:resource_id>/archive/',stage_archives.archive)]

from . import telegram_steps
urlpatterns += [path('profile/telegram/',telegram_steps.account_link),path('admin/telegram/configuration/',telegram_steps.configuration),path('telegram/webhook/', telegram_steps.webhook), path('scripts/<uuid:assignment_id>/resources/<uuid:resource_id>/telegram/', telegram_steps.verification)]
