import pytest
from django.contrib.auth.models import AnonymousUser
from rest_framework import status
from rest_framework.exceptions import NotAuthenticated
from rest_framework.request import Request
from rest_framework.test import APIClient, APIRequestFactory

from apps.audit.models import JournalAction, JournalEntry
from apps.users.roles import Role
from apps.users.views import current_user
from tests.factories import DEFAULT_PASSWORD

pytestmark = pytest.mark.django_db

LOGIN = "/api/v1/auth/token/"
REFRESH = "/api/v1/auth/token/refresh/"
LOGOUT = "/api/v1/auth/logout/"
ME = "/api/v1/users/me/"
PASSWORD = "/api/v1/users/me/password/"


def login(client: APIClient, username: str, password: str = DEFAULT_PASSWORD):
    return client.post(LOGIN, {"username": username, "password": password}, format="json")


def bearer(access: str) -> APIClient:
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    return client


@pytest.fixture
def user(make_user):
    return make_user(Role.LISTENER, username="anna", first_name="Анна")


@pytest.fixture
def tokens(api_client, user):
    return login(api_client, "anna").json()


class TestLogin:
    def test_login_returns_tokens_and_is_journaled(self, api_client, user):
        response = login(api_client, "anna")

        assert response.status_code == status.HTTP_200_OK
        assert set(response.json()) == {"access", "refresh"}
        entry = JournalEntry.objects.get(action=JournalAction.LOGIN)
        assert entry.user == user
        assert entry.details["address"] == "127.0.0.1"
        user.refresh_from_db()
        assert user.last_login is not None

    def test_wrong_password_is_journaled_without_password(self, api_client, user):
        response = login(api_client, "anna", "wrong-password")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        entry = JournalEntry.objects.get(action=JournalAction.LOGIN_FAILED)
        assert entry.user is None
        assert entry.details == {"username": "anna", "address": "127.0.0.1"}
        assert "wrong-password" not in str(entry.details) + entry.message

    def test_address_from_nginx_header(self, api_client, user):
        api_client.post(
            LOGIN,
            {"username": "anna", "password": DEFAULT_PASSWORD},
            format="json",
            HTTP_X_FORWARDED_FOR="192.168.1.20",
        )

        entry = JournalEntry.objects.get(action=JournalAction.LOGIN)
        assert entry.details["address"] == "192.168.1.20"

    def test_blocked_user_cannot_login(self, api_client, user):
        user.is_active = False
        user.save()

        assert login(api_client, "anna").status_code == status.HTTP_401_UNAUTHORIZED

    def test_missing_fields_rejected_without_journal(self, api_client):
        response = api_client.post(LOGIN, {}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not JournalEntry.objects.exists()

    def test_too_many_attempts(self, api_client, user):
        for _ in range(10):
            login(api_client, "anna", "wrong-password")

        assert login(api_client, "anna").status_code == status.HTTP_429_TOO_MANY_REQUESTS


class TestTokens:
    def test_access_token_opens_api(self, tokens):
        response = bearer(tokens["access"]).get(ME)

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["username"] == "anna"

    def test_refresh_rotates_and_old_refresh_dies(self, api_client, tokens):
        first = api_client.post(REFRESH, {"refresh": tokens["refresh"]}, format="json")
        second = api_client.post(REFRESH, {"refresh": tokens["refresh"]}, format="json")

        assert first.status_code == status.HTTP_200_OK
        assert set(first.json()) == {"access", "refresh"}
        assert first.json()["refresh"] != tokens["refresh"]
        assert second.status_code == status.HTTP_401_UNAUTHORIZED

    def test_blocked_user_loses_access_at_once(self, api_client, user, tokens):
        user.is_active = False
        user.save()

        assert bearer(tokens["access"]).get(ME).status_code == status.HTTP_401_UNAUTHORIZED
        refresh = api_client.post(REFRESH, {"refresh": tokens["refresh"]}, format="json")
        assert refresh.status_code == status.HTTP_401_UNAUTHORIZED


class TestLogout:
    def test_logout_revokes_refresh(self, api_client, tokens):
        response = bearer(tokens["access"]).post(
            LOGOUT, {"refresh": tokens["refresh"]}, format="json"
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT
        refresh = api_client.post(REFRESH, {"refresh": tokens["refresh"]}, format="json")
        assert refresh.status_code == status.HTTP_401_UNAUTHORIZED

    def test_logout_needs_access_token(self, api_client, tokens):
        response = api_client.post(LOGOUT, {"refresh": tokens["refresh"]}, format="json")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_cannot_revoke_someone_elses_token(self, api_client, make_user, tokens):
        make_user(username="boris")
        boris = login(api_client, "boris").json()

        response = bearer(boris["access"]).post(
            LOGOUT, {"refresh": tokens["refresh"]}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_garbage_token_rejected(self, tokens):
        response = bearer(tokens["access"]).post(LOGOUT, {"refresh": "garbage"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST


class TestProfile:
    def test_profile_shows_roles_and_permissions(self, client_for, user):
        data = client_for(user).get(ME).json()

        assert data["roles"] == ["Слушатель"]
        assert "catalog.view_album" in data["permissions"]
        assert "catalog.change_album" not in data["permissions"]

    def test_update_names_and_journal(self, client_for, user):
        response = client_for(user).patch(
            ME, {"last_name": "Иванова", "username": "hacker"}, format="json"
        )

        assert response.status_code == status.HTTP_200_OK
        user.refresh_from_db()
        assert user.last_name == "Иванова"
        assert user.username == "anna"
        entry = JournalEntry.objects.get(action=JournalAction.UPDATE)
        assert entry.details == {"before": {"last_name": ""}, "after": {"last_name": "Иванова"}}

    def test_put_not_allowed(self, client_for, user):
        response = client_for(user).put(ME, {"first_name": "x"}, format="json")

        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED


class TestPasswordChange:
    def test_wrong_old_password(self, client_for, user):
        response = client_for(user).post(
            PASSWORD, {"old_password": "nope", "new_password": "Long-new-pass-42"}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "old_password" in response.json()

    def test_weak_new_password(self, client_for, user):
        response = client_for(user).post(
            PASSWORD, {"old_password": DEFAULT_PASSWORD, "new_password": "123"}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "new_password" in response.json()

    def test_change_closes_other_sessions_and_gives_new_tokens(self, api_client, user, tokens):
        other_device = login(api_client, "anna").json()

        response = bearer(tokens["access"]).post(
            PASSWORD,
            {"old_password": DEFAULT_PASSWORD, "new_password": "Long-new-pass-42"},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK
        new_refresh = response.json()["refresh"]
        for old in (tokens["refresh"], other_device["refresh"]):
            reuse = api_client.post(REFRESH, {"refresh": old}, format="json")
            assert reuse.status_code == status.HTTP_401_UNAUTHORIZED
        renewed = api_client.post(REFRESH, {"refresh": new_refresh}, format="json")
        assert renewed.status_code == status.HTTP_200_OK
        assert login(api_client, "anna", "Long-new-pass-42").status_code == status.HTTP_200_OK
        assert JournalEntry.objects.filter(message="Сменён пароль").exists()


def test_current_user_rejects_anonymous():
    request = Request(APIRequestFactory().get("/"))
    request.user = AnonymousUser()

    with pytest.raises(NotAuthenticated):
        current_user(request)
