from typing import Any, cast, override

from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import generics, serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.audit.journal import record
from apps.audit.models import JournalAction
from apps.core.models import ServiceSettings
from apps.core.permissions import ModelPermissions
from apps.core.serializers import ServiceSettingsSerializer

NO_TOKEN = OpenApiResponse(description="Нет access-токена или он просрочен.")
OWNER_ONLY = OpenApiResponse(description="Настройки доступны только владельцу.")


@extend_schema(tags=["Настройки"])
class ServiceSettingsView(generics.RetrieveUpdateAPIView[ServiceSettings]):
    # Строка настроек одна и существует всегда, поэтому адрес без ID.
    queryset = ServiceSettings.objects.all()
    serializer_class = ServiceSettingsSerializer
    permission_classes = (ModelPermissions,)
    http_method_names = ("get", "patch", "options", "head")

    @override
    def get_object(self) -> ServiceSettings:
        settings = ServiceSettings.load()
        self.check_object_permissions(self.request, settings)
        return settings

    @extend_schema(
        summary="Настройки сервиса",
        description=(
            "Пути к папкам, шаблон папок, стиль регистра, адрес LMS, расписание, "
            "запись обложки в файлы. "
            "В `folders` — есть ли каждая папка на диске и можно ли в неё писать."
        ),
        responses={200: ServiceSettingsSerializer, 401: NO_TOKEN, 403: OWNER_ONLY},
    )
    @override
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        summary="Изменить настройки",
        description=(
            "Меняет переданные поля, изменения действуют сразу, без перезапуска. "
            "Пути — абсолютные и разные. В шаблоне папок допустимы {artist}, {album}, "
            "{year}, {edition}, {quality}, {genre}, {disc}, {track}, {title}; "
            "номер с нулём — {track:02}. "
            "Подстановка без значения пропадает вместе со скобками вокруг неё, а диски "
            "многодисковых альбомов ложатся в подпапки CD1, CD2, если в шаблоне нет {disc}. "
            "Отсутствующая папка не мешает сохранению — смотрите `folders` в ответе. "
            "Запись обложки в файлы (`embed_cover`) касается только альбомов, "
            "добавленных после изменения."
        ),
        responses={
            200: ServiceSettingsSerializer,
            400: OpenApiResponse(description="Неверный путь, шаблон или адрес LMS."),
            401: NO_TOKEN,
            403: OWNER_ONLY,
        },
    )
    @override
    def patch(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().patch(request, *args, **kwargs)

    @override
    def perform_update(self, serializer: serializers.BaseSerializer[ServiceSettings]) -> None:
        settings = cast(ServiceSettings, serializer.instance)
        before = {field: getattr(settings, field) for field in serializer.validated_data}
        serializer.save(updated_by=self.request.user)
        changed = [field for field, value in before.items() if getattr(settings, field) != value]
        if changed:
            record(
                JournalAction.UPDATE,
                user=self.request.user,
                target=settings,
                message="Изменены настройки сервиса",
                details={
                    "before": {field: before[field] for field in changed},
                    "after": {field: getattr(settings, field) for field in changed},
                },
            )
