import json
from pathlib import Path

import pytest
import respx
from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from rest_framework.test import APIClient

from apps.integrations import musicbrainz as musicbrainz_client
from apps.users.models import User
from apps.users.roles import Role
from config.celery import app as celery_app
from tests.factories import UserFactory

MUSICBRAINZ_URL = "https://musicbrainz.test/ws/2/"
MUSICBRAINZ_FIXTURES = Path(__file__).parent / "fixtures" / "musicbrainz"

# Задачи в тестах выполняются сразу, без брокера: Redis тестам не нужен,
# а ошибка внутри задачи видна в самом тесте.
celery_app.conf.task_always_eager = True
celery_app.conf.task_eager_propagates = True


@pytest.fixture(autouse=True)
def fast_password_hasher(settings):
    # Настоящий хешер намеренно медленный, в тестах он только тратит время.
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture(autouse=True)
def local_cache(settings):
    # Тестам не нужен Redis: кэш в памяти процесса. Чистим его перед каждым
    # тестом — иначе он пережил бы тест вместе с откатом базы.
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()


@pytest.fixture(autouse=True)
def musicbrainz_off(settings):
    # Тесты не ходят в сеть. Кому нужен MusicBrainz, включает его сам — вместе
    # с подменой ответов (фикстура `musicbrainz` в tests/integrations).
    settings.MUSICBRAINZ_ENABLED = False


def musicbrainz_json(name: str) -> dict:
    """Ответ MusicBrainz из tests/fixtures/musicbrainz: настоящий, сокращённый до нужных полей."""
    data: dict = json.loads((MUSICBRAINZ_FIXTURES / f"{name}.json").read_text())
    return data


@pytest.fixture
def mb_sleep(mocker):
    """Подмена паузы клиента: ожидание очереди «проходит» мгновенно."""

    def sleep(_seconds):
        cache.delete(musicbrainz_client.TURN_KEY)

    return mocker.patch.object(musicbrainz_client, "sleep", side_effect=sleep)


@pytest.fixture
def musicbrainz(settings, mb_sleep):
    """MusicBrainz включён, ответы подменяются: `musicbrainz.get("release/").respond(...)`.

    Запрос, для которого ответ не задан, падает — в сеть тесты не ходят.
    """
    settings.MUSICBRAINZ_ENABLED = True
    settings.MUSICBRAINZ_URL = MUSICBRAINZ_URL
    with respx.mock(base_url=MUSICBRAINZ_URL, assert_all_called=False) as router:
        yield router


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
