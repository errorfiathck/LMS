from pathlib import Path

from django.conf import settings
from django.contrib import admin
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.urls import include, path
from django.views.static import serve
from django.views.generic import RedirectView
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from learning.views import health

FRONTEND_DIST = Path(settings.BASE_DIR) / "frontend" / "dist"


def home(request):
    """Serve the built UI in development; describe the backend in production."""
    if settings.DEBUG:
        index_file = FRONTEND_DIST / "index.html"
        if index_file.is_file():
            return FileResponse(index_file.open("rb"), content_type="text/html; charset=utf-8")
        return HttpResponse(
            """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
            <title>Hamrah setup</title><body style="font:16px system-ui;max-width:42rem;margin:12vh auto;padding:0 1.5rem;color:#26334a">
            <h1>Frontend build required</h1><p>The Django server is running, but the React production build is missing.</p>
            <p>From the project directory run <code>cd frontend &amp;&amp; npm ci &amp;&amp; npm run build</code>, then reload this page.</p>
            <p><a href="/api/docs/">Open API documentation</a></p></body></html>""",
            status=503,
            content_type="text/html; charset=utf-8",
        )
    return JsonResponse({
        "service": "Hamrah Learning Monitoring Platform",
        "frontend": "The production frontend is served by the Nginx gateway.",
        "api_docs": request.build_absolute_uri("/api/docs/"),
        "health": request.build_absolute_uri("/api/health/"),
    })


def frontend_asset(request, path):
    if not settings.DEBUG:
        raise Http404
    return serve(request, path, document_root=str(FRONTEND_DIST / "assets"))


def frontend_font(request, path):
    if not settings.DEBUG:
        raise Http404
    return serve(request, path, document_root=str(FRONTEND_DIST / "fonts"))


def frontend_favicon(request):
    if not settings.DEBUG:
        raise Http404
    return serve(request, "favicon.svg", document_root=str(FRONTEND_DIST))


def frontend_quiz_template(request):
    if not settings.DEBUG:
        raise Http404
    return serve(request, "quiz-template.json", document_root=str(FRONTEND_DIST))


urlpatterns = [path("", home, name="home"), path("quiz-template.json", frontend_quiz_template, name="frontend-quiz-template"), path("favicon.svg", frontend_favicon, name="frontend-favicon"), path("assets/<path:path>", frontend_asset, name="frontend-asset"), path("fonts/<path:path>", frontend_font, name="frontend-font"), path("django-admin/login/", RedirectView.as_view(url="/", permanent=False)), path("django-admin/", admin.site.urls), path("api/health/", health), path("api/schema/", SpectacularAPIView.as_view(), name="schema"), path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema")), path("api/", include("learning.urls"))]
