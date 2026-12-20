from pathlib import Path
from typing import override

from django.db.models import Count, QuerySet, Value
from django.db.models.functions import Coalesce, Lower, NullIf
from django.http import FileResponse, Http404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
)
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.catalog.filters import AlbumFilter, TrackFilter
from apps.catalog.genres import known_genres
from apps.catalog.models import Album, Track
from apps.catalog.serializers import AlbumDetailSerializer, AlbumSerializer, TrackSerializer
from apps.core.models import ServiceSettings
from apps.core.permissions import HasPermissions, ModelPermissions
from apps.intake.covers import COVER_FILE

TAG = "Медиатека"
NO_TOKEN = OpenApiResponse(description="Нет access-токена или он просрочен.")
NO_VIEW_RIGHT = OpenApiResponse(description="Нет права просматривать медиатеку.")


@extend_schema(tags=[TAG])
class GenreListView(APIView):
    permission_classes = (HasPermissions,)
    required_permissions = ("catalog.view_album",)

    @extend_schema(
        summary="Жанры коллекции",
        description=(
            "Жанры, которые уже есть у альбомов и треков коллекции, по алфавиту — для выбора "
            "жанра при приёмке и в фильтрах. Отдельного справочника нет: одно написание "
            "на жанр, без учёта регистра. Доступно всем ролям."
        ),
        responses={
            200: OpenApiResponse(
                {"type": "array", "items": {"type": "string"}},
                description="Жанры по алфавиту.",
                examples=[OpenApiExample("Жанры", value=["Blues", "Folk-Rock", "Heavy Metal"])],
            ),
            401: OpenApiResponse(description="Нет access-токена или он просрочен."),
            403: OpenApiResponse(description="Нет права просматривать медиатеку."),
        },
    )
    def get(self, request: Request) -> Response:
        """Отдаёт жанры коллекции."""
        return Response(sorted(known_genres().values(), key=str.casefold))


@extend_schema_view(
    list=extend_schema(
        summary="Альбомы медиатеки",
        description=(
            "Альбомы коллекции без тех, что в корзине. Поиск (`search`) — по названию "
            "альбома, имени исполнителя и названию трека; несколько слов должны найтись "
            "все, каждое в любом из трёх. Фильтры: `artist` — исполнитель альбома, `genre` — "
            "жанр без учёта регистра, `year`, `audio_format` — альбомы, где есть хотя бы "
            "один трек в этом формате. Сортировка (`ordering`, минус перед именем — по "
            "убыванию): `artist_sort` — по имени исполнителя для сортировки, если оно "
            "задано («Beatles, The»), иначе по имени; `year`, `title`, `created_at`. "
            "По умолчанию — по `artist_sort`, году и названию. Доступно всем ролям."
        ),
        responses={200: AlbumSerializer(many=True), 401: NO_TOKEN, 403: NO_VIEW_RIGHT},
    ),
    retrieve=extend_schema(
        summary="Карточка альбома",
        description=(
            "Издание альбома, место в коллекции и треки по дискам. Альбом в корзине "
            "не отдаётся. Доступно всем ролям."
        ),
        responses={
            200: AlbumDetailSerializer,
            401: NO_TOKEN,
            403: NO_VIEW_RIGHT,
            404: OpenApiResponse(description="Альбома нет или он в корзине."),
        },
    ),
)
@extend_schema(tags=[TAG])
class AlbumViewSet(viewsets.ReadOnlyModelViewSet[Album]):
    permission_classes = (ModelPermissions,)
    action_permissions = {"cover": ("catalog.view_album",)}
    filterset_class = AlbumFilter
    # Поиск по трекам идёт подзапросом, поэтому альбом не двоится, а счётчик треков верный.
    search_fields = ("title", "artist__name", "tracks__title")
    ordering_fields = ("artist_sort", "year", "title", "created_at")
    ordering = ("artist_sort", "year", "title")

    @override
    def get_queryset(self) -> QuerySet[Album]:
        queryset = (
            Album.objects.active()
            .select_related("artist")
            .annotate(
                track_count=Count("tracks"),
                # Имя для сортировки («Beatles, The») или, если его нет, обычное имя.
                artist_sort=Lower(Coalesce(NullIf("artist__sort_name", Value("")), "artist__name")),
            )
        )
        if self.action == "retrieve":
            queryset = queryset.select_related("added_by").prefetch_related("tracks")
        return queryset

    @override
    def get_serializer_class(self) -> type[serializers.BaseSerializer[Album]]:
        if self.action == "retrieve":
            return AlbumDetailSerializer
        return AlbumSerializer

    @extend_schema(
        summary="Обложка альбома",
        description=(
            "Файл `cover.jpg` из папки альбома как есть, без уменьшения. Доступно всем ролям."
        ),
        responses={
            (200, "image/jpeg"): OpenApiResponse(
                OpenApiTypes.BINARY, description="Обложка альбома."
            ),
            401: NO_TOKEN,
            403: NO_VIEW_RIGHT,
            404: OpenApiResponse(
                description="Альбома нет или он в корзине, обложки нет или файл пропал с диска."
            ),
        },
    )
    @action(detail=True, methods=["get"])
    def cover(self, request: Request, pk: str) -> FileResponse:
        """Отдаёт обложку альбома из его папки."""
        album = self.get_object()
        if not album.has_cover:
            raise Http404
        file = Path(ServiceSettings.load().collection_path) / album.path / COVER_FILE
        if not file.is_file():
            raise Http404
        return FileResponse(file.open("rb"), content_type="image/jpeg")


@extend_schema_view(
    list=extend_schema(
        summary="Треки медиатеки",
        description=(
            "Треки альбомов коллекции, кроме альбомов из корзины. Поиск (`search`) — по "
            "названию трека, исполнителю трека (как он записан в теге) и исполнителю "
            "альбома. Фильтры: `album`, `artist` — исполнитель трека, `genre` — жанр без "
            "учёта регистра, `audio_format`. Сортировка (`ordering`): `title`, "
            "`created_at`. По умолчанию — по альбому, диску и номеру. Доступно всем ролям."
        ),
        responses={200: TrackSerializer(many=True), 401: NO_TOKEN, 403: NO_VIEW_RIGHT},
    ),
    retrieve=extend_schema(
        summary="Трек",
        description="Трек альбома, который не в корзине. Доступно всем ролям.",
        responses={
            200: TrackSerializer,
            401: NO_TOKEN,
            403: NO_VIEW_RIGHT,
            404: OpenApiResponse(description="Трека нет или его альбом в корзине."),
        },
    ),
)
@extend_schema(tags=[TAG])
class TrackViewSet(viewsets.ReadOnlyModelViewSet[Track]):
    queryset = Track.objects.filter(album__deleted_at__isnull=True).select_related(
        "album", "album__artist"
    )
    serializer_class = TrackSerializer
    permission_classes = (ModelPermissions,)
    filterset_class = TrackFilter
    search_fields = ("title", "artist_display", "album__artist__name")
    ordering_fields = ("title", "created_at")
