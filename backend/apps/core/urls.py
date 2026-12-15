from django.urls import path

from apps.core.views import ServiceSettingsView

urlpatterns = [
    path("settings/", ServiceSettingsView.as_view(), name="settings"),
]
