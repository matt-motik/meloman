"""Общие части описания API: ответ с текстом, ошибки по полям и стандартный 403."""

from drf_spectacular.utils import OpenApiExample, OpenApiResponse, inline_serializer
from rest_framework import serializers

MESSAGE = inline_serializer("Message", {"detail": serializers.CharField()})
FORBIDDEN_EXAMPLE = OpenApiExample(
    "Нет доступа", value={"detail": "У вас недостаточно прав для выполнения данного действия."}
)


def forbidden(description: str, schema: serializers.Serializer[None] = MESSAGE) -> OpenApiResponse:
    """403 без права: DRF отвечает стандартным текстом, а описание говорит, какого права нет."""
    return OpenApiResponse(schema, description=description, examples=[FORBIDDEN_EXAMPLE])


def field_errors(name: str, *fields: str) -> serializers.Serializer[None]:
    """Ошибки проверки: ключ — поле, значение — список сообщений."""
    return inline_serializer(
        name,
        {
            field: serializers.ListField(child=serializers.CharField(), required=False)
            for field in fields
        },
    )
