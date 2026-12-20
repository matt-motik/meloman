from typing import Any, cast, override

from django.contrib.auth.models import Group, Permission
from django.db.models import Case, IntegerField, QuerySet, Value, When
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
)
from rest_framework import generics, mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import AuthenticationFailed, NotAuthenticated, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from apps.audit.journal import record
from apps.audit.models import JournalAction
from apps.core.openapi import field_errors, forbidden
from apps.core.permissions import HasPermissions
from apps.users.filters import UserFilter
from apps.users.models import User
from apps.users.roles import Role
from apps.users.serializers import (
    LogoutSerializer,
    PasswordChangeSerializer,
    PermissionSerializer,
    ProfileSerializer,
    RoleSerializer,
    SetPasswordSerializer,
    TokenPairSerializer,
    UserSerializer,
    grantable_permissions,
)
from apps.users.services import is_last_active_owner, snapshot, sync_staff_flag
from apps.users.tokens import issue_tokens, revoke_all_tokens

AUTH_TAG = "Авторизация"
PROFILE_TAG = "Профиль"
USERS_TAG = "Пользователи"
NO_TOKEN = OpenApiResponse(description="Нет access-токена или он просрочен.")
OWNER_ONLY = forbidden("Нет права «Управлять пользователями».")
LOGIN_ERRORS = field_errors("LoginErrors", "username", "password")
LOGOUT_ERRORS = field_errors("LogoutErrors", "refresh")
PROFILE_ERRORS = field_errors("ProfileErrors", "first_name", "last_name", "email")
PASSWORD_CHANGE_ERRORS = field_errors("PasswordChangeErrors", "old_password", "new_password")
USER_ERRORS = field_errors(
    "UserErrors",
    "username",
    "first_name",
    "last_name",
    "email",
    "roles",
    "extra_permissions",
    "password",
)
SET_PASSWORD_ERRORS = field_errors("SetPasswordErrors", "password")
# Ошибки блокировки DRF отдаёт списком сообщений, без ключей.
BLOCK_ERRORS = {"type": "array", "items": {"type": "string"}}
WEAK_PASSWORD = [
    "Введённый пароль слишком короткий. Он должен состоять из как минимум 8 символов.",
    "Введённый пароль слишком широко распространён.",
    "Введённый пароль состоит только из цифр.",
]


def current_user(request: Request) -> User:
    """Вошедший пользователь. Вью с `IsAuthenticated` сюда анонима не пустят."""
    if not isinstance(request.user, User):
        raise NotAuthenticated
    return request.user


def client_address(request: Request) -> str:
    """Адрес клиента для журнала.

    В Docker до Gunicorn добираются только через Nginx, а он записывает адрес
    клиента в `X-Forwarded-For` поверх присланного. Без Nginx заголовка нет,
    и берётся адрес соединения.
    """
    meta = request.META
    return str(meta.get("HTTP_X_FORWARDED_FOR") or meta.get("REMOTE_ADDR", ""))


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
        400: OpenApiResponse(
            LOGIN_ERRORS,
            description="Не передан логин или пароль.",
            examples=[
                OpenApiExample(
                    "Пустой запрос",
                    value={"username": ["Обязательное поле."], "password": ["Обязательное поле."]},
                )
            ],
        ),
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
        400: OpenApiResponse(
            LOGOUT_ERRORS,
            description="Токен недействителен или принадлежит другому.",
            examples=[
                OpenApiExample(
                    "Токен недействителен",
                    value={"refresh": ["Токен недействителен или уже отозван."]},
                ),
                OpenApiExample(
                    "Чужой токен", value={"refresh": ["Это токен другого пользователя."]}
                ),
            ],
        ),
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
            400: OpenApiResponse(
                PROFILE_ERRORS,
                description="Неверный email.",
                examples=[
                    OpenApiExample(
                        "Неверный email",
                        value={"email": ["Введите правильный адрес электронной почты."]},
                    )
                ],
            ),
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
        400: OpenApiResponse(
            PASSWORD_CHANGE_ERRORS,
            description="Неверный текущий пароль или слабый новый.",
            examples=[
                OpenApiExample(
                    "Неверный текущий пароль",
                    value={"old_password": ["Неверный текущий пароль."]},
                ),
                OpenApiExample("Слабый новый пароль", value={"new_password": WEAK_PASSWORD}),
            ],
        ),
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


@extend_schema_view(
    list=extend_schema(
        summary="Пользователи",
        description="Список с поиском по логину, имени и email, фильтры по роли и активности.",
        responses={200: UserSerializer(many=True), 401: NO_TOKEN, 403: OWNER_ONLY},
    ),
    retrieve=extend_schema(
        summary="Пользователь",
        description=(
            "Один пользователь: роли, дополнительные права, блокировка, последний вход. "
            "Нужно право «Управлять пользователями» (роль «Владелец»)."
        ),
        responses={200: UserSerializer, 401: NO_TOKEN, 403: OWNER_ONLY},
    ),
    create=extend_schema(
        summary="Создать пользователя",
        description=(
            "Открытой регистрации нет: учётные записи создаёт владелец. "
            "Роль «Владелец» даёт и вход в Django Admin."
        ),
        responses={
            201: UserSerializer,
            400: OpenApiResponse(
                USER_ERRORS,
                description="Занятый логин, слабый пароль, неизвестная роль.",
                examples=[
                    OpenApiExample(
                        "Логин занят",
                        value={"username": ["Пользователь с таким именем уже существует."]},
                    ),
                    OpenApiExample("Слабый пароль", value={"password": WEAK_PASSWORD}),
                    OpenApiExample(
                        "Неизвестная роль", value={"roles": ["Объект с name=Админ не существует."]}
                    ),
                ],
            ),
            401: NO_TOKEN,
            403: OWNER_ONLY,
        },
    ),
    partial_update=extend_schema(
        summary="Изменить пользователя",
        description=(
            "Имя, email, роли и дополнительные права. Логин не меняется. "
            "С последнего активного владельца роль «Владелец» не снять."
        ),
        responses={
            200: UserSerializer,
            400: OpenApiResponse(
                USER_ERRORS,
                description="Неверные данные или последний владелец.",
                examples=[
                    OpenApiExample(
                        "Последний владелец",
                        value={
                            "roles": [
                                "Это последний владелец: снимите роль после назначения другого."
                            ]
                        },
                    ),
                    OpenApiExample(
                        "Неверный email",
                        value={"email": ["Введите правильный адрес электронной почты."]},
                    ),
                ],
            ),
            401: NO_TOKEN,
            403: OWNER_ONLY,
        },
    ),
)
@extend_schema(tags=[USERS_TAG])
class UserViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet[User],
):
    # Удаления нет: на пользователя ссылаются журнал, альбомы и сообщения.
    serializer_class = UserSerializer
    permission_classes = (HasPermissions,)
    required_permissions = ("users.manage_users",)
    filterset_class = UserFilter
    search_fields = ("username", "first_name", "last_name", "email")
    ordering_fields = ("username", "last_login", "date_joined")
    http_method_names = ("get", "post", "patch", "options", "head")
    lookup_value_regex = r"\d+"

    @override
    def get_queryset(self) -> QuerySet[User]:
        return (
            User.objects.prefetch_related("groups", "user_permissions__content_type")
            .order_by("username")
            .distinct()
        )

    @override
    def perform_create(self, serializer: serializers.BaseSerializer[User]) -> None:
        user = serializer.save()
        record(
            JournalAction.CREATE,
            user=self.request.user,
            target=user,
            message="Создан пользователь",
            details={"after": snapshot(user)},
        )

    @override
    def perform_update(self, serializer: serializers.BaseSerializer[User]) -> None:
        before = snapshot(cast(User, serializer.instance))
        user = serializer.save()
        sync_staff_flag(user)
        record(
            JournalAction.UPDATE,
            user=self.request.user,
            target=user,
            message="Изменён пользователь",
            details={"before": before, "after": snapshot(user)},
        )

    @extend_schema(
        summary="Заблокировать",
        description=(
            "Пользователь больше не входит, его токены отзываются, текущие запросы "
            "перестают проходить сразу. Себя и последнего владельца заблокировать нельзя."
        ),
        request=None,
        responses={
            200: UserSerializer,
            400: OpenApiResponse(
                BLOCK_ERRORS,
                description="Попытка заблокировать себя или последнего владельца.",
                examples=[
                    OpenApiExample("Себя", value=["Нельзя заблокировать самого себя."]),
                    OpenApiExample(
                        "Последний владелец", value=["Это последний активный владелец."]
                    ),
                ],
            ),
            401: NO_TOKEN,
            403: OWNER_ONLY,
        },
    )
    @action(detail=True, methods=["post"])
    def block(self, request: Request, pk: str) -> Response:
        """Блокирует пользователя."""
        user = self.get_object()
        if user.pk == request.user.pk:
            raise ValidationError("Нельзя заблокировать самого себя.")
        if is_last_active_owner(user):
            raise ValidationError("Это последний активный владелец.")
        user.is_active = False
        user.save(update_fields=["is_active"])
        revoke_all_tokens(user)
        record(JournalAction.UPDATE, user=request.user, target=user, message="Заблокирован")
        return Response(self.get_serializer(user).data)

    @extend_schema(
        summary="Разблокировать",
        request=None,
        responses={200: UserSerializer, 401: NO_TOKEN, 403: OWNER_ONLY},
    )
    @action(detail=True, methods=["post"])
    def unblock(self, request: Request, pk: str) -> Response:
        """Снимает блокировку."""
        user = self.get_object()
        user.is_active = True
        user.save(update_fields=["is_active"])
        record(JournalAction.UPDATE, user=request.user, target=user, message="Разблокирован")
        return Response(self.get_serializer(user).data)

    @extend_schema(
        summary="Задать пароль",
        description="Владелец задаёт новый пароль, например если пользователь его забыл. "
        "Все сессии пользователя закрываются.",
        request=SetPasswordSerializer,
        responses={
            204: OpenApiResponse(description="Пароль задан."),
            400: OpenApiResponse(
                SET_PASSWORD_ERRORS,
                description="Слабый пароль.",
                examples=[OpenApiExample("Слабый пароль", value={"password": WEAK_PASSWORD})],
            ),
            401: NO_TOKEN,
            403: OWNER_ONLY,
        },
    )
    @action(detail=True, methods=["post"], url_path="password")
    def set_password(self, request: Request, pk: str) -> Response:
        """Задаёт пароль пользователю."""
        user = self.get_object()
        serializer = SetPasswordSerializer(data=request.data, context={"user": user})
        serializer.is_valid(raise_exception=True)
        user.set_password(serializer.validated_data["password"])
        user.save(update_fields=["password"])
        revoke_all_tokens(user)
        record(
            JournalAction.UPDATE, user=request.user, target=user, message="Пароль задан владельцем"
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(
    tags=[USERS_TAG],
    summary="Роли",
    description="Пять ролей из ТЗ и права каждой. Права ролей складываются.",
    responses={200: RoleSerializer(many=True), 401: NO_TOKEN, 403: OWNER_ONLY},
)
class RoleListView(generics.ListAPIView[Group]):
    serializer_class = RoleSerializer
    permission_classes = (HasPermissions,)
    required_permissions = ("users.manage_users",)
    pagination_class = None
    filter_backends = ()

    @override
    def get_queryset(self) -> QuerySet[Group]:
        # Роли в порядке из ТЗ: от слушателя к владельцу.
        order = Case(
            *(When(name=role, then=Value(index)) for index, role in enumerate(Role)),
            output_field=IntegerField(),
        )
        return (
            Group.objects.filter(name__in=list(Role))
            .prefetch_related("permissions__content_type")
            .order_by(order)
        )


@extend_schema(
    tags=[USERS_TAG],
    summary="Права для выдачи",
    description="Права моделей проекта, которые можно выдать пользователю сверх ролей.",
    responses={200: PermissionSerializer(many=True), 401: NO_TOKEN, 403: OWNER_ONLY},
)
class PermissionListView(generics.ListAPIView[Permission]):
    serializer_class = PermissionSerializer
    permission_classes = (HasPermissions,)
    required_permissions = ("users.manage_users",)
    pagination_class = None
    filter_backends = ()

    @override
    def get_queryset(self) -> QuerySet[Permission]:
        return grantable_permissions().order_by("content_type__app_label", "codename")
