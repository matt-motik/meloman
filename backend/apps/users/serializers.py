from typing import Any, override

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.users.models import User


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
            validate_password(attrs["new_password"], self.context["request"].user)
        except DjangoValidationError as error:
            raise serializers.ValidationError({"new_password": error.messages}) from error
        return attrs
