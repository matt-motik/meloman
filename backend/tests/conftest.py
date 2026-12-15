import pytest
from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from rest_framework.test import APIClient

from apps.users.models import User
from apps.users.roles import Role
from tests.factories import UserFactory


@pytest.fixture(autouse=True)
def fast_password_hasher(settings):
    # Настоящий хешер намеренно медленный, в тестах он только тратит время.
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture(autouse=True)
def clear_cache():
    # Кэш живёт в памяти процесса и пережил бы тест вместе с откатом базы.
    cache.clear()


@pytest.fixture
def api_client() -> APIClient:
    return APIClient()


@pytest.fixture
def make_user(db):
    """Пользователь с ролями и дополнительными правами: `make_user(Role.OWNER)`."""

    def make(*roles: Role, permissions: tuple[str, ...] = (), **fields) -> User:
        user = UserFactory.create(**fields)
        user.groups.set(Group.objects.filter(name__in=roles))
        for code in permissions:
            app_label, codename = code.split(".")
            user.user_permissions.add(
                Permission.objects.get(content_type__app_label=app_label, codename=codename)
            )
        # Права кэшируются в объекте пользователя, поэтому берём его заново.
        return User.objects.get(pk=user.pk)

    return make


@pytest.fixture
def client_for():
    """Клиент API от имени пользователя, без получения токена."""

    def make(user: User) -> APIClient:
        client = APIClient()
        client.force_authenticate(user)
        return client

    return make
