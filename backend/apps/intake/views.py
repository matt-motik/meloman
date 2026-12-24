from collections.abc import Callable
from dataclasses import asdict
from datetime import timedelta
from pathlib import Path
from typing import Any, cast, override

from django.contrib.contenttypes.models import ContentType
from django.db.models import Count, Prefetch, QuerySet
from django.http import Http404, HttpResponse, HttpResponseBase
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
    inline_serializer,
)
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audio.preview import audio_response, check_sign
from apps.audit.models import JournalEntry
from apps.audit.serializers import JournalEntrySerializer
from apps.core.models import ServiceSettings
from apps.core.openapi import (
    BAD_LINK,
    BAD_PICTURE_LINK,
    MESSAGE,
    NOT_PLAYABLE,
    SIGN,
    audio_delivery,
    field_errors,
    forbidden,
    picture_sign,
)
from apps.core.pagination import PageNumberPagination
from apps.core.permissions import HasPermissions, ModelPermissions
from apps.core.pictures import cacheable, check_picture_sign
from apps.intake import workflow
from apps.intake.covers import preview_jpeg
from apps.intake.filters import CandidateFilter
from apps.intake.incoming import AUDIO_EXTENSIONS
from apps.intake.issues import ISSUE_DESCRIPTIONS
from apps.intake.models import CLOSED_STATUSES, Candidate, CandidateStatus, CandidateTrack
from apps.intake.releases import choose_release, search_title
from apps.intake.selection import save_selection
from apps.intake.serializers import (
    CandidateDetailSerializer,
    CandidateSerializer,
    MusicBrainzSearchSerializer,
    RejectSerializer,
    ReleaseChoiceSerializer,
    ReleaseVariantSerializer,
    ReturnSerializer,
    ScanStateSerializer,
    SelectionSerializer,
)
from apps.intake.tasks import is_scan_running, last_scan_result, last_scan_started, scan_incoming
from apps.integrations.musicbrainz import MusicBrainzError, ReleaseNotFoundError, search_releases
from apps.users.models import User

TAG = "Входящие"
NO_TOKEN = OpenApiResponse(description="Нет access-токена или он просрочен.")
NO_VIEW_RIGHT = forbidden("Нет права просматривать Входящие.")

FORMATS = ", ".join(sorted(ext[1:].upper() for ext in AUDIO_EXTENSIONS))
ISSUE_CODES = "\n".join(f"- `{code}` — {text}" for code, text in ISSUE_DESCRIPTIONS.items())
CONFIDENCE_SCALE = """\
Достоверность варианта, %:

- словарь исполнителей (эталон или псевдоним) — 95;
- MusicBrainz — 95, если совпали каталожный номер и число треков; 70, если только
  число треков (тогда поля издания предлагаются, но не отмечаются);
- CUE — 85, тег — 80; −10, если кодировку пришлось исправлять;
- имя папки — до 50, имя файла — до 40, по надёжности шаблона; −10 за `_`
  вместо символов;
- +5 за каждый другой источник с тем же значением, не выше 99.

Отмечается вариант с наибольшей достоверностью, итог кандидата — минимум по
исполнителю, альбому и названиям треков."""

ACCEPT_PROBLEMS = inline_serializer(
    "AcceptProblems",
    {
        "parse_errors": serializers.ListField(child=serializers.CharField(), required=False),
        "artist": serializers.ListField(child=serializers.CharField(), required=False),
        "fields": serializers.ListField(
            child=inline_serializer(
                "MissingField",
                {
                    "field": serializers.CharField(),
                    "track": serializers.IntegerField(allow_null=True),
                    "message": serializers.CharField(),
                },
            ),
            required=False,
        ),
        "duplicate": serializers.ListField(child=serializers.CharField(), required=False),
    },
)
HISTORY_PAGE = inline_serializer(
    "CandidateHistoryPage",
    {
        "count": serializers.IntegerField(),
        "next": serializers.URLField(allow_null=True),
        "previous": serializers.URLField(allow_null=True),
        "results": JournalEntrySerializer(many=True),
    },
)
RELEASE_ERRORS = field_errors("ReleaseChoiceErrors", "release_id")
SEARCH_ERRORS = field_errors(
    "MusicBrainzSearchErrors", "non_field_errors", "artist", "album", "catalog_number"
)
NOT_FOUND = OpenApiResponse(description="Кандидата нет.")
MUSICBRAINZ_DOWN = OpenApiResponse(
    MESSAGE,
    description="MusicBrainz выключен в настройках или не отвечает.",
    examples=[
        OpenApiExample("Недоступен", value={"detail": "MusicBrainz недоступен: сервер перегружен."})
    ],
)
EDIT_FORBIDDEN = "Кандидат в работе у anna — править его может только тот, кто взял."
EDIT_CONFLICT = (
    "Править можно только кандидата в работе, а этот — «Готов к проверке». "
    "Сначала возьмите его в работу."
)


def _conflict(example: str) -> OpenApiResponse:
    return OpenApiResponse(
        MESSAGE,
        description="Кандидат не в том статусе: его уже взяли, вернули или закрыли.",
        examples=[OpenApiExample("Не тот статус", value={"detail": example})],
    )


def _forbidden(example: str) -> OpenApiResponse:
    return OpenApiResponse(
        MESSAGE,
        description="Нет права или кандидат в работе у другого человека.",
        examples=[OpenApiExample("Нет доступа", value={"detail": example})],
    )


@extend_schema(tags=[TAG])
class ScanView(APIView):
    permission_classes = (HasPermissions,)

    @property
    def required_permissions(self) -> tuple[str, ...]:
        """Смотреть состояние может любой, кто видит Входящие, запускать — Пополнение."""
        if self.request.method == "POST":
            return ("intake.scan_incoming",)
        return ("intake.view_candidate",)

    @extend_schema(
        summary="Состояние сканирования",
        description=(
            "Идёт ли сканирование Incoming, когда было последнее и что оно нашло, "
            "когда следующий запуск по расписанию. Доступно всем, кто видит Входящие."
        ),
        responses={200: ScanStateSerializer, 401: NO_TOKEN, 403: NO_VIEW_RIGHT},
    )
    def get(self, request: Request) -> Response:
        """Отдаёт состояние сканирования."""
        return Response(ScanStateSerializer(_scan_state()).data)

    @extend_schema(
        summary="Запустить сканирование",
        description=(
            "Ставит сканирование Incoming в фоновую очередь. Новые и изменённые папки "
            "станут кандидатами и разберутся. Нужно право «Запускать сканирование "
            f"Incoming» (роль «Пополнение»). Поддерживаемые форматы: {FORMATS}."
        ),
        request=None,
        responses={
            202: MESSAGE,
            401: NO_TOKEN,
            403: forbidden("Нет права запускать сканирование."),
            409: OpenApiResponse(
                MESSAGE,
                description="Сканирование уже идёт.",
                examples=[
                    OpenApiExample(
                        "Уже идёт",
                        value={"detail": "Сканирование уже идёт — дождитесь, пока оно закончится."},
                    )
                ],
            ),
        },
    )
    def post(self, request: Request) -> Response:
        """Ставит сканирование в очередь, если оно ещё не идёт."""
        # Второй запуск задача пропустит и сама, но здесь пользователь сразу видит причину.
        if is_scan_running():
            return Response(
                {"detail": "Сканирование уже идёт — дождитесь, пока оно закончится."},
                status=status.HTTP_409_CONFLICT,
            )
        scan_incoming.delay(user_id=request.user.pk)
        return Response({"detail": "Сканирование запущено."}, status=status.HTTP_202_ACCEPTED)


@extend_schema_view(
    list=extend_schema(
        summary="Очередь Входящих",
        description=(
            "Кандидаты на добавление в коллекцию. По умолчанию — в порядке появления. "
            "Фильтры: статус (можно несколько), верхняя папка, есть ли похожий альбом "
            "в коллекции; поиск по обнаруженным исполнителю и альбому и по пути; "
            "сортировка по достоверности и датам. Доступно всем ролям."
        ),
        responses={200: CandidateSerializer(many=True), 401: NO_TOKEN, 403: NO_VIEW_RIGHT},
    ),
    retrieve=extend_schema(
        summary="Карточка кандидата",
        description=(
            "Файлы, варианты каждого поля из всех источников, варианты обложки, ошибки "
            "разбора, издания из MusicBrainz, похожие исполнители словаря и альбомы этого "
            "исполнителя в коллекции. Варианты полей трека лежат внутри трека.\n\n"
            f"{CONFIDENCE_SCALE}\n\nКоды ошибок и предупреждений разбора:\n\n{ISSUE_CODES}"
        ),
        responses={
            200: CandidateDetailSerializer,
            401: NO_TOKEN,
            403: NO_VIEW_RIGHT,
            404: OpenApiResponse(description="Кандидата нет."),
        },
    ),
)
@extend_schema(tags=[TAG])
class CandidateViewSet(viewsets.ReadOnlyModelViewSet[Candidate]):
    permission_classes = (ModelPermissions,)
    # Остальные проверки (чей кандидат, кто его возвращает) — в workflow.
    action_permissions = {
        "take": ("intake.take_candidate",),
        "return_": ("intake.view_candidate",),
        "selection": ("intake.take_candidate",),
        "musicbrainz_release": ("intake.take_candidate",),
        "musicbrainz_search": ("intake.take_candidate",),
        "reparse": ("intake.take_candidate",),
        "reject": ("intake.finish_candidate",),
        "accept": ("intake.finish_candidate",),
        "history": ("intake.view_candidate",),
    }
    filterset_class = CandidateFilter
    search_fields = ("detected_artist", "detected_album", "path")
    ordering_fields = ("confidence", "created_at", "updated_at")
    ordering = ("created_at",)

    # Действия, которые отвечают полной карточкой кандидата.
    CARD_ACTIONS = frozenset(
        {
            "retrieve",
            "take",
            "return_",
            "selection",
            "musicbrainz_release",
            "reparse",
            "reject",
            "accept",
        }
    )

    @override
    def get_queryset(self) -> QuerySet[Candidate]:
        queryset = Candidate.objects.select_related("taken_by").annotate(
            track_count=Count("tracks")
        )
        if self.action in self.CARD_ACTIONS:
            tracks = CandidateTrack.objects.prefetch_related("proposals")
            queryset = queryset.select_related("chosen_artist").prefetch_related(
                Prefetch("tracks", queryset=tracks), "proposals", "covers"
            )
        return queryset

    @override
    def get_serializer_class(self) -> type[serializers.BaseSerializer[Candidate]]:
        if self.action in self.CARD_ACTIONS:
            return CandidateDetailSerializer
        return CandidateSerializer

    @extend_schema(
        summary="Взять в работу",
        description=(
            "Кандидат переходит из «готов к проверке» в «в работе» и закрепляется за вами: "
            "пока он у вас, другие его не правят. Нужно право «Брать кандидата в работу "
            "и править» (роль «Пополнение»). Если двое берут одного кандидата одновременно, "
            "успевает первый, второй получает 409."
        ),
        request=None,
        responses={
            200: CandidateDetailSerializer,
            401: NO_TOKEN,
            403: _forbidden("Нет права брать кандидатов в работу."),
            404: NOT_FOUND,
            409: _conflict("Кандидат уже в работе у anna."),
        },
    )
    @action(detail=True, methods=["post"])
    def take(self, request: Request, pk: str) -> Response:
        """Берёт кандидата в работу."""
        candidate = self.get_object()
        return self._transition(lambda user: workflow.take(candidate, user), candidate)

    @extend_schema(
        summary="Вернуть в очередь",
        description=(
            "Кандидат из «в работе» возвращается в «готов к проверке», и его может взять "
            "кто угодно. Выбор, сделанный в карточке, сохраняется. Своего кандидата "
            "возвращает тот, кто его взял; чужого — только владелец (право «Возвращать "
            "в очередь чужих кандидатов»), с комментарием, почему."
        ),
        request=ReturnSerializer,
        responses={
            200: CandidateDetailSerializer,
            401: NO_TOKEN,
            403: _forbidden(
                "Кандидат в работе у anna — вернуть его может тот, кто взял, или владелец."
            ),
            404: NOT_FOUND,
            409: _conflict("Вернуть в очередь можно только кандидата в работе."),
        },
    )
    @action(detail=True, methods=["post"], url_path="return")
    def return_(self, request: Request, pk: str) -> Response:
        """Возвращает кандидата в очередь."""
        candidate = self.get_object()
        body = ReturnSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        comment = body.validated_data.get("comment", "")
        return self._transition(
            lambda user: workflow.return_to_queue(candidate, user, comment), candidate
        )

    @extend_schema(
        summary="Сохранить выбор",
        description=(
            "Набор выбора принимающего целиком: по каждому полю альбома и трека — вариант "
            "(`proposal`), своё значение (`value`) или «как в файле» (`as_is: true`); "
            "исполнитель — существующий эталон (`id`) или новый (`name`, `disambiguation`); "
            "обложка — ID варианта из `covers` или `null`, если альбом без обложки; "
            "решение по похожему альбому коллекции. Чего в наборе нет, то не меняется.\n\n"
            "Сохранять можно сколько угодно раз: тот же набор ничего не меняет и не пишет "
            "в журнал, каждое изменённое поле — отдельная запись «Кандидат изменён» с тем, "
            "что было и что стало.\n\n"
            "Править может только тот, кто взял кандидата в работу. «Заменить» альбом "
            "в коллекции — только с правом «Удаление»: старый уходит в корзину."
        ),
        request=SelectionSerializer,
        examples=[
            OpenApiExample(
                "Названия из MusicBrainz, своё издание, новый исполнитель",
                request_only=True,
                value={
                    "fields": [
                        {"field": "album", "proposal": 101},
                        {"field": "edition", "value": "Japan, TOCP-65272"},
                        {"field": "genre", "as_is": True},
                        {"field": "track_title", "track": 55, "proposal": 230},
                    ],
                    "artist": {"name": "Beck", "disambiguation": "американский музыкант"},
                    "cover": 12,
                    "duplicate": {"decision": "new_edition", "album": 42},
                },
            )
        ],
        responses={
            200: CandidateDetailSerializer,
            400: OpenApiResponse(
                OpenApiTypes.OBJECT,
                description=(
                    "Ошибки в наборе — по путям, например "
                    '`{"fields": {"0": {"proposal": ["У этого поля нет такого варианта."]}}}`.'
                ),
                examples=[
                    OpenApiExample(
                        "Нет такого варианта",
                        value={
                            "fields": {"0": {"proposal": ["У этого поля нет такого варианта."]}}
                        },
                    ),
                    OpenApiExample(
                        "Нет такой обложки", value={"cover": ["У кандидата нет такой обложки."]}
                    ),
                ],
            ),
            401: NO_TOKEN,
            403: _forbidden(EDIT_FORBIDDEN),
            404: NOT_FOUND,
            409: _conflict(EDIT_CONFLICT),
        },
    )
    @action(detail=True, methods=["put"])
    def selection(self, request: Request, pk: str) -> Response:
        """Сохраняет набор выбора."""
        candidate = self.get_object()

        def save(user: User) -> Candidate:
            # Сначала проверяется право на правку, затем набор: поля чужого кандидата
            # не проверяются.
            workflow.ensure_editable(candidate, user)
            body = SelectionSerializer(data=request.data, context={"candidate": candidate})
            body.is_valid(raise_exception=True)
            save_selection(candidate, user, body.selection())
            return candidate

        return self._transition(save, candidate)

    @extend_schema(
        summary="Выбрать издание MusicBrainz",
        description=(
            "Выбирает издание из найденных при разборе (`musicbrainz_releases` в карточке) "
            "или из своего поиска — тогда оно добавляется к найденным. Варианты MusicBrainz "
            "пересобираются по выбранному изданию. Выбор по другим источникам и свои "
            "значения не меняются; поле, взятое из MusicBrainz, остаётся взятым из "
            "MusicBrainz — уже из нового издания.\n\n"
            "Только для кандидата в работе у вас, право «Брать кандидата в работу и править»."
        ),
        request=ReleaseChoiceSerializer,
        responses={
            200: CandidateDetailSerializer,
            400: OpenApiResponse(
                RELEASE_ERRORS,
                description='Такого издания в MusicBrainz нет: `{"release_id": [...]}`.',
                examples=[
                    OpenApiExample(
                        "Издания нет", value={"release_id": ["В MusicBrainz такого издания нет."]}
                    )
                ],
            ),
            401: NO_TOKEN,
            403: _forbidden(EDIT_FORBIDDEN),
            404: NOT_FOUND,
            409: _conflict(EDIT_CONFLICT),
            503: MUSICBRAINZ_DOWN,
        },
    )
    @action(detail=True, methods=["post"], url_path="musicbrainz-release")
    def musicbrainz_release(self, request: Request, pk: str) -> Response:
        """Выбирает издание MusicBrainz."""
        candidate = self.get_object()

        def choose(user: User) -> Candidate:
            workflow.ensure_editable(candidate, user)
            body = ReleaseChoiceSerializer(data=request.data)
            body.is_valid(raise_exception=True)
            choose_release(candidate, user, str(body.validated_data["release_id"]))
            return candidate

        try:
            return self._transition(choose, candidate)
        except ReleaseNotFoundError:
            return Response(
                {"release_id": ["В MusicBrainz такого издания нет."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except MusicBrainzError as e:
            return Response({"detail": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

    @extend_schema(
        summary="Искать издание в MusicBrainz",
        description=(
            "Свой запрос к MusicBrainz, когда разбор не нашёл нужное издание: альбом, "
            "каталожный номер или оба, исполнитель уточняет поиск по альбому. Хвосты "
            "в скобках у альбома отбрасываются. Найденное выбирается методом «Выбрать "
            "издание MusicBrainz».\n\n"
            "Только для кандидата в работе у вас: искать — часть правки, а запросы "
            "к MusicBrainz ограничены одним в секунду на весь сервис."
        ),
        parameters=[
            OpenApiParameter("artist", OpenApiTypes.STR, description="Исполнитель."),
            OpenApiParameter("album", OpenApiTypes.STR, description="Альбом."),
            OpenApiParameter(
                "catalog_number", OpenApiTypes.STR, description="Каталожный номер издания."
            ),
        ],
        responses={
            200: ReleaseVariantSerializer(many=True),
            400: OpenApiResponse(
                SEARCH_ERRORS,
                description="Не указаны ни альбом, ни каталожный номер.",
                examples=[
                    OpenApiExample(
                        "Нечего искать",
                        value={"non_field_errors": ["Укажите альбом или каталожный номер."]},
                    )
                ],
            ),
            401: NO_TOKEN,
            403: _forbidden(EDIT_FORBIDDEN),
            404: NOT_FOUND,
            409: _conflict(EDIT_CONFLICT),
            503: MUSICBRAINZ_DOWN,
        },
    )
    @action(detail=True, methods=["get"], url_path="musicbrainz-search")
    def musicbrainz_search(self, request: Request, pk: str) -> Response:
        """Ищет издания в MusicBrainz по запросу принимающего."""
        candidate = self.get_object()
        try:
            workflow.ensure_editable(candidate, cast(User, request.user))
        except workflow.TransitionError as e:
            return _refusal(e)
        query = MusicBrainzSearchSerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        data = query.validated_data
        try:
            found = search_releases(
                data.get("artist", "").strip(),
                search_title(data.get("album", "")),
                catalog_number=data.get("catalog_number", "").strip(),
            )
        except MusicBrainzError as e:
            return Response({"detail": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        releases = [asdict(release) for release in found]
        return Response(ReleaseVariantSerializer(releases, many=True).data)

    @extend_schema(
        summary="Разобрать заново",
        description=(
            "Кандидат возвращается в «новый», разбор ставится в очередь. Нужен, когда "
            "папка изменилась после разбора или в словаре появился нужный исполнитель.\n\n"
            "Готового к проверке и с ошибкой разбора может разобрать заново любой с правом "
            "«Брать кандидата в работу». Кандидата в работе — только тот, кто его взял, "
            "и после разбора кандидат снова у него «в работе». Выбор по полям альбома, "
            "исполнитель и решение по похожему альбому сохраняются; свои значения полей "
            "трека — нет: треки собираются заново."
        ),
        request=None,
        responses={
            200: CandidateDetailSerializer,
            401: NO_TOKEN,
            403: _forbidden(
                "Кандидат в работе у anna — разобрать заново его может только тот, кто взял."
            ),
            404: NOT_FOUND,
            409: _conflict("Кандидат сейчас разбирается — дождитесь окончания разбора."),
        },
    )
    @action(detail=True, methods=["post"])
    def reparse(self, request: Request, pk: str) -> Response:
        """Отправляет кандидата на повторный разбор."""
        candidate = self.get_object()
        return self._transition(lambda user: workflow.reparse(candidate, user), candidate)

    @extend_schema(
        summary="Отклонить",
        description=(
            "Кандидат закрывается как «отклонён», с комментарием. Его папка в фоне "
            "переносится из Incoming в корзину, в `rejected/` под тем же путём (у "
            "многодисковых — все папки дисков; занятое имя — с датой и временем), — иначе "
            "следующее сканирование сделало бы её новым кандидатом. Куда перенесено — "
            "в поле `trash_path`, ошибка переноса — в журнале.\n\n"
            "Готового к проверке и с ошибкой разбора может отклонить любой с правом "
            "«Принимать и отклонять кандидатов»; кандидата в работе — только тот, кто его взял."
        ),
        request=RejectSerializer,
        responses={
            200: CandidateDetailSerializer,
            401: NO_TOKEN,
            403: _forbidden("Кандидат в работе у anna — отклонить его может только тот, кто взял."),
            404: NOT_FOUND,
            409: _conflict("Отклонить можно только открытого кандидата, а этот уже «Принят»."),
        },
    )
    @action(detail=True, methods=["post"])
    def reject(self, request: Request, pk: str) -> Response:
        """Отклоняет кандидата."""
        candidate = self.get_object()
        body = RejectSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        comment = body.validated_data.get("comment", "")
        return self._transition(lambda user: workflow.reject(candidate, user, comment), candidate)

    @extend_schema(
        summary="Подтвердить",
        description=(
            "Подтверждает кандидата. В теле — итоговый набор выбора в том же формате, что "
            "у «Сохранить выбор»; все части необязательны. Набор сохраняется первым и "
            "остаётся сохранённым, даже если подтвердить пока нельзя: правки не теряются.\n\n"
            "Затем проверяется сохранённый выбор: нет ошибок разбора; выбран исполнитель; "
            "у альбома и у каждого трека есть название — выбранный вариант или «как в "
            "файле», если в файле оно есть; если в коллекции есть похожий альбом — принято "
            "решение по нему, и оно выполнимо; образ с CUE можно нарезать без потерь — "
            "образы DSD и lossy-форматов (MP3, OGG, AAC, Opus) не принимаются, их нужно "
            "положить файлами по трекам. Чего не хватает — 400 со списком.\n\n"
            "После подтверждения кандидат переходит в «добавляется», и добавление "
            "в коллекцию идёт в фоне: бэкап исходной папки, нарезка образов, теги, перенос "
            "в коллекцию, записи в базе. Не получилось — всё откатывается, файлы возвращаются "
            "в Incoming, кандидат — в работу тому, кто его подтвердил, а причина остаётся "
            "предупреждением `adding_failed` в карточке и записью в журнале. "
            "Решение «отклонить» по похожему альбому отклоняет кандидата.\n\n"
            "Подтверждает только тот, кто взял кандидата; нужно право «Принимать "
            "и отклонять кандидатов», для «заменить» — ещё «Удаление»."
        ),
        request=SelectionSerializer,
        responses={
            200: CandidateDetailSerializer,
            400: OpenApiResponse(
                ACCEPT_PROBLEMS,
                description=(
                    "Подтверждать рано или ошибка в наборе. Ключи — только те, где что-то "
                    "не так: `parse_errors`, `artist`, `duplicate`, `image_format`, "
                    "`target_path` — списки сообщений; `fields` — поля без значения: "
                    "`field`, `track` (ID трека кандидата или null) и `message`; "
                    "`track_numbers` — треки без номера или с повторяющимся номером: "
                    "`track` и `message`. Ошибки самого набора — как у «Сохранить выбор»."
                ),
                examples=[
                    OpenApiExample(
                        "Не хватает выбора",
                        value={
                            "artist": [
                                "Выберите исполнителя: существующего из словаря или нового."
                            ],
                            "fields": [
                                {
                                    "field": "track_title",
                                    "track": 55,
                                    "message": "Трек 1-03: выберите название — в файле его нет.",
                                }
                            ],
                            "duplicate": [
                                "В коллекции уже есть похожий альбом — решите: положить "
                                "рядом, заменить, дополнить или отклонить."
                            ],
                        },
                    )
                ],
            ),
            401: NO_TOKEN,
            403: _forbidden(EDIT_FORBIDDEN),
            404: NOT_FOUND,
            409: _conflict(EDIT_CONFLICT),
        },
    )
    @action(detail=True, methods=["post"])
    def accept(self, request: Request, pk: str) -> Response:
        """Сохраняет итоговый набор и подтверждает кандидата."""
        candidate = self.get_object()

        def run(user: User) -> Candidate:
            workflow.ensure_editable(candidate, user)
            body = SelectionSerializer(data=request.data, context={"candidate": candidate})
            body.is_valid(raise_exception=True)
            # Набор сохраняется отдельно и первым: если проверка не прошла, правки не теряются.
            save_selection(candidate, user, body.selection())
            return workflow.accept(candidate, user)

        return self._transition(run, candidate)

    @extend_schema(
        summary="История кандидата",
        description=(
            "Записи журнала по кандидату, новые сверху: разбор, кто брал в работу, "
            "что менял, чем закончилось. Доступно всем, кто видит Входящие."
        ),
        responses={200: HISTORY_PAGE, 401: NO_TOKEN, 403: NO_VIEW_RIGHT, 404: NOT_FOUND},
    )
    @action(detail=True, methods=["get"])
    def history(self, request: Request, pk: str) -> Response:
        """Отдаёт записи журнала по кандидату."""
        candidate = self.get_object()
        entries = JournalEntry.objects.filter(
            content_type=ContentType.objects.get_for_model(Candidate), object_id=candidate.pk
        ).select_related("user", "content_type")
        # Свой пагинатор: у вьюсета он настроен на кандидатов, а здесь записи журнала.
        paginator = PageNumberPagination()
        page = paginator.paginate_queryset(entries, request, view=self) or []
        return paginator.get_paginated_response(JournalEntrySerializer(page, many=True).data)

    @extend_schema(
        summary="Обложка кандидата",
        description=(
            "Картинка варианта обложки из `covers` карточки: из папки альбома или из тегов "
            "трека, JPEG не больше 500 px по длинной стороне. Токен не нужен: ссылку берут "
            "из `preview_url` варианта. Подпись без срока и не привязана к пользователю; ссылка "
            "меняется вместе с файлом, поэтому браузер хранит картинку у себя "
            "(`Cache-Control: private, max-age=31536000`). У обложки из Cover Art Archive "
            "`preview_url` — его собственный адрес, сюда она не приходит."
        ),
        parameters=[
            picture_sign("`preview_url` варианта обложки"),
            OpenApiParameter(
                "cover_id",
                OpenApiTypes.INT,
                OpenApiParameter.PATH,
                description="ID варианта из `covers` карточки.",
            ),
        ],
        responses={
            (200, "image/jpeg"): OpenApiResponse(
                OpenApiTypes.BINARY, description="Уменьшенная картинка обложки."
            ),
            403: BAD_PICTURE_LINK,
            404: OpenApiResponse(
                description="Кандидата или варианта нет, файл пропал или картинка не читается."
            ),
        },
    )
    @action(
        detail=True,
        methods=["get"],
        url_path=r"covers/(?P<cover_id>[0-9]+)",
        authentication_classes=(),
        permission_classes=(AllowAny,),
    )
    def cover(self, request: Request, pk: str, cover_id: str) -> HttpResponse:
        """Отдаёт картинку варианта обложки, если подпись в ссылке верна."""
        check_picture_sign(request)
        candidate = self.get_object()
        cover = candidate.covers.filter(pk=cover_id).first()
        if cover is None:
            raise Http404
        image = preview_jpeg(cover)
        if image is None:
            raise Http404
        return cacheable(HttpResponse(image, content_type="image/jpeg"))

    @extend_schema(
        summary="Прослушать трек кандидата",
        description=(
            "Файл трека из Входящих для тега `<audio>`. Токен не нужен: ссылку берут из "
            "`audio_url` трека в карточке кандидата. Она действует 2 часа и открывает один "
            "трек тому, кто получил карточку. Если пользователя заблокировали или он потерял "
            "право смотреть Входящие, ссылка перестаёт работать — 403.\n\n"
            + audio_delivery("/protected-music/incoming/Artist%20-%20Album/01.flac")
            + "\n\nТрек из образа с CUE отдаётся всем файлом образа: где трек начинается и "
            "кончается, говорят `cue_start_ms` и `cue_end_ms` в карточке. Пока кандидат "
            "добавляется в коллекцию или уже закрыт, файлов во Входящих нет — 404."
        ),
        parameters=[
            SIGN,
            OpenApiParameter(
                "track_id",
                OpenApiTypes.INT,
                OpenApiParameter.PATH,
                description="ID трека из `tracks` карточки.",
            ),
        ],
        responses={
            (200, "audio/*"): OpenApiResponse(OpenApiTypes.BINARY, description="Файл трека."),
            403: BAD_LINK,
            404: OpenApiResponse(
                description=(
                    "Кандидата или трека нет, кандидат добавляется или закрыт, "
                    "либо файл пропал с диска."
                )
            ),
            415: NOT_PLAYABLE,
        },
    )
    @action(
        detail=True,
        methods=["get"],
        url_path=r"tracks/(?P<track_id>[0-9]+)/audio",
        authentication_classes=(),
        permission_classes=(AllowAny,),
    )
    def track_audio(self, request: Request, pk: str, track_id: str) -> HttpResponseBase:
        """Отдаёт файл трека кандидата, если подпись в ссылке верна."""
        check_sign(request, "candidate", track_id, "intake.view_candidatetrack")
        candidate = self.get_object()
        if candidate.status in (CandidateStatus.ADDING, *CLOSED_STATUSES):
            raise Http404
        track = candidate.tracks.filter(pk=track_id).first()
        if track is None:
            raise Http404
        file = Path(ServiceSettings.load().incoming_path) / track.path
        return audio_response(file, track.format)

    def _transition(
        self, transition: Callable[[User], Candidate], candidate: Candidate
    ) -> Response:
        """Выполняет переход и отвечает карточкой, а ошибку перехода — 409 или 403."""
        try:
            transition(cast(User, self.request.user))
        except workflow.TransitionError as e:
            return _refusal(e)
        # Заново из базы: карточке нужны подсчёты и связи из get_queryset.
        fresh = self.get_queryset().get(pk=candidate.pk)
        return Response(self.get_serializer(fresh).data)


def _refusal(error: workflow.TransitionError) -> Response:
    """Ошибка перехода как ответ: рано — 400, не тот статус — 409, нет доступа — 403."""
    if isinstance(error, workflow.NotReadyError):
        return Response(error.problems, status=status.HTTP_400_BAD_REQUEST)
    forbidden = isinstance(error, workflow.NotAllowedError)
    code = status.HTTP_403_FORBIDDEN if forbidden else status.HTTP_409_CONFLICT
    return Response({"detail": str(error)}, status=code)


def _scan_state() -> dict[str, Any]:
    started = last_scan_started()
    result = last_scan_result() or {}
    interval = ServiceSettings.load().scan_interval_minutes
    next_run = None
    if interval:
        # Расписание проверяется раз в минуту; без сканирований первое начнётся сразу.
        next_run = started + timedelta(minutes=interval) if started else timezone.now()
    return {
        "running": is_scan_running(),
        "started_at": started,
        "finished_at": result.get("finished_at"),
        "completed": result.get("completed"),
        "summary": result.get("summary"),
        "next_run_at": next_run,
    }
