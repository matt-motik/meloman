from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_view
from rest_framework import viewsets

from apps.audit.filters import JournalFilter
from apps.audit.models import JournalEntry
from apps.audit.serializers import JournalEntrySerializer
from apps.core.permissions import ModelPermissions

NO_TOKEN = OpenApiResponse(description="Нет access-токена или он просрочен.")
NO_RIGHT = OpenApiResponse(description="Нет права на просмотр журнала.")


@extend_schema_view(
    list=extend_schema(
        summary="Журнал действий",
        description=(
            "Все действия пользователей и фоновых задач, новые сверху. "
            "Фильтры по пользователю, действию, периоду и объекту; поиск по описанию, "
            "имени объекта и логину. Доступен всем ролям."
        ),
        responses={200: JournalEntrySerializer(many=True), 401: NO_TOKEN, 403: NO_RIGHT},
    ),
    retrieve=extend_schema(
        summary="Запись журнала",
        responses={200: JournalEntrySerializer, 401: NO_TOKEN, 403: NO_RIGHT},
    ),
)
@extend_schema(tags=["Журнал"])
class JournalViewSet(viewsets.ReadOnlyModelViewSet[JournalEntry]):
    queryset = JournalEntry.objects.select_related("user", "content_type")
    serializer_class = JournalEntrySerializer
    permission_classes = (ModelPermissions,)
    filterset_class = JournalFilter
    search_fields = ("message", "object_repr", "user__username")
    ordering_fields = ("created_at",)
