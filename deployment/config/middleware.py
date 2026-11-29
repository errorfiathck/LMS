from django.db.utils import OperationalError
from django.http import JsonResponse


class SQLiteBusyMiddleware:
    """Return a safe, retryable response when a local SQLite file is locked."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if isinstance(exception, OperationalError) and any(
            marker in str(exception).lower() for marker in ("database is locked", "database is busy")
        ):
            response = JsonResponse(
                {"detail": "پایگاه‌داده در حال استفاده است. چند لحظه صبر کنید و دوباره تلاش کنید."},
                status=503,
            )
            response["Retry-After"] = "2"
            return response
        return None
