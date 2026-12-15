from typing import Any, cast, override

from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import generics, serializers, status
from rest_framework.exceptions import AuthenticationFailed, NotAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from apps.audit.journal import record
from apps.audit.models import JournalAction
from apps.users.models import User
from apps.users.serializers import (
    LogoutSerializer,
    PasswordChangeSerializer,
    ProfileSerializer,
    TokenPairSerializer,
)
from apps.users.tokens import issue_tokens, revoke_all_tokens

AUTH_TAG = "Авторизация"
PROFILE_TAG = "Профиль"
NO_TOKEN = OpenApiResponse(description="Нет access-токена или он просрочен.")


def current_user(request: Request) -> User:
    """Вошедший пользователь. Вью с `IsAuthenticated` сюда анонима не пустят."""
    if not isinstance(request.user, User):
        raise NotAuthenticated
    return request.user


def client_address(request: Request) -> str:
    """Адрес клиента для журнала. За Nginx будет браться из заголовка (блок 8)."""
    return str(request.META.get("REMOTE_ADDR", ""))


@extend_schema(
    tags=[AUTH_TAG],
    summary="Вход",
    description=(
        "Выдаёт пару токенов по логину и паролю. Доступен без авторизации. "
        "Не больше 10 попыток в минуту с одного адреса, затем 429. "
        "Успешный и неудачный вход пишутся в журнал."
    ),
    responses={
        200: TokenPairSerializer,
        400: OpenApiResponse(description="Не передан логин или пароль."),
        401: OpenApiResponse(
            description="Неверный логин или пароль, учётная запись заблокирована."
        ),
        429: OpenApiResponse(description="Слишком много попыток."),
    },
)
class LoginView(TokenObtainPairView):
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "login"

    @override
    def post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = TokenObtainPairSerializer(
            data=request.data, context=self.get_serializer_context()
        )
        try:
            serializer.is_valid(raise_exception=True)
        except AuthenticationFailed:
            username = request.data.get("username", "") if isinstance(request.data, dict) else ""
            record(
                JournalAction.LOGIN_FAILED,
                message=f"Неудачная попытка входа под логином «{username}»",
                details={"username": str(username), "address": client_address(request)},
            )
            raise
        # После успешной проверки сериализатор всегда хранит найденного пользователя.
        user = cast(User, serializer.user)
        record(
            JournalAction.LOGIN,
            user=user,
            target=user,
            message="Вход в сервис",
            details={"address": client_address(request)},
        )
        return Response(serializer.validated_data, status=status.HTTP_200_OK)


@extend_schema(
    tags=[AUTH_TAG],
    summary="Обновление токенов",
    description=(
        "Выдаёт новый access и новый refresh. Переданный refresh после этого отозван: "
        "второй раз им воспользоваться нельзя. Доступен без access-токена."
    ),
    responses={
        200: TokenPairSerializer,
        401: OpenApiResponse(
            description="Refresh просрочен, отозван или пользователь заблокирован."
        ),
    },
)
class RefreshView(TokenRefreshView):
    pass


@extend_schema(
    tags=[AUTH_TAG],
    summary="Выход",
    description="Отзывает refresh-токен текущего устройства. Доступно вошедшему пользователю.",
    request=LogoutSerializer,
    responses={
        204: OpenApiResponse(description="Токен отозван."),
        400: OpenApiResponse(description="Токен недействителен или принадлежит другому."),
        401: NO_TOKEN,
    },
)
class LogoutView(APIView):
    def post(self, request: Request) -> Response:
        """Отзывает переданный refresh-токен."""
        serializer = LogoutSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.validated_data["refresh"].blacklist()
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(tags=[PROFILE_TAG])
class ProfileView(generics.RetrieveUpdateAPIView[User]):
    serializer_class = ProfileSerializer
    http_method_names = ("get", "patch", "options", "head")

    @override
    def get_object(self) -> User:
        return current_user(self.request)

    @extend_schema(
        summary="Мой профиль",
        description="Данные вошедшего пользователя, его роли и итоговый список прав.",
        responses={200: ProfileSerializer, 401: NO_TOKEN},
    )
    @override
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        summary="Изменить профиль",
        description="Меняет имя, фамилию и email. Логин и роли меняет только владелец.",
        responses={
            200: ProfileSerializer,
            400: OpenApiResponse(description="Неверный email."),
            401: NO_TOKEN,
        },
    )
    @override
    def patch(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().patch(request, *args, **kwargs)

    @override
    def perform_update(self, serializer: serializers.BaseSerializer[User]) -> None:
        user = self.get_object()
        changes = serializer.validated_data
        before = {field: getattr(user, field) for field in changes}
        serializer.save()
        record(
            JournalAction.UPDATE,
            user=user,
            target=user,
            message="Изменён профиль",
            details={"before": before, "after": changes},
        )


@extend_schema(
    tags=[PROFILE_TAG],
    summary="Сменить пароль",
    description=(
        "Меняет пароль вошедшего пользователя. Сессии на других устройствах закрываются, "
        "в ответе — новая пара токенов для текущего устройства."
    ),
    request=PasswordChangeSerializer,
    responses={
        200: TokenPairSerializer,
        400: OpenApiResponse(description="Неверный текущий пароль или слабый новый."),
        401: NO_TOKEN,
    },
)
class PasswordChangeView(APIView):
    def post(self, request: Request) -> Response:
        """Меняет пароль и перевыпускает токены."""
        user = current_user(request)
        serializer = PasswordChangeSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user.set_password(serializer.validated_data["new_password"])
        user.save(update_fields=["password"])
        revoke_all_tokens(user)
        record(JournalAction.UPDATE, user=user, target=user, message="Сменён пароль")
        return Response(issue_tokens(user))
