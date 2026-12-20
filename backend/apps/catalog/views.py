from pathlib import Path
from typing import Any, cast, override

from django.db import transaction
from django.db.models import Count, QuerySet, Value
from django.db.models.functions import Coalesce, Lower, NullIf
from django.http import FileResponse, Http404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
    inline_serializer,
)
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.journal import record
from apps.audit.models import JournalAction
from apps.catalog.filters import AlbumFilter, TrackFilter
from apps.catalog.genres import known_genres
from apps.catalog.models import Album, Artist, Track
from apps.catalog.serializers import (
    AlbumDetailSerializer,
    AlbumSerializer,
    AlbumUpdateSerializer,
    TrackSerializer,
    TrackUpdateSerializer,
    changed_fields,
)
from apps.catalog.tasks import sync_album_files
from apps.core.models import ServiceSettings
from apps.core.permissions import HasPermissions, ModelPermissions
from apps.intake.covers import COVER_FILE

TAG = "Медиатека"
NO_TOKEN = OpenApiResponse(description="Нет access-токена или он просрочен.")
NO_VIEW_RIGHT = OpenApiResponse(description="Нет права просматривать медиатеку.")
NO_EDIT_RIGHT = OpenApiResponse(description="Нет права изменять альбомы и треки.")
EDIT_ERRORS = inline_serializer(
    "EditErrors",
    {"non_field_errors": serializers.ListField(child=serializers.CharField(), required=False)},
)
# Для описаний обеих правок: что происходит с файлами.
FILES_FOLLOW = (
    "База меняется сразу, и в ответе уже новые значения. Папка и файлы переименуются "
    "по шаблону из настроек, а теги перепишутся позже, в фоне: пока это не случилось, "
    "`path` альбома прежний. Смена шаблона в настройках лежащие альбомы не переименовывает — "
    "альбом переедет, когда его или его трек изменят. В журнал идёт запись с прежними и "
    "новыми значениями; если ничего не изменилось, не происходит ничего. "
    "Нужна роль «Редактирование»."
)


def _save_edit(
    request: Request,
    serializer: serializers.BaseSerializer[Any],
    instance: Album | Track,
    album_id: int,
    message: str,
) -> None:
    """Сохраняет правку альбома или трека, пишет её в журнал и ставит в очередь файлы.

    Если ничего не изменилось, не делает ничего: ни записи в журнале, ни задачи.

    Args:
        request: Запрос: от него берётся пользователь для журнала.
        serializer: Сериализатор правки с проверенными данными.
        instance: Что правится.
        album_id: Альбом, чьи папка и файлы должны подтянуться за правкой.
        message: Описание для журнала.
    """
    changes = changed_fields(instance, serializer.validated_data)
    if not changes:
        return
    before = {name: _plain(getattr(instance, name)) for name in changes}
    with transaction.atomic():
        serializer.save()
        record(
            JournalAction.UPDATE,
            user=request.user,
            target=instance,
            message=message,
            details={
                "before": before,
                "after": {name: _plain(value) for name, value in changes.items()},
            },
        )
        # Задача стартует, только когда правка уже в базе: иначе она увидит старые значения.
        transaction.on_commit(lambda: sync_album_files.delay(album_id))


def _plain(value: Any) -> Any:
    """Значение для журнала: исполнитель — своим именем."""
    return value.name if isinstance(value, Artist) else value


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
    partial_update=extend_schema(
        summary="Изменить альбом",
        description=(
            "Название, год, жанр, издание, данные издания (год, страна, лейбл, каталожный "
            "номер) и исполнитель — ID из словаря, удалённого исполнителя выбрать нельзя. "
            "Присылать нужно только изменившиеся поля. Страна — две латинские буквы в любом "
            "регистре, хранится в верхнем; пустая строка убирает страну.\n\n"
            "Нельзя сделать альбом таким же, как другой в коллекции: исполнитель, название "
            "без учёта регистра, издание и качество не должны совпасть. Нельзя и занять папку, "
            "которая уже есть на диске или у другого альбома. Ошибки всего альбома приходят "
            "в `non_field_errors`.\n\n" + FILES_FOLLOW
        ),
        request=AlbumUpdateSerializer,
        responses={
            200: AlbumDetailSerializer,
            400: OpenApiResponse(
                EDIT_ERRORS,
                description=(
                    "Неверное значение поля — ошибка под его именем; альбом повторяет другой "
                    "или папка занята — в `non_field_errors`."
                ),
                examples=[
                    OpenApiExample(
                        "Папка занята",
                        value={
                            "non_field_errors": ["Папка «The Beatles/1965 - Help!» уже занята."]
                        },
                    ),
                    OpenApiExample(
                        "Такой альбом есть",
                        value={
                            "non_field_errors": [
                                "В коллекции уже есть этот альбом с тем же изданием и качеством."
                            ]
                        },
                    ),
                    OpenApiExample(
                        "Неверная страна",
                        value={"country": ["Страна — две латинские буквы, например JP или US."]},
                    ),
                ],
            ),
            401: NO_TOKEN,
            403: NO_EDIT_RIGHT,
            404: OpenApiResponse(description="Альбома нет или он в корзине."),
        },
    ),
)
@extend_schema(tags=[TAG])
class AlbumViewSet(mixins.UpdateModelMixin, viewsets.ReadOnlyModelViewSet[Album]):
    permission_classes = (ModelPermissions,)
    http_method_names = ("get", "patch", "options", "head")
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
        # Правка отвечает карточкой альбома, ей нужно то же, что и просмотру.
        if self.action in ("retrieve", "partial_update"):
            queryset = queryset.select_related("added_by").prefetch_related("tracks")
        return queryset

    @override
    def get_serializer_class(self) -> type[serializers.BaseSerializer[Album]]:
        if self.action == "retrieve":
            return AlbumDetailSerializer
        if self.action == "partial_update":
            return AlbumUpdateSerializer
        return AlbumSerializer

    @override
    def perform_update(self, serializer: serializers.BaseSerializer[Album]) -> None:
        album = cast(Album, serializer.instance)
        _save_edit(self.request, serializer, album, album.pk, "Изменён альбом")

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
    partial_update=extend_schema(
        summary="Изменить трек",
        description=(
            "Название, исполнитель строкой (как он пишется в тег), жанр, диск и номер. "
            "Присылать нужно только изменившиеся поля. Позиция — диск и номер — не должна "
            "быть занята другим треком альбома: чтобы поменять два трека местами, один "
            "нужно сначала перенести на свободный номер. Ошибки трека целиком приходят "
            "в `non_field_errors`.\n\n" + FILES_FOLLOW
        ),
        request=TrackUpdateSerializer,
        responses={
            200: TrackSerializer,
            400: OpenApiResponse(
                EDIT_ERRORS,
                description=(
                    "Неверное значение поля — ошибка под его именем; позиция занята или папка "
                    "альбома по шаблону не строится — в `non_field_errors`."
                ),
                examples=[
                    OpenApiExample(
                        "Позиция занята",
                        value={"non_field_errors": ["На диске 1 уже есть трек с номером 3."]},
                    ),
                ],
            ),
            401: NO_TOKEN,
            403: NO_EDIT_RIGHT,
            404: OpenApiResponse(description="Трека нет или его альбом в корзине."),
        },
    ),
)
@extend_schema(tags=[TAG])
class TrackViewSet(mixins.UpdateModelMixin, viewsets.ReadOnlyModelViewSet[Track]):
    queryset = Track.objects.filter(album__deleted_at__isnull=True).select_related(
        "album", "album__artist"
    )
    permission_classes = (ModelPermissions,)
    http_method_names = ("get", "patch", "options", "head")
    filterset_class = TrackFilter
    search_fields = ("title", "artist_display", "album__artist__name")
    ordering_fields = ("title", "created_at")

    @override
    def get_serializer_class(self) -> type[serializers.BaseSerializer[Track]]:
        if self.action == "partial_update":
            return TrackUpdateSerializer
        return TrackSerializer

    @override
    def perform_update(self, serializer: serializers.BaseSerializer[Track]) -> None:
        track = cast(Track, serializer.instance)
        _save_edit(self.request, serializer, track, track.album_id, "Изменён трек")
