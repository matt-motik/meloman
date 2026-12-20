from typing import Any, cast, override

from django.contrib.auth.models import Group, Permission
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import QuerySet
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.relations import PKOnlyObject
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.users.models import User
from apps.users.roles import GRANTABLE_APPS, Role
from apps.users.services import is_last_active_owner, is_owner


def check_password_strength(password: str, user: User | None = None) -> None:
    """Проверяет пароль валидаторами Django и отдаёт ошибки в виде, понятном DRF."""
    try:
        validate_password(password, user)
    except DjangoValidationError as error:
        raise serializers.ValidationError(error.messages) from error


class TokenPairSerializer(serializers.Serializer[None]):
    """Ответ на вход и смену пароля — только для схемы API."""

    access = serializers.CharField(help_text="Токен доступа, живёт 15 минут.")
    refresh = serializers.CharField(help_text="Токен обновления, живёт 30 дней.")


class LogoutSerializer(serializers.Serializer[None]):
    """Выход: какой refresh-токен отозвать."""

    refresh = serializers.CharField(help_text="Refresh-токен текущего устройства.")

    def validate_refresh(self, value: str) -> RefreshToken:
        """Проверяет, что токен действующий и принадлежит вошедшему пользователю."""
        try:
            token = RefreshToken(value)  # type: ignore[arg-type]
        except TokenError as error:
            raise serializers.ValidationError("Токен недействителен или уже отозван.") from error
        if str(token["user_id"]) != str(self.context["request"].user.pk):
            raise serializers.ValidationError("Это токен другого пользователя.")
        return token


class ProfileSerializer(serializers.ModelSerializer[User]):
    """Профиль вошедшего пользователя."""

    roles = serializers.SerializerMethodField(help_text="Названия ролей пользователя.")
    permissions = serializers.SerializerMethodField(
        help_text="Все права с учётом ролей: по ним фронтенд показывает и прячет действия."
    )

    class Meta:
        model = User
        fields = (
            "id",
            "username",
            "first_name",
            "last_name",
            "email",
            "roles",
            "permissions",
            "is_staff",
            "last_login",
        )
        read_only_fields = ("id", "username", "is_staff", "last_login")

    def get_roles(self, user: User) -> list[str]:
        """Названия групп-ролей."""
        return sorted(group.name for group in user.groups.all())

    def get_permissions(self, user: User) -> list[str]:
        """Права роли и дополнительные права вместе."""
        return sorted(user.get_all_permissions())


class PasswordChangeSerializer(serializers.Serializer[None]):
    """Смена своего пароля."""

    old_password = serializers.CharField(write_only=True, style={"input_type": "password"})
    new_password = serializers.CharField(write_only=True, style={"input_type": "password"})

    def validate_old_password(self, value: str) -> str:
        """Старый пароль должен подходить."""
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("Неверный текущий пароль.")
        return value

    @override
    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        try:
            check_password_strength(attrs["new_password"], self.context["request"].user)
        except serializers.ValidationError as error:
            raise serializers.ValidationError({"new_password": error.detail}) from error
        return attrs


def grantable_permissions() -> QuerySet[Permission]:
    """Права, которые можно выдать пользователю дополнительно."""
    return Permission.objects.filter(content_type__app_label__in=GRANTABLE_APPS).select_related(
        "content_type"
    )


def permission_code(permission: Permission) -> str:
    """Право в записи `приложение.код`, как в `user.has_perm()`."""
    return f"{permission.content_type.app_label}.{permission.codename}"


@extend_schema_field(OpenApiTypes.STR)
class PermissionCodeField(serializers.RelatedField[Permission, str, str]):
    """Право в API — строка `catalog.trash_album`, а не номер записи."""

    @override
    def to_representation(self, value: Permission | PKOnlyObject) -> str:
        # Поле всегда списком (many=True), а список DRF отдаёт полными объектами.
        return permission_code(cast(Permission, value))

    @override
    def to_internal_value(self, data: str) -> Permission:
        app_label, _, codename = str(data).partition(".")
        queryset = cast("QuerySet[Permission]", self.get_queryset())
        try:
            return queryset.get(content_type__app_label=app_label, codename=codename)
        except Permission.DoesNotExist as error:
            raise serializers.ValidationError(f"Право «{data}» нельзя выдать.") from error


class UserSerializer(serializers.ModelSerializer[User]):
    """Пользователь глазами владельца: роли, дополнительные права, блокировка."""

    roles = serializers.SlugRelatedField(
        source="groups",
        many=True,
        slug_field="name",
        queryset=Group.objects.filter(name__in=list(Role)),
        help_text="Названия ролей: Слушатель, Пополнение, Редактирование, Удаление, Владелец.",
    )
    extra_permissions = PermissionCodeField(
        source="user_permissions",
        many=True,
        required=False,
        queryset=grantable_permissions(),
        help_text="Права сверх ролей, например catalog.trash_album.",
    )
    password = serializers.CharField(
        write_only=True,
        required=False,
        style={"input_type": "password"},
        help_text="Только при создании. Потом — отдельным методом.",
    )

    class Meta:
        model = User
        fields = (
            "id",
            "username",
            "first_name",
            "last_name",
            "email",
            "roles",
            "extra_permissions",
            "password",
            "is_active",
            "is_staff",
            "last_login",
            "date_joined",
        )
        read_only_fields = ("id", "is_active", "is_staff", "last_login", "date_joined")

    @override
    def get_fields(self) -> dict[str, serializers.Field[Any, Any, Any, Any]]:
        fields = super().get_fields()
        if self.instance is not None:
            # Логин и пароль задаются при создании; потом пароль меняется отдельным методом.
            fields["username"].read_only = True
            fields.pop("password")
        return fields

    def validate_password(self, value: str) -> str:
        """Пароль нового пользователя проверяется теми же правилами, что и при смене."""
        check_password_strength(value)
        return value

    @override
    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if self.instance is None and not attrs.get("password"):
            raise serializers.ValidationError({"password": "Задайте пароль нового пользователя."})
        if isinstance(self.instance, User) and "groups" in attrs:
            removes_owner = all(group.name != Role.OWNER for group in attrs["groups"])
            if removes_owner and is_last_active_owner(self.instance):
                raise serializers.ValidationError(
                    {"roles": "Это последний владелец: снимите роль после назначения другого."}
                )
        return attrs

    @override
    def create(self, validated_data: dict[str, Any]) -> User:
        password = validated_data.pop("password")
        user = super().create(validated_data)
        user.set_password(password)
        user.is_staff = is_owner(user)
        user.save(update_fields=["password", "is_staff"])
        return user


class RoleSerializer(serializers.ModelSerializer[Group]):
    """Роль и её права."""

    permissions = PermissionCodeField(
        many=True, read_only=True, help_text="Права роли, например catalog.view_album."
    )

    class Meta:
        model = Group
        fields = ("name", "permissions")


class PermissionSerializer(serializers.ModelSerializer[Permission]):
    """Право, которое можно выдать дополнительно."""

    code = serializers.SerializerMethodField(help_text="Запись для API: catalog.trash_album.")

    class Meta:
        model = Permission
        fields = ("code", "name")

    def get_code(self, permission: Permission) -> str:
        """Право в записи `приложение.код`."""
        return permission_code(permission)


class SetPasswordSerializer(serializers.Serializer[None]):
    """Новый пароль, который задаёт владелец."""

    password = serializers.CharField(write_only=True, style={"input_type": "password"})

    def validate_password(self, value: str) -> str:
        """Пароль проверяется теми же правилами, что и при смене."""
        check_password_strength(value, self.context.get("user"))
        return value
