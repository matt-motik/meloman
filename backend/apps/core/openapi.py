"""Общие части описания API: ответ с текстом, ошибки по полям, 403 и ссылки без токена."""

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    OpenApiResponse,
    inline_serializer,
)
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


def audio_delivery(example: str) -> str:
    """Абзац описания прослушивания: кто отдаёт файл, Nginx или Django."""
    return (
        "В Docker ответ пустой, а файл с перемоткой (`Range`) отдаёт Nginx по заголовку, "
        f"например `X-Accel-Redirect: {example}`. Без Docker файл отдаёт сам Django — "
        "целиком и без перемотки."
    )


SIGN = OpenApiParameter(
    "sign",
    OpenApiTypes.STR,
    OpenApiParameter.QUERY,
    required=True,
    description="Подпись из `audio_url` карточки трека; в готовой ссылке она уже есть.",
)
BAD_LINK = OpenApiResponse(
    MESSAGE,
    description=(
        "Подписи нет, она неверна или просрочена, ссылка выдана на другой трек, пользователя "
        "заблокировали или у него больше нет права слушать."
    ),
    examples=[
        OpenApiExample(
            "Ссылка не годится",
            value={"detail": "Ссылка неверна или устарела — откройте карточку трека заново."},
        )
    ],
)
NOT_PLAYABLE = OpenApiResponse(
    MESSAGE,
    description="Браузер этот формат не играет; у такого трека `audio_url` пустой.",
    examples=[OpenApiExample("Не играет", value={"detail": "Формат DSF браузер не играет."})],
)


def picture_sign(source: str) -> OpenApiParameter:
    """Параметр `sign` ссылки на картинку; `source` — где в карточке лежит готовая ссылка."""
    return OpenApiParameter(
        "sign",
        OpenApiTypes.STR,
        OpenApiParameter.QUERY,
        required=True,
        description=f"Подпись из {source}; в готовой ссылке она уже есть.",
    )


BAD_PICTURE_LINK = OpenApiResponse(
    MESSAGE,
    description="Подписи нет, она испорчена или выдана на другую картинку.",
    examples=[
        OpenApiExample(
            "Ссылка не годится",
            value={"detail": "Ссылка неверна — откройте карточку заново."},
        )
    ],
)
