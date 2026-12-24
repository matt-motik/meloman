import logging
from functools import partial
from pathlib import Path
from typing import Any, cast, override

from django.db import transaction
from django.db.models import Count, Prefetch, Q, QuerySet, Value
from django.db.models.functions import Coalesce, Lower, NullIf
from django.http import FileResponse, Http404, HttpResponse, HttpResponseBase
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
    inline_serializer,
)
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audio.preview import audio_response, check_sign
from apps.audit.journal import record
from apps.audit.models import JournalAction
from apps.catalog.artists import artist_album_ids, merge_artists, rename_artist
from apps.catalog.covers import cover_file
from apps.catalog.filters import AlbumFilter, TrackFilter
from apps.catalog.genres import known_genres
from apps.catalog.models import Album, Artist, Track
from apps.catalog.serializers import (
    AlbumDetailSerializer,
    AlbumSerializer,
    AlbumUpdateSerializer,
    ArtistDetailSerializer,
    ArtistMergeSerializer,
    ArtistSerializer,
    ArtistWriteSerializer,
    TrackSerializer,
    TrackUpdateSerializer,
    TrashContentsSerializer,
    TrashPurgeResultSerializer,
    TrashPurgeSerializer,
    changed_fields,
)
from apps.catalog.tasks import request_lms_rescan, sync_album_files
from apps.catalog.trash import (
    TrashError,
    delete_artist,
    purge,
    reason,
    restore_album,
    trash_album,
    trash_contents,
)
from apps.core.models import ServiceSettings
from apps.core.openapi import (
    BAD_LINK,
    BAD_PICTURE_LINK,
    NOT_PLAYABLE,
    SIGN,
    audio_delivery,
    forbidden,
    picture_sign,
)
from apps.core.permissions import HasPermissions, ModelPermissions
from apps.core.pictures import cacheable, check_picture_sign
from apps.intake.covers import THUMB_SIDE, shrink_jpeg
from apps.users.models import User

logger = logging.getLogger(__name__)

TAG = "Медиатека"
ARTISTS_TAG = "Исполнители"
NO_TOKEN = OpenApiResponse(description="Нет access-токена или он просрочен.")
NO_VIEW_RIGHT = forbidden("Нет права просматривать медиатеку.")
NO_EDIT_RIGHT = forbidden("Нет права изменять альбомы и треки.")
NO_VIEW_ARTISTS = forbidden("Нет права просматривать словарь исполнителей.")
NO_ARTIST = OpenApiResponse(description="Исполнителя нет или он удалён.")
NO_DELETE_ARTIST_RIGHT = forbidden("Нет права удалять исполнителей.")
NO_TRASH_RIGHT = forbidden("Нет права переносить альбомы в корзину.")
NO_RESTORE_RIGHT = forbidden("Нет права восстанавливать альбомы из корзины.")
REFUSAL = inline_serializer("TrashRefusal", {"detail": serializers.CharField()})
PURGE_ERRORS = inline_serializer(
    "TrashPurgeErrors",
    {
        "albums": serializers.ListField(child=serializers.CharField(), required=False),
        "rejected": serializers.ListField(child=serializers.CharField(), required=False),
    },
)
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


def _request_rescan() -> None:
    """Просит LMS обновить библиотеку; сбой очереди не отменяет сделанное."""
    try:
        request_lms_rescan()
    except Exception:
        logger.exception("Не удалось поставить в очередь обновление LMS")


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
            403: NO_VIEW_RIGHT,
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
    http_method_names = ("get", "post", "patch", "options", "head")
    action_permissions = {
        "trash": ("catalog.trash_album",),
        "restore": ("catalog.restore_album",),
    }
    filterset_class = AlbumFilter
    # Поиск по трекам идёт подзапросом, поэтому альбом не двоится, а счётчик треков верный.
    search_fields = ("title", "artist__name", "tracks__title")
    ordering_fields = ("artist_sort", "year", "title", "created_at")
    ordering = ("artist_sort", "year", "title")

    @override
    def get_queryset(self) -> QuerySet[Album]:
        # В корзину уходит альбом из коллекции, а возвращается оттуда только лежащий в корзине.
        albums = Album.objects.trashed() if self.action == "restore" else Album.objects.active()
        queryset = albums.select_related("artist").annotate(
            track_count=Count("tracks"),
            # Имя для сортировки («Beatles, The») или, если его нет, обычное имя.
            artist_sort=Lower(Coalesce(NullIf("artist__sort_name", Value("")), "artist__name")),
        )
        # Правка и восстановление отвечают карточкой альбома, ей нужно то же, что и просмотру.
        if self.action in ("retrieve", "partial_update", "restore"):
            queryset = queryset.select_related("added_by").prefetch_related("tracks")
        return queryset

    @override
    def get_serializer_class(self) -> type[serializers.BaseSerializer[Album]]:
        if self.action == "retrieve":
            return AlbumDetailSerializer
        if self.action == "partial_update":
            return AlbumUpdateSerializer
        if self.action == "restore":
            return AlbumDetailSerializer
        return AlbumSerializer

    @override
    def perform_update(self, serializer: serializers.BaseSerializer[Album]) -> None:
        album = cast(Album, serializer.instance)
        _save_edit(self.request, serializer, album, album.pk, "Изменён альбом")

    @extend_schema(
        summary="Обложка альбома",
        description=(
            "Файл `cover.jpg` из папки альбома как есть, без уменьшения. Токен не нужен: "
            "ссылку берут из `cover_url` альбома. Подпись без срока и не привязана к "
            "пользователю. Пока обложка та же, ссылка не меняется, поэтому браузер хранит "
            "картинку у себя (`Cache-Control: private, max-age=31536000`); новая обложка — "
            "новая ссылка."
        ),
        parameters=[picture_sign("`cover_url` альбома")],
        responses={
            (200, "image/jpeg"): OpenApiResponse(
                OpenApiTypes.BINARY, description="Обложка альбома."
            ),
            403: BAD_PICTURE_LINK,
            404: OpenApiResponse(
                description="Альбома нет или он в корзине, обложки нет или файл пропал с диска."
            ),
        },
    )
    @action(
        detail=True,
        methods=["get"],
        authentication_classes=(),
        permission_classes=(AllowAny,),
    )
    def cover(self, request: Request, pk: str) -> FileResponse:
        """Отдаёт обложку альбома из его папки, если подпись в ссылке верна."""
        file = self._signed_cover(request)
        return cacheable(FileResponse(file.open("rb"), content_type="image/jpeg"))

    @extend_schema(
        summary="Миниатюра обложки альбома",
        description=(
            "Обложка альбома, уменьшенная до 300 px по длинной стороне, JPEG. Делается при "
            "каждом запросе, нигде не хранится. Токен не нужен: ссылку берут из `thumb_url` "
            "альбома. Кэш и подпись — как у обложки целиком."
        ),
        parameters=[picture_sign("`thumb_url` альбома")],
        responses={
            (200, "image/jpeg"): OpenApiResponse(
                OpenApiTypes.BINARY, description="Миниатюра обложки."
            ),
            403: BAD_PICTURE_LINK,
            404: OpenApiResponse(
                description=(
                    "Альбома нет или он в корзине, обложки нет, файл пропал с диска "
                    "или не читается как картинка."
                )
            ),
        },
    )
    @action(
        detail=True,
        methods=["get"],
        authentication_classes=(),
        permission_classes=(AllowAny,),
    )
    def thumb(self, request: Request, pk: str) -> HttpResponse:
        """Отдаёт миниатюру обложки альбома, если подпись в ссылке верна."""
        file = self._signed_cover(request)
        try:
            image = shrink_jpeg(file, THUMB_SIDE)
        except OSError:
            raise Http404 from None
        return cacheable(HttpResponse(image, content_type="image/jpeg"))

    def _signed_cover(self, request: Request) -> Path:
        """Файл обложки, если подпись верна и альбом в коллекции."""
        check_picture_sign(request)
        file = cover_file(self.get_object())
        if file is None:
            raise Http404
        return file

    @extend_schema(
        summary="Убрать альбом в корзину",
        description=(
            "Папка альбома переезжает в `Trash/collection/` под тем же путём, что был в "
            "коллекции, а из медиатеки альбом пропадает: его нет ни в списках, ни в карточке. "
            "Корзина ничего не удаляет — файлы и запись остаются, пока владелец не очистит "
            "корзину. Если папки на диске уже нет, альбом всё равно уходит в корзину, но "
            "вернуть его оттуда нельзя: только очистить. Место в коллекции освобождается — "
            "на нём может лечь другое издание. LMS обновится позже, в фоне. В журнал идёт "
            "запись «Перенос в корзину». Нужна роль «Удаление»."
        ),
        request=None,
        responses={
            204: OpenApiResponse(description="Альбом в корзине."),
            401: NO_TOKEN,
            403: NO_TRASH_RIGHT,
            404: OpenApiResponse(description="Альбома нет или он уже в корзине."),
            409: OpenApiResponse(
                REFUSAL,
                description="Папку не удалось перенести, альбом остался в коллекции.",
                examples=[
                    OpenApiExample(
                        "Нет прав на папку",
                        value={
                            "detail": "Не удалось перенести папку в корзину: Отказано в доступе."
                        },
                    )
                ],
            ),
        },
    )
    @action(detail=True, methods=["post"])
    def trash(self, request: Request, pk: str) -> Response:
        """Переносит альбом в корзину."""
        album = self.get_object()
        try:
            trash_album(album, cast(User, request.user))
        except OSError as error:
            return Response(
                {"detail": f"Не удалось перенести папку в корзину: {reason(error)}."},
                status=status.HTTP_409_CONFLICT,
            )
        _request_rescan()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(
        summary="Восстановить альбом из корзины",
        description=(
            "Папка возвращается на то место в коллекции, где лежала. Если оно занято — "
            "на диске уже есть такая папка или другой альбом занимает этот путь, — или в "
            "коллекции уже есть такой же альбом (исполнитель, название без учёта регистра, "
            "издание и качество), восстановление отказывает, а не подбирает другое место: "
            "сначала нужно разобраться с тем, что мешает. Отказывает и когда папки альбома "
            "в корзине нет. Исполнитель, удалённый вместе с альбомом, возвращается тоже. "
            "Пока альбом лежал в корзине, исполнителя могли переименовать, поэтому папка и "
            "теги подтянутся к базе позже, в фоне. В журнал идёт запись «Восстановление "
            "из корзины». В ответе карточка альбома. Нужна роль «Удаление»."
        ),
        request=None,
        responses={
            200: AlbumDetailSerializer,
            401: NO_TOKEN,
            403: NO_RESTORE_RIGHT,
            404: OpenApiResponse(description="Альбома нет или он не в корзине."),
            409: OpenApiResponse(
                REFUSAL,
                description="Альбом вернуть нельзя; в `detail` — причина, в корзине всё осталось.",
                examples=[
                    OpenApiExample(
                        "Папка занята",
                        value={"detail": "Папка «The Beatles/1965 - Help!» уже занята."},
                    ),
                    OpenApiExample(
                        "Такой альбом есть",
                        value={
                            "detail": (
                                "В коллекции уже есть этот альбом с тем же изданием и качеством."
                            )
                        },
                    ),
                    OpenApiExample(
                        "Папки нет в корзине",
                        value={"detail": "Папки альбома нет в корзине — восстанавливать нечего."},
                    ),
                ],
            ),
        },
    )
    @action(detail=True, methods=["post"])
    def restore(self, request: Request, pk: str) -> Response:
        """Возвращает альбом из корзины в коллекцию."""
        album = self.get_object()
        try:
            restore_album(album, cast(User, request.user))
        except TrashError as error:
            return Response({"detail": str(error)}, status=status.HTTP_409_CONFLICT)
        return Response(self.get_serializer(album).data)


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

    @extend_schema(
        summary="Прослушать трек",
        description=(
            "Файл трека для тега `<audio>`. Токен не нужен: ссылку берут из `audio_url` "
            "карточки трека. Она действует 2 часа и открывает один трек тому, кто получил "
            "карточку. Если пользователя заблокировали или он потерял право смотреть "
            "медиатеку, ссылка перестаёт работать — 403.\n\n"
            + audio_delivery(
                "/protected-music/collection/The%20Beatles/1965%20-%20Help/01%20-%20Help.flac"
            )
        ),
        parameters=[SIGN],
        responses={
            (200, "audio/*"): OpenApiResponse(OpenApiTypes.BINARY, description="Файл трека."),
            403: BAD_LINK,
            404: OpenApiResponse(
                description="Трека нет, его альбом в корзине или файл пропал с диска."
            ),
            415: NOT_PLAYABLE,
        },
    )
    @action(
        detail=True,
        methods=["get"],
        authentication_classes=(),
        permission_classes=(AllowAny,),
    )
    def audio(self, request: Request, pk: str) -> HttpResponseBase:
        """Отдаёт файл трека, если подпись в ссылке верна."""
        check_sign(request, "track", pk, "catalog.view_track")
        track = self.get_object()
        file = Path(ServiceSettings.load().collection_path) / track.path
        return audio_response(file, track.format)


@extend_schema_view(
    list=extend_schema(
        summary="Исполнители словаря",
        description=(
            "Исполнители словаря без удалённых. Поиск (`search`) — по имени и псевдонимам; "
            "несколько слов должны найтись все, каждое в имени или в любом из псевдонимов. "
            "Сортировка (`ordering`, минус перед именем — по убыванию): `artist_sort` — по "
            "имени для сортировки, если оно задано («Beatles, The»), иначе по имени; "
            "`album_count` — по числу альбомов не в корзине; `created_at`. По умолчанию — "
            "по `artist_sort`. Доступно всем ролям."
        ),
        responses={200: ArtistSerializer(many=True), 401: NO_TOKEN, 403: NO_VIEW_ARTISTS},
    ),
    retrieve=extend_schema(
        summary="Карточка исполнителя",
        description=(
            "Псевдонимы по алфавиту и альбомы по году и названию — без тех, что в корзине. "
            "Удалённого исполнителя не отдаёт. Доступно всем ролям."
        ),
        responses={
            200: ArtistDetailSerializer,
            401: NO_TOKEN,
            403: NO_VIEW_ARTISTS,
            404: NO_ARTIST,
        },
    ),
    create=extend_schema(
        summary="Добавить исполнителя",
        description=(
            "Заводит исполнителя в словаре: имя, уточнение для одноимённых («американский "
            "музыкант») и имя для сортировки («Beatles, The»; пусто — сортировка по имени). "
            "Нельзя завести второго с тем же именем без учёта регистра и тем же уточнением — "
            "в том числе среди удалённых. Запись попадает в журнал. Нужна роль «Пополнение» "
            "или «Редактирование»."
        ),
        request=ArtistWriteSerializer,
        responses={
            201: ArtistDetailSerializer,
            400: OpenApiResponse(
                EDIT_ERRORS,
                description=(
                    "Неверное значение поля — ошибка под его именем; такой исполнитель уже "
                    "есть — в `non_field_errors`."
                ),
                examples=[
                    OpenApiExample(
                        "Исполнитель уже есть",
                        value={
                            "non_field_errors": [
                                "Исполнитель «AC/DC» уже есть в словаре. "
                                "Если это другой исполнитель, добавьте уточнение."
                            ]
                        },
                    ),
                    OpenApiExample(
                        "Пустое имя", value={"name": ["Это поле не может быть пустым."]}
                    ),
                ],
            ),
            401: NO_TOKEN,
            403: forbidden("Нет права добавлять исполнителей."),
        },
    ),
    partial_update=extend_schema(
        summary="Изменить исполнителя",
        description=(
            "Имя, уточнение и имя для сортировки; присылать нужно только изменившиеся поля. "
            "Нельзя занять имя другого исполнителя: имя без учёта регистра и уточнение "
            "не должны совпасть. Нельзя и переименовать так, чтобы папка по шаблону оказалась "
            "занята: она не должна лежать на диске или принадлежать другому альбому. Все "
            "ошибки такого рода приходят в `non_field_errors`.\n\n"
            "При смене имени старое написание становится псевдонимом — если не сводится к "
            "новому имени и им ещё не записан псевдоним. Исполнитель трека, записанный ровно "
            "старым именем, меняется на новое. Папки альбомов переименуются, а теги "
            "перепишутся в фоне; то же произойдёт при смене имени для сортировки, но "
            "папки тогда останутся. Смена только уточнения файлов не касается. База "
            "меняется сразу, и в ответе уже новые значения. В журнал идёт запись с прежними "
            "и новыми значениями; если ничего не изменилось, не происходит ничего. "
            "Нужна роль «Редактирование»."
        ),
        request=ArtistWriteSerializer,
        responses={
            200: ArtistDetailSerializer,
            400: OpenApiResponse(
                EDIT_ERRORS,
                description=(
                    "Неверное значение поля — ошибка под его именем; такой исполнитель уже "
                    "есть или папка альбома занята — в `non_field_errors`."
                ),
                examples=[
                    OpenApiExample(
                        "Исполнитель уже есть",
                        value={
                            "non_field_errors": [
                                "Исполнитель «AC/DC» уже есть в словаре. "
                                "Если это другой исполнитель, добавьте уточнение."
                            ]
                        },
                    ),
                    OpenApiExample(
                        "Папка занята",
                        value={
                            "non_field_errors": ["Папка «The Beatles/1965 - Help!» уже занята."]
                        },
                    ),
                ],
            ),
            401: NO_TOKEN,
            403: forbidden("Нет права изменять исполнителей."),
            404: NO_ARTIST,
        },
    ),
    destroy=extend_schema(
        summary="Удалить исполнителя",
        description=(
            "Без единого альбома исполнитель удаляется сразу, вместе с псевдонимами и "
            "участием в чужих треках; запись об исполнителе в треках и теги файлов не "
            "меняются. Если альбомы есть, все они уходят в корзину, а исполнитель пропадает "
            "из словаря и окончательно удаляется, когда при очистке корзины уйдёт его "
            "последний альбом. Восстановление любого из этих альбомов возвращает и "
            "исполнителя. Альбомы, что уже лежали в корзине, там и остаются. Если папку "
            "какого-то альбома перенести не удалось, удаление останавливается: альбомы, "
            "которые успели уйти, остаются в корзине, а исполнитель в словаре — повторное "
            "удаление продолжит с оставшихся. LMS обновится позже, в фоне. В журнал идёт "
            "запись «Удаление», а на каждый альбом — «Перенос в корзину». "
            "Нужна роль «Удаление»."
        ),
        responses={
            204: OpenApiResponse(description="Исполнитель удалён."),
            401: NO_TOKEN,
            403: NO_DELETE_ARTIST_RIGHT,
            404: NO_ARTIST,
            409: OpenApiResponse(
                REFUSAL,
                description="Папку альбома перенести не удалось; в `detail` — какого и почему.",
                examples=[
                    OpenApiExample(
                        "Нет прав на папку",
                        value={
                            "detail": (
                                "Не удалось перенести в корзину альбом «The Beatles — Help! "
                                "(1965)»: Отказано в доступе."
                            )
                        },
                    )
                ],
            ),
        },
    ),
)
@extend_schema(tags=[ARTISTS_TAG])
class ArtistViewSet(
    mixins.CreateModelMixin, mixins.UpdateModelMixin, viewsets.ReadOnlyModelViewSet[Artist]
):
    permission_classes = (ModelPermissions,)
    action_permissions = {"merge": ("catalog.merge_artist",)}
    http_method_names = ("get", "post", "patch", "delete", "options", "head")
    # Поиск по псевдонимам идёт подзапросом, поэтому исполнитель не двоится,
    # а счётчик альбомов верный.
    search_fields = ("name", "aliases__name")
    ordering_fields = ("artist_sort", "album_count", "created_at")
    ordering = ("artist_sort",)

    @override
    def get_queryset(self) -> QuerySet[Artist]:
        queryset = Artist.objects.active().annotate(
            album_count=Count("albums", filter=Q(albums__deleted_at__isnull=True)),
            # Имя для сортировки («Beatles, The») или, если его нет, обычное имя.
            artist_sort=Lower(Coalesce(NullIf("sort_name", Value("")), "name")),
        )
        # Создание, правка и слияние отвечают карточкой, ей нужно то же, что и просмотру.
        if self.action not in ("retrieve", "create", "partial_update", "merge"):
            return queryset
        return queryset.prefetch_related(
            "aliases",
            Prefetch(
                "albums",
                queryset=Album.objects.active().order_by("year", "title"),
                to_attr="active_albums",
            ),
        )

    @override
    def get_serializer_class(self) -> type[serializers.BaseSerializer[Artist]]:
        if self.action == "retrieve":
            return ArtistDetailSerializer
        if self.action in ("create", "partial_update"):
            return ArtistWriteSerializer
        if self.action == "merge":
            return ArtistMergeSerializer
        return ArtistSerializer

    @override
    def perform_create(self, serializer: serializers.BaseSerializer[Artist]) -> None:
        with transaction.atomic():
            artist = serializer.save()
            record(
                JournalAction.CREATE,
                user=self.request.user,
                target=artist,
                message=f"Исполнитель «{artist}» добавлен в словарь.",
            )
        # Ответ — карточка: у только что созданного нет ни счётчика альбомов, ни списков.
        serializer.instance = self.get_queryset().get(pk=artist.pk)

    @override
    def perform_update(self, serializer: serializers.BaseSerializer[Artist]) -> None:
        artist = cast(Artist, serializer.instance)
        changes = changed_fields(artist, serializer.validated_data)
        if not changes:
            return
        old_name = artist.name
        before = {name: getattr(artist, name) for name in changes}
        album_ids: set[int] = set()
        with transaction.atomic():
            serializer.save()
            if "name" in changes:
                album_ids = rename_artist(artist, old_name)
            elif "sort_name" in changes:
                album_ids = artist_album_ids(artist)
            record(
                JournalAction.UPDATE,
                user=self.request.user,
                target=artist,
                message="Изменён исполнитель",
                details={"before": before, "after": changes},
            )
            # Задачи стартуют, только когда правка уже в базе: иначе они увидят старые значения.
            for album_id in sorted(album_ids):
                transaction.on_commit(partial(sync_album_files.delay, album_id))

    def destroy(self, request: Request, pk: str) -> Response:
        """Удаляет исполнителя, а его альбомы отправляет в корзину."""
        artist = self.get_object()
        try:
            moved = delete_artist(artist, cast(User, request.user))
        except TrashError as error:
            # Часть альбомов к этому времени уже в корзине, поэтому LMS необходимо обновить.
            _request_rescan()
            return Response({"detail": str(error)}, status=status.HTTP_409_CONFLICT)
        if moved:
            _request_rescan()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(
        summary="Слить исполнителей",
        description=(
            "Исполнитель из адреса сливается с эталоном `into` и удаляется. К эталону "
            "переходят все его альбомы, в том числе из корзины, связи с треками (у трека, "
            "где эталон уже указан, он не задваивается) и псевдонимы. Имя слитого "
            "исполнителя становится псевдонимом эталона — если не сводится к имени эталона "
            "и им ещё не записан псевдоним. Исполнитель трека, записанный ровно этим "
            "именем, меняется на имя эталона.\n\n"
            "Если у эталона уже есть такой же альбом (название без учёта регистра, издание "
            "и качество) или папка по шаблону оказывается занята, слияние отказывает, а не "
            "решает это само: сначала нужно разобраться с альбомами. Все такие проблемы "
            "приходят списком в `non_field_errors`. Эталон — исполнитель из словаря, "
            "не удалённый и не тот же самый.\n\n"
            "База меняется сразу, и в ответе карточка эталона. Папки альбомов переименуются, "
            "а теги перепишутся в фоне. В журнал идёт запись «Слияние» с ID и именем "
            "слитого и ID перешедших альбомов. Нужна роль «Редактирование»."
        ),
        request=ArtistMergeSerializer,
        responses={
            200: ArtistDetailSerializer,
            400: OpenApiResponse(
                EDIT_ERRORS,
                description=(
                    "Эталон не найден или совпадает с исполнителем — ошибка под `into`; "
                    "альбом повторяется или папка занята — в `non_field_errors`."
                ),
                examples=[
                    OpenApiExample(
                        "Такой альбом уже есть",
                        value={
                            "non_field_errors": [
                                "У «The Beatles» уже есть «Help!» с тем же изданием и качеством."
                            ]
                        },
                    ),
                    OpenApiExample(
                        "Папка занята",
                        value={
                            "non_field_errors": ["Папка «The Beatles/1965 - Help!» уже занята."]
                        },
                    ),
                    OpenApiExample(
                        "Слияние с самим собой",
                        value={"into": ["Исполнителя нельзя слить с самим собой."]},
                    ),
                ],
            ),
            401: NO_TOKEN,
            403: forbidden("Нет права объединять исполнителей."),
            404: NO_ARTIST,
        },
    )
    @action(detail=True, methods=["post"])
    def merge(self, request: Request, pk: str) -> Response:
        """Сливает исполнителя с эталоном."""
        source = self.get_object()
        serializer = self.get_serializer(source, data=request.data)
        serializer.is_valid(raise_exception=True)
        target = cast(Artist, serializer.validated_data["into"])
        # После слияния записи слитого исполнителя нет, данные для журнала считываются заранее.
        message = f"Исполнитель «{source}» влит в «{target}»."
        details = {
            "merged": {"id": source.pk, "name": source.name},
            "albums": sorted(Album.objects.filter(artist=source).values_list("pk", flat=True)),
        }
        with transaction.atomic():
            album_ids = merge_artists(source, target)
            record(
                JournalAction.MERGE,
                user=request.user,
                target=target,
                message=message,
                details=details,
            )
            # Задачи стартуют, только когда слияние уже в базе: иначе они увидят старые значения.
            for album_id in sorted(album_ids):
                transaction.on_commit(partial(sync_album_files.delay, album_id))
        card = ArtistDetailSerializer(
            self.get_queryset().get(pk=target.pk), context=self.get_serializer_context()
        )
        return Response(card.data)


@extend_schema(tags=[TAG])
class TrashView(APIView):
    permission_classes = (HasPermissions,)
    required_permissions = ("catalog.view_album",)

    @extend_schema(
        summary="Корзина",
        description=(
            "Что лежит в корзине: альбомы из коллекции и папки отклонённых кандидатов, новые "
            "сверху, без пагинации. У каждой записи размер папки в байтах — сколько места "
            "освободит очистка; 0, если папки уже нет. Корзина ничего не удаляет сама: "
            "всё лежит, пока владелец не очистит её. Доступно всем ролям."
        ),
        responses={
            200: TrashContentsSerializer,
            401: NO_TOKEN,
            403: NO_VIEW_RIGHT,
        },
    )
    def get(self, request: Request) -> Response:
        """Отдаёт перечень корзины."""
        return Response(TrashContentsSerializer(trash_contents()).data)


@extend_schema(tags=[TAG])
class TrashPurgeView(APIView):
    permission_classes = (HasPermissions,)
    required_permissions = ("catalog.purge_trash",)

    @extend_schema(
        summary="Очистить корзину",
        description=(
            "Окончательно удаляет с диска и из базы выбранные альбомы и папки отклонённых "
            "кандидатов. Необратимо; доступно только владельцу. Присылать нужно ID из "
            "перечня корзины, оба списка обязательны и могут быть пустыми: удаляется только "
            "то, что человек видел в перечне. ID, которых уже нет в корзине (перечень мог "
            "устареть), молча пропускаются, а альбомы, которые не в корзине, не трогаются "
            "никогда. Вместе с альбомом уходят его треки и сообщения об ошибках; исполнитель, "
            "удалённый вместе с альбомами, — когда не осталось ни одного его альбома. "
            "Отклонённый кандидат остаётся в списке принятых решений, без папки в корзине. "
            "В журнал идёт одна запись «Очистка корзины» с перечнем удалённого. В ответе — "
            "сколько удалено."
        ),
        request=TrashPurgeSerializer,
        responses={
            200: OpenApiResponse(
                TrashPurgeResultSerializer,
                examples=[OpenApiExample("Удалено", value={"albums": 2, "rejected": 1})],
            ),
            400: OpenApiResponse(
                PURGE_ERRORS,
                description="Не хватает списка или в нём не ID — ошибка под именем списка.",
                examples=[OpenApiExample("Нет списка", value={"rejected": ["Обязательное поле."]})],
            ),
            401: NO_TOKEN,
            403: forbidden("Нет права очищать корзину."),
            409: OpenApiResponse(
                REFUSAL,
                description="Папку не удалось удалить; записи в базе не изменились.",
                examples=[
                    OpenApiExample(
                        "Нет прав",
                        value={"detail": "Не удалось очистить корзину: Permission denied."},
                    )
                ],
            ),
        },
    )
    def post(self, request: Request) -> Response:
        """Очищает корзину от выбранного."""
        serializer = TrashPurgeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            albums, rejected = purge(
                serializer.validated_data["albums"],
                serializer.validated_data["rejected"],
                cast(User, request.user),
            )
        except OSError as error:
            return Response(
                {"detail": f"Не удалось очистить корзину: {reason(error)}."},
                status=status.HTTP_409_CONFLICT,
            )
        return Response({"albums": albums, "rejected": rejected})
