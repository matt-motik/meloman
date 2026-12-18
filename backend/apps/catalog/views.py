from drf_spectacular.utils import OpenApiExample, OpenApiResponse, extend_schema
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.catalog.genres import known_genres
from apps.core.permissions import HasPermissions

TAG = "Медиатека"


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
