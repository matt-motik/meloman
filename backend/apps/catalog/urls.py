from django.urls import path

from apps.catalog.views import GenreListView

urlpatterns = [
    path("genres/", GenreListView.as_view(), name="genres"),
]
