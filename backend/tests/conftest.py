import json
from pathlib import Path

import pytest
import respx
from django.conf import settings
from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from rest_framework.test import APIClient

from apps.integrations import musicbrainz as musicbrainz_client
from apps.users.models import User
from apps.users.roles import Role
from config.celery import app as celery_app
from tests.factories import UserFactory

MUSICBRAINZ_URL = "https://musicbrainz.test/ws/2/"
COVERART_URL = "https://coverart.test/"
MUSICBRAINZ_FIXTURES = Path(__file__).parent / "fixtures" / "musicbrainz"
LOCAL_CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

# Задачи в тестах выполняются сразу, без брокера: Redis тестам не нужен,
# а ошибка внутри задачи видна в самом тесте.
celery_app.conf.task_always_eager = True
celery_app.conf.task_eager_propagates = True


def pytest_configure():
    # Кэш в памяти — ещё до создания тестовой базы: её миграции тоже трогают кэш,
    # а Redis в CI нет.
    settings.CACHES = LOCAL_CACHES


@pytest.fixture(autouse=True)
def fast_password_hasher(settings):
    # Настоящий хешер намеренно медленный, для тестов это не нужно.
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture(autouse=True)
def local_cache():
    # Кэш очищается перед каждым тестом, так как откат базы его не затрагивает.
    cache.clear()


@pytest.fixture(autouse=True)
def musicbrainz_off(settings):
    # Тесты не обращаются к сети. MusicBrainz включается только там, где нужен, вместе
    # с подменой ответов (фикстура `musicbrainz` в tests/integrations).
    settings.MUSICBRAINZ_ENABLED = False


@pytest.fixture(autouse=True)
def audio_from_django(settings):
    # Файлы для прослушивания отдаёт Django, даже если в окружении разработчика
    # задана папка для Nginx. В тестах с Nginx она задаётся отдельно.
    settings.AUDIO_ACCEL_ROOT = ""


def musicbrainz_json(name: str) -> dict:
    """Ответ MusicBrainz из tests/fixtures/musicbrainz: настоящий, сокращённый до нужных полей."""
    data: dict = json.loads((MUSICBRAINZ_FIXTURES / f"{name}.json").read_text())
    return data


def coverart_json(release_id: str, *, front: bool = True) -> dict:
    """Ответ Cover Art Archive: задняя сторона и, если `front`, лицевая. Адреса — по http."""
    base = f"http://coverartarchive.org/release/{release_id}"

    def image(number: int, kind: str) -> dict:
        return {
            "types": [kind],
            "front": kind == "Front",
            "back": kind == "Back",
            "image": f"{base}/{number}.jpg",
            "thumbnails": {size: f"{base}/{number}-{size}.jpg" for size in ("250", "500", "1200")},
        }

    images = [image(2, "Back")]
    if front:
        images.append(image(1, "Front"))
    return {"images": images, "release": f"https://musicbrainz.org/release/{release_id}"}


@pytest.fixture
def mb_sleep(mocker):
    """Подмена паузы клиента: ожидание очереди «проходит» мгновенно."""

    def sleep(_seconds):
        cache.delete(musicbrainz_client.TURN_KEY)

    return mocker.patch.object(musicbrainz_client, "sleep", side_effect=sleep)


@pytest.fixture
def coverart(settings):
    """Cover Art Archive: ответы подменяются, `coverart.get("release/<MBID>/").respond(...)`.

    Сам по себе MusicBrainz не включает, а без него архив и не спрашивают. Запрос, для
    которого ответ не задан, падает — в сеть тесты не ходят.
    """
    settings.COVERART_URL = COVERART_URL
    with respx.mock(base_url=COVERART_URL, assert_all_called=False) as router:
        yield router


@pytest.fixture
def musicbrainz(settings, mb_sleep, coverart):
    """MusicBrainz включён, ответы подменяются: `musicbrainz.get("release/").respond(...)`.

    Запрос, для которого ответ не задан, падает — в сеть тесты не ходят. Исключение —
    Cover Art Archive: пока тест не задал ответ через `coverart`, у издания обложки нет.
    """
    settings.MUSICBRAINZ_ENABLED = True
    settings.MUSICBRAINZ_URL = MUSICBRAINZ_URL
    # Запасной ответ запускается последним: ответы теста из `coverart` проверяются раньше.
    with (
        respx.mock(base_url=MUSICBRAINZ_URL, assert_all_called=False) as router,
        respx.mock(base_url=COVERART_URL, assert_all_called=False) as no_covers,
    ):
        no_covers.get(path__startswith="/release/").respond(404)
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
        # Права кэшируются в объекте пользователя, поэтому он загружается заново.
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
