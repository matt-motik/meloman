from django.urls import path
from rest_framework.routers import SimpleRouter

from apps.catalog.views import AlbumViewSet, GenreListView, TrackViewSet

router = SimpleRouter()
router.register("albums", AlbumViewSet, basename="album")
router.register("tracks", TrackViewSet, basename="track")

urlpatterns = [
    path("genres/", GenreListView.as_view(), name="genres"),
    *router.urls,
]
