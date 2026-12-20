from typing import cast

from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
    inline_serializer,
)
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.audit.journal import record
from apps.audit.models import JournalAction
from apps.core.openapi import forbidden
from apps.core.permissions import ModelPermissions
from apps.reports.filters import ReportFilter
from apps.reports.models import Report, ReportStatus
from apps.reports.serializers import (
    ReportCreateSerializer,
    ReportResolveSerializer,
    ReportSerializer,
)
from apps.users.models import User

TAG = "Сообщения об ошибках"
NO_TOKEN = OpenApiResponse(description="Нет access-токена или он просрочен.")
MESSAGE = inline_serializer("ReportMessage", {"detail": serializers.CharField()})
NO_VIEW_RIGHT = forbidden("Нет права просматривать сообщения об ошибках.", MESSAGE)
NOT_FOUND = OpenApiResponse(description="Сообщения нет.")
FIELD_ERRORS = inline_serializer(
    "ReportErrors",
    {
        "non_field_errors": serializers.ListField(child=serializers.CharField(), required=False),
        "album": serializers.ListField(child=serializers.CharField(), required=False),
        "track": serializers.ListField(child=serializers.CharField(), required=False),
        "description": serializers.ListField(child=serializers.CharField(), required=False),
        "status": serializers.ListField(child=serializers.CharField(), required=False),
        "resolution": serializers.ListField(child=serializers.CharField(), required=False),
    },
)
STAGES = (
    "Этапы разбора: `created` (создано) → `in_progress` (в работе) → `fixed` (исправлено) "
    "или `rejected` (отклонено). Создать сообщение может любая роль. Брать в работу и "
    "закрывать — «Редактирование» и владелец; закрывает тот, кто взял."
)


def _conflict(example: str) -> OpenApiResponse:
    return OpenApiResponse(
        MESSAGE,
        description="Сообщение не на том этапе: его уже взяли или закрыли.",
        examples=[OpenApiExample("Не тот этап", value={"detail": example})],
    )


def _forbidden(example: str) -> OpenApiResponse:
    return OpenApiResponse(
        MESSAGE,
        description="Нет права разбирать сообщения или сообщение в работе у другого человека.",
        examples=[OpenApiExample("Нет доступа", value={"detail": example})],
    )


@extend_schema_view(
    list=extend_schema(
        summary="Сообщения об ошибках",
        description=(
            "Все сообщения об ошибках в альбомах и треках, новые сверху. "
            "Фильтры: `status` (можно несколько), `album` (сообщения об альбоме и о его "
            "треках), `author`; поиск — по описанию. Доступно всем ролям.\n\n" + STAGES
        ),
        responses={200: ReportSerializer(many=True), 401: NO_TOKEN, 403: NO_VIEW_RIGHT},
    ),
    retrieve=extend_schema(
        summary="Карточка сообщения",
        description=(
            "Одно сообщение: альбом или трек, о котором оно, автор, описание, этап, кто взял "
            "в работу и итог, если сообщение закрыто. Доступно всем ролям."
        ),
        responses={200: ReportSerializer, 401: NO_TOKEN, 403: NO_VIEW_RIGHT, 404: NOT_FOUND},
    ),
)
@extend_schema(tags=[TAG])
class ReportViewSet(viewsets.ReadOnlyModelViewSet[Report]):
    queryset = Report.objects.select_related(
        "album__artist", "track", "author", "taken_by", "resolved_by"
    )
    serializer_class = ReportSerializer
    permission_classes = (ModelPermissions,)
    action_permissions = {
        "take": ("reports.handle_report",),
        "resolve": ("reports.handle_report",),
    }
    filterset_class = ReportFilter
    search_fields = ("description",)
    ordering_fields = ("created_at",)
    ordering = ("-created_at", "-id")

    @extend_schema(
        summary="Сообщить об ошибке",
        description=(
            "Сообщение об ошибке в альбоме или в треке — что-то одно. Альбом и трек "
            "из корзины указать нельзя. Автор — вы, этап — «создано». Нужна любая роль. "
            "В журнал идёт запись о новом сообщении."
        ),
        request=ReportCreateSerializer,
        examples=[
            OpenApiExample(
                "Об альбоме", request_only=True, value={"album": 12, "description": "Год 1966"}
            ),
            OpenApiExample(
                "О треке",
                request_only=True,
                value={"track": 140, "description": "В названии опечатка: Yestarday"},
            ),
        ],
        responses={
            201: ReportSerializer,
            400: OpenApiResponse(
                FIELD_ERRORS,
                description="Не указан альбом или трек, указаны оба, их нет в коллекции, "
                "описание пустое.",
                examples=[
                    OpenApiExample(
                        "Оба сразу",
                        value={"non_field_errors": ["Укажите альбом или трек — что-то одно."]},
                    ),
                    OpenApiExample(
                        "Альбома нет", value={"album": ["Такого альбома в коллекции нет."]}
                    ),
                    OpenApiExample("Трека нет", value={"track": ["Такого трека в коллекции нет."]}),
                    OpenApiExample(
                        "Пустое описание", value={"description": ["Это поле не может быть пустым."]}
                    ),
                ],
            ),
            401: NO_TOKEN,
            403: forbidden("Нет права сообщать об ошибках.", MESSAGE),
        },
    )
    def create(self, request: Request) -> Response:
        """Создаёт сообщение от имени текущего пользователя."""
        body = ReportCreateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        with transaction.atomic():
            created = body.save(author=request.user)
            record(
                JournalAction.CREATE,
                user=request.user,
                target=created,
                message=f"Сообщение об ошибке: «{created.track or created.album}».",
            )
        return Response(
            ReportSerializer(self._reload(created)).data, status=status.HTTP_201_CREATED
        )

    @extend_schema(
        summary="Взять в работу",
        description=(
            "Сообщение переходит из «создано» в «в работе» и закрепляется за вами: "
            "закрыть его сможете только вы. Нужно право «Разбирать сообщения об ошибках» "
            "(роль «Редактирование»). Если двое берут одно сообщение одновременно, "
            "успевает первый, второй получает 409."
        ),
        request=None,
        responses={
            200: ReportSerializer,
            401: NO_TOKEN,
            403: forbidden("Нет права разбирать сообщения об ошибках.", MESSAGE),
            404: NOT_FOUND,
            409: _conflict("Сообщение уже в работе у anna."),
        },
    )
    @action(detail=True, methods=["post"])
    def take(self, request: Request, pk: str) -> Response:
        """Берёт сообщение в работу."""
        report = self.get_object()
        now = timezone.now()
        # Условие в UPDATE закрывает гонку: из двух одновременных запросов строку
        # обновит только первый.
        taken = Report.objects.filter(pk=report.pk, status=ReportStatus.CREATED).update(
            status=ReportStatus.IN_PROGRESS, taken_by=request.user, taken_at=now, updated_at=now
        )
        if not taken:
            return _conflict_response(self._reload(report))
        report = self._reload(report)
        record(
            JournalAction.UPDATE,
            user=request.user,
            target=report,
            message="Сообщение взято в работу.",
        )
        return Response(ReportSerializer(report).data)

    @extend_schema(
        summary="Закрыть сообщение",
        description=(
            "Сообщение из «в работе» закрывается как исправленное (`fixed`) или отклонённое "
            "(`rejected`); итог обязателен. Закрыть может только тот, кто взял сообщение "
            "в работу. Правка самого альбома или трека — отдельное действие: сообщение "
            "с ней не связано. Нужно право «Разбирать сообщения об ошибках» "
            "(роль «Редактирование»). В журнал идёт запись с итогом."
        ),
        request=ReportResolveSerializer,
        examples=[
            OpenApiExample(
                "Исправлено",
                request_only=True,
                value={"status": "fixed", "resolution": "Год исправлен на 1965."},
            ),
            OpenApiExample(
                "Отклонено",
                request_only=True,
                value={"status": "rejected", "resolution": "Год верный: это первое издание."},
            ),
        ],
        responses={
            200: ReportSerializer,
            400: OpenApiResponse(
                FIELD_ERRORS,
                description="Итог пустой или статус не `fixed` и не `rejected`.",
                examples=[
                    OpenApiExample("Нет итога", value={"resolution": ["Обязательное поле."]})
                ],
            ),
            401: NO_TOKEN,
            403: _forbidden("Сообщение в работе у anna — закрыть его может только тот, кто взял."),
            404: NOT_FOUND,
            409: _conflict("Сообщение ещё не взято в работу."),
        },
    )
    @action(detail=True, methods=["post"])
    def resolve(self, request: Request, pk: str) -> Response:
        """Закрывает сообщение: исправлено или отклонено."""
        report = self.get_object()
        body = ReportResolveSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        user = cast(User, request.user)
        if report.status != ReportStatus.IN_PROGRESS:
            return _conflict_response(report)
        if report.taken_by_id != user.pk:
            return Response(
                {
                    "detail": f"Сообщение в работе у {report.taken_by} — "
                    "закрыть его может только тот, кто взял."
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        outcome = body.validated_data["status"]
        resolution = body.validated_data["resolution"]
        now = timezone.now()
        resolved = Report.objects.filter(
            pk=report.pk, status=ReportStatus.IN_PROGRESS, taken_by=user
        ).update(
            status=outcome, resolution=resolution, resolved_by=user, resolved_at=now, updated_at=now
        )
        report = self._reload(report)
        if not resolved:
            return _conflict_response(report)
        record(
            JournalAction.UPDATE,
            user=user,
            target=report,
            message=f"Сообщение закрыто: {report.get_status_display().lower()}. {resolution}",
            details={"status": outcome, "resolution": resolution},
        )
        return Response(ReportSerializer(report).data)

    def _reload(self, report: Report) -> Report:
        """Сообщение заново из базы, вместе со связями для ответа."""
        return self.get_queryset().get(pk=report.pk)


def _conflict_response(report: Report) -> Response:
    """409: сообщение не на том этапе; в тексте сказано, что с ним сейчас."""
    if report.status == ReportStatus.CREATED:
        detail = "Сообщение ещё не взято в работу."
    elif report.status == ReportStatus.IN_PROGRESS:
        # У сообщения в работе исполнитель есть всегда: так требует ограничение в базе.
        detail = f"Сообщение уже в работе у {report.taken_by}."
    else:
        detail = "Сообщение уже закрыто."
    return Response({"detail": detail}, status=status.HTTP_409_CONFLICT)
