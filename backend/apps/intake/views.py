from datetime import timedelta
from typing import Any, override

from django.db.models import Count, Prefetch, QuerySet
from django.utils import timezone
from drf_spectacular.utils import (
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
    inline_serializer,
)
from rest_framework import serializers, status, viewsets
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.models import ServiceSettings
from apps.core.permissions import HasPermissions, ModelPermissions
from apps.intake.filters import CandidateFilter
from apps.intake.incoming import AUDIO_EXTENSIONS
from apps.intake.issues import ISSUE_DESCRIPTIONS
from apps.intake.models import Candidate, CandidateTrack
from apps.intake.serializers import (
    CandidateDetailSerializer,
    CandidateSerializer,
    ScanStateSerializer,
)
from apps.intake.tasks import is_scan_running, last_scan_result, last_scan_started, scan_incoming

TAG = "Входящие"
NO_TOKEN = OpenApiResponse(description="Нет access-токена или он просрочен.")
NO_VIEW_RIGHT = OpenApiResponse(description="Нет права просматривать Входящие.")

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

MESSAGE = inline_serializer("Message", {"detail": serializers.CharField()})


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
            403: OpenApiResponse(description="Нет права запускать сканирование."),
            409: OpenApiResponse(MESSAGE, description="Сканирование уже идёт."),
        },
    )
    def post(self, request: Request) -> Response:
        """Ставит сканирование в очередь, если оно ещё не идёт."""
        # Второй запуск задача и так пропустит, а здесь человек сразу видит, почему.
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
            "Файлы, варианты каждого поля из всех источников, ошибки разбора, издания "
            "из MusicBrainz, похожие исполнители словаря и альбомы этого исполнителя "
            "в коллекции. Варианты полей трека лежат внутри трека.\n\n"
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
    filterset_class = CandidateFilter
    search_fields = ("detected_artist", "detected_album", "path")
    ordering_fields = ("confidence", "created_at", "updated_at")
    ordering = ("created_at",)

    @override
    def get_queryset(self) -> QuerySet[Candidate]:
        queryset = Candidate.objects.select_related("taken_by").annotate(
            track_count=Count("tracks")
        )
        if self.action == "retrieve":
            tracks = CandidateTrack.objects.prefetch_related("proposals")
            queryset = queryset.prefetch_related(Prefetch("tracks", queryset=tracks), "proposals")
        return queryset

    @override
    def get_serializer_class(self) -> type[serializers.BaseSerializer[Candidate]]:
        if self.action == "retrieve":
            return CandidateDetailSerializer
        return CandidateSerializer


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
