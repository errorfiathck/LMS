import os
import json
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.getenv("DJANGO_DEBUG", "1") == "1"
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "unsafe-development-key-change-me")
if not DEBUG and (not os.getenv("DJANGO_SECRET_KEY") or SECRET_KEY == "unsafe-development-key-change-me"):
    raise ImproperlyConfigured("Set a unique DJANGO_SECRET_KEY when DJANGO_DEBUG=0.")
ALLOWED_HOSTS = os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
CSRF_TRUSTED_ORIGINS = [origin for origin in os.getenv("CSRF_TRUSTED_ORIGINS", "").split(",") if origin]
INSTALLED_APPS = ["django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles", "rest_framework", "django_filters", "drf_spectacular", "learning"]
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware", "config.middleware.SQLiteBusyMiddleware", "django.contrib.sessions.middleware.SessionMiddleware", "django.middleware.common.CommonMiddleware", "django.middleware.csrf.CsrfViewMiddleware", "django.contrib.auth.middleware.AuthenticationMiddleware", "learning.access.AdminScopeMiddleware", "django.contrib.messages.middleware.MessageMiddleware", "django.middleware.clickjacking.XFrameOptionsMiddleware"]
ROOT_URLCONF = "config.urls"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [], "APP_DIRS": True, "OPTIONS": {"context_processors": ["django.template.context_processors.request", "django.contrib.auth.context_processors.auth", "django.contrib.messages.context_processors.messages"]}}]
WSGI_APPLICATION = "config.wsgi.application"
DATABASE_URL = os.getenv("DATABASE_URL", "")
if DATABASE_URL.startswith("postgresql://"):
    from urllib.parse import urlparse
    db = urlparse(DATABASE_URL)
    DATABASES = {"default": {"ENGINE": "django.db.backends.postgresql", "NAME": db.path[1:], "USER": db.username, "PASSWORD": db.password, "HOST": db.hostname, "PORT": db.port or 5432, "CONN_MAX_AGE": 60}}
else:
    # Allow local development reads/writes to wait out transient locks (for example,
    # another process inspecting the SQLite file) instead of failing after SQLite's
    # very short default timeout.
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3",
        "OPTIONS": {"timeout": 30, "transaction_mode": "IMMEDIATE",
            "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA busy_timeout=30000"}}}
AUTH_PASSWORD_VALIDATORS = [{"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"}, {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}}, {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"}]
LANGUAGE_CODE = "fa"
TIME_ZONE = "Asia/Tehran"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
VIDEO_ROOT = Path(os.getenv("VIDEO_ROOT", BASE_DIR / "private-videos"))
LMS_ACCEL_MEDIA = os.getenv('LMS_ACCEL_MEDIA', '0') == '1'
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
REST_FRAMEWORK = {"DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"], "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"], "DEFAULT_FILTER_BACKENDS": ["django_filters.rest_framework.DjangoFilterBackend", "rest_framework.filters.SearchFilter", "rest_framework.filters.OrderingFilter"], "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema", "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.UserRateThrottle"], "DEFAULT_THROTTLE_RATES": {"user": "120/minute", "anon": "10/minute", "watch": "12/minute"}}
SPECTACULAR_SETTINGS = {"TITLE": "سامانه پایش یادگیری", "VERSION": "1.0.0", "ENUM_NAME_OVERRIDES": {"VideoStatus": "learning.models.Video.Status", "WatchSessionStatus": "learning.models.WatchSession.Status"}}
WATCH_HEARTBEAT_SECONDS = max(5, min(30, int(os.getenv("WATCH_HEARTBEAT_SECONDS", "10"))))
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
if not DEBUG:
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

# SMS is the default now that the provider is configured. Test bypass requires an explicit override.
OTP_MODE = os.getenv("OTP_MODE", "sms")
OTP_SMS_SENDER = os.getenv("OTP_SMS_SENDER", "learning.ippanel.send_otp")
OTP_TTL_SECONDS = 180
OTP_RESEND_SECONDS = 60
OTP_MAX_ATTEMPTS = 5
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"].update({"otp_request":"10/minute", "otp_verify":"30/minute"})

# Provider credentials are loaded only by the server-side SMS adapter.
PISHGAM_SMS_API_KEY = os.getenv("PISHGAM_SMS_API_KEY", "")
PISHGAM_SMS_API_KEY_FILE = os.getenv("PISHGAM_SMS_API_KEY_FILE", str(BASE_DIR / ".secrets" / "pishgam_sms_api_key"))
IPPANEL_TIMEOUT_SECONDS = 10
_ippanel_config_path = Path(os.getenv('IPPANEL_CONFIG_FILE', str(BASE_DIR / '.secrets' / 'ippanel.json')))
try:
    _ippanel_config = json.loads(_ippanel_config_path.read_text(encoding='utf-8')) if _ippanel_config_path.exists() else {}
    if not isinstance(_ippanel_config, dict): raise ValueError()
except (OSError, ValueError, UnicodeError):
    raise ImproperlyConfigured('Invalid IPPanel server configuration file.') from None
IPPANEL_SENDER = os.getenv('IPPANEL_SENDER', _ippanel_config.get('sender', ''))
IPPANEL_OTP_PATTERN = os.getenv('IPPANEL_OTP_PATTERN', _ippanel_config.get('pattern', ''))
IPPANEL_OTP_VARIABLE = os.getenv('IPPANEL_OTP_VARIABLE', _ippanel_config.get('variable', 'code'))

# Public directory index of the download host; HTTPS validation remains mandatory.
DOWNLOAD_SERVER_URL = os.getenv('DOWNLOAD_SERVER_URL', 'https://dl.mrmahmoodi.com/')
# Optional private JSON inventory endpoint on the same HTTPS host.
DOWNLOAD_SERVER_INDEX_URL = os.getenv('DOWNLOAD_SERVER_INDEX_URL', '')
DOWNLOAD_SERVER_INDEX_TOKEN = os.getenv('DOWNLOAD_SERVER_INDEX_TOKEN', '')

# Optional broadcast sender callable. Empty keeps messages pending until configured.
PERSONNEL_SMS_SENDER = os.getenv("PERSONNEL_SMS_SENDER", "learning.ippanel.send_personnel_message")
SALES_IMPORT_TOKEN = os.getenv("SALES_IMPORT_TOKEN", "")

ATTENDANCE_IMPORT_TOKEN = os.getenv("ATTENDANCE_IMPORT_TOKEN", "")
# Installed native clock sends UTC wall time without an offset. Keep its verified
# interpretation as the default even when runtime configuration is regenerated.
ATTENDANCE_NATIVE_UTC_SERIALS = frozenset(serial.strip() for serial in os.getenv('ATTENDANCE_NATIVE_UTC_SERIALS', 'ZPET08119937').split(',') if serial.strip())

# Server-side vendor endpoint; never supplied by a browser request.
ATTENDANCE_RECOVERY_URL = os.getenv('ATTENDANCE_RECOVERY_URL', '')
ATTENDANCE_RECOVERY_BACKUP_DIR = os.getenv('ATTENDANCE_RECOVERY_BACKUP_DIR', str(BASE_DIR / 'backups'))

ATTENDANCE_RECOVERY_EARLIEST_DAY = os.getenv('ATTENDANCE_RECOVERY_EARLIEST_DAY', '2026-11-16')

# Telegram secrets remain server-only and must never enter frontend bundles.
TELEGRAM_BOT_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN', '')
TELEGRAM_BOT_USERNAME = os.getenv('TELEGRAM_BOT_USERNAME', '')
TELEGRAM_WEBHOOK_SECRET = os.getenv('TELEGRAM_WEBHOOK_SECRET', '')
TELEGRAM_PROXY_URL = os.getenv('TELEGRAM_PROXY_URL', '')
TELEGRAM_VERIFICATION_READY = os.getenv('TELEGRAM_VERIFICATION_READY', '0') == '1'
