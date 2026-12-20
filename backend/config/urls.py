"""Корневые маршруты.

Методы API живут под `/api/v1/`, документация — без версии, чтобы её адрес
не менялся при выходе следующей версии API.
"""

from django.contrib import admin
from django.urls import URLPattern, URLResolver, include, path
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)

api_v1_urlpatterns: list[URLPattern | URLResolver] = [
    path("", include("apps.users.urls")),
    path("", include("apps.audit.urls")),
    path("", include("apps.core.urls")),
    path("", include("apps.intake.urls")),
    path("", include("apps.catalog.urls")),
    path("", include("apps.reports.urls")),
]

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include(api_v1_urlpatterns)),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
]
