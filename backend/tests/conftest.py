import pytest
from django.core.cache import cache
from rest_framework.test import APIClient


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
