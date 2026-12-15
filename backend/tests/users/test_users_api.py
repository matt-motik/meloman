import pytest
from rest_framework import status
from rest_framework.test import APIClient

from apps.audit.models import JournalAction, JournalEntry
from apps.users.models import User
from apps.users.roles import ROLE_PERMISSIONS, Role
from tests.factories import DEFAULT_PASSWORD

pytestmark = pytest.mark.django_db

USERS = "/api/v1/users/"
STRONG_PASSWORD = "Long-new-pass-42"


def user_url(user: User, action: str = "") -> str:
    return f"{USERS}{user.pk}/{action}"


def refresh_works(username: str, password: str = DEFAULT_PASSWORD) -> bool:
    client = APIClient()
    tokens = client.post(
        "/api/v1/auth/token/", {"username": username, "password": password}, format="json"
    )
    if tokens.status_code != status.HTTP_200_OK:
        return False
    refresh = client.post(
        "/api/v1/auth/token/refresh/", {"refresh": tokens.json()["refresh"]}, format="json"
    )
    return refresh.status_code == status.HTTP_200_OK


@pytest.fixture
def owner(make_user):
    return make_user(Role.OWNER, username="owner", is_staff=True)


@pytest.fixture
def admin_api(client_for, owner):
    return client_for(owner)


class TestAccess:
    @pytest.mark.parametrize("role", [Role.LISTENER, Role.INTAKE, Role.EDITOR, Role.DELETION])
    def test_only_owner_manages_users(self, make_user, client_for, role):
        client = client_for(make_user(role))

        assert client.get(USERS).status_code == status.HTTP_403_FORBIDDEN
        assert client.get("/api/v1/roles/").status_code == status.HTTP_403_FORBIDDEN

    def test_extra_permission_gives_access(self, make_user, client_for):
        user = make_user(Role.LISTENER, permissions=("users.manage_users",))

        assert client_for(user).get(USERS).status_code == status.HTTP_200_OK

    def test_users_cannot_be_deleted_or_replaced(self, admin_api, make_user):
        user = make_user(Role.LISTENER)

        assert admin_api.delete(user_url(user)).status_code == status.HTTP_405_METHOD_NOT_ALLOWED
        assert admin_api.put(user_url(user), {}).status_code == status.HTTP_405_METHOD_NOT_ALLOWED


class TestList:
    def test_filter_by_role_and_search(self, admin_api, make_user):
        make_user(Role.LISTENER, username="anna", first_name="Анна")
        make_user(Role.EDITOR, username="boris")

        by_role = admin_api.get(USERS, {"role": Role.EDITOR}).json()["results"]
        by_name = admin_api.get(USERS, {"search": "Анна"}).json()["results"]

        assert [user["username"] for user in by_role] == ["boris"]
        assert [user["username"] for user in by_name] == ["anna"]

    def test_filter_blocked(self, admin_api, make_user):
        make_user(Role.LISTENER, username="blocked", is_active=False)

        results = admin_api.get(USERS, {"is_active": "false"}).json()["results"]

        assert [user["username"] for user in results] == ["blocked"]

    def test_user_with_two_roles_listed_once(self, admin_api, make_user):
        make_user(Role.INTAKE, Role.EDITOR, username="both")

        results = admin_api.get(USERS, {"search": "both"}).json()["results"]

        assert len(results) == 1
        assert results[0]["roles"] == ["Пополнение", "Редактирование"]


class TestCreate:
    def test_create_user_who_can_login(self, admin_api, owner):
        response = admin_api.post(
            USERS,
            {
                "username": "anna",
                "first_name": "Анна",
                "password": STRONG_PASSWORD,
                "roles": [Role.LISTENER, Role.INTAKE],
                "extra_permissions": ["catalog.trash_album"],
            },
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert "password" not in response.json()
        user = User.objects.get(username="anna")
        assert user.has_perm("intake.take_candidate")
        assert user.has_perm("catalog.trash_album")
        assert not user.is_staff
        assert refresh_works("anna", STRONG_PASSWORD)
        entry = JournalEntry.objects.get(action=JournalAction.CREATE)
        assert entry.user == owner
        assert entry.details["after"]["extra_permissions"] == ["catalog.trash_album"]

    def test_owner_role_gives_admin_access(self, admin_api):
        admin_api.post(
            USERS,
            {"username": "boss", "password": STRONG_PASSWORD, "roles": [Role.OWNER]},
            format="json",
        )

        assert User.objects.get(username="boss").is_staff

    @pytest.mark.parametrize(
        ("data", "field"),
        [
            ({"username": "x", "roles": []}, "password"),
            ({"username": "x", "password": "123", "roles": []}, "password"),
            ({"username": "x", "password": STRONG_PASSWORD, "roles": ["Царь"]}, "roles"),
            (
                {
                    "username": "x",
                    "password": STRONG_PASSWORD,
                    "roles": [],
                    "extra_permissions": ["sessions.view_session"],
                },
                "extra_permissions",
            ),
        ],
    )
    def test_invalid_data_rejected(self, admin_api, data, field):
        response = admin_api.post(USERS, data, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert field in response.json()

    def test_username_taken(self, admin_api, owner):
        response = admin_api.post(
            USERS, {"username": "owner", "password": STRONG_PASSWORD, "roles": []}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST


class TestUpdate:
    def test_change_roles_and_journal(self, admin_api, make_user):
        user = make_user(Role.LISTENER, username="anna")

        response = admin_api.patch(
            user_url(user), {"roles": [Role.EDITOR], "username": "renamed"}, format="json"
        )

        assert response.status_code == status.HTTP_200_OK
        user.refresh_from_db()
        assert user.username == "anna"
        assert user.has_perm("catalog.change_album")
        details = JournalEntry.objects.get(action=JournalAction.UPDATE).details
        assert details["before"]["roles"] == ["Слушатель"]
        assert details["after"]["roles"] == ["Редактирование"]

    def test_password_cannot_be_set_through_update(self, admin_api, make_user):
        user = make_user(Role.LISTENER, username="anna")

        admin_api.patch(user_url(user), {"password": STRONG_PASSWORD}, format="json")

        assert refresh_works("anna")

    def test_owner_role_toggles_admin_access(self, admin_api, make_user):
        user = make_user(Role.LISTENER)

        admin_api.patch(user_url(user), {"roles": [Role.OWNER]}, format="json")
        user.refresh_from_db()
        assert user.is_staff

        admin_api.patch(user_url(user), {"roles": [Role.LISTENER]}, format="json")
        user.refresh_from_db()
        assert not user.is_staff

    def test_superuser_keeps_admin_access(self, admin_api, make_user):
        user = make_user(Role.OWNER, is_superuser=True, is_staff=True)

        admin_api.patch(user_url(user), {"roles": []}, format="json")
        user.refresh_from_db()

        assert user.is_staff

    def test_last_owner_keeps_role(self, admin_api, owner):
        response = admin_api.patch(user_url(owner), {"roles": [Role.LISTENER]}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "roles" in response.json()

    def test_owner_role_can_move_to_another_owner(self, admin_api, make_user, owner):
        make_user(Role.OWNER)

        response = admin_api.patch(user_url(owner), {"roles": [Role.LISTENER]}, format="json")

        assert response.status_code == status.HTTP_200_OK


class TestBlock:
    def test_block_revokes_sessions(self, admin_api, make_user):
        user = make_user(Role.LISTENER, username="anna")
        client = APIClient()
        tokens = client.post(
            "/api/v1/auth/token/", {"username": "anna", "password": DEFAULT_PASSWORD}
        ).json()

        response = admin_api.post(user_url(user, "block/"))

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["is_active"] is False
        refresh = client.post("/api/v1/auth/token/refresh/", {"refresh": tokens["refresh"]})
        assert refresh.status_code == status.HTTP_401_UNAUTHORIZED
        assert JournalEntry.objects.filter(message="Заблокирован", object_id=user.pk).exists()

    def test_unblock(self, admin_api, make_user):
        user = make_user(Role.LISTENER, username="anna", is_active=False)

        response = admin_api.post(user_url(user, "unblock/"))

        assert response.json()["is_active"] is True
        assert refresh_works("anna")

    def test_cannot_block_self(self, admin_api, owner):
        response = admin_api.post(user_url(owner, "block/"))

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_cannot_block_last_owner(self, make_user, client_for, owner):
        superuser = make_user(is_superuser=True)

        response = client_for(superuser).post(user_url(owner, "block/"))

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        owner.refresh_from_db()
        assert owner.is_active


class TestSetPassword:
    def test_owner_sets_password_and_closes_sessions(self, admin_api, make_user):
        user = make_user(Role.LISTENER, username="anna")

        response = admin_api.post(
            user_url(user, "password/"), {"password": STRONG_PASSWORD}, format="json"
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not refresh_works("anna")
        assert refresh_works("anna", STRONG_PASSWORD)

    def test_weak_password_rejected(self, admin_api, make_user):
        user = make_user(Role.LISTENER)

        response = admin_api.post(user_url(user, "password/"), {"password": "123"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST


class TestRolesAndPermissions:
    def test_roles_in_order_with_permissions(self, admin_api):
        roles = admin_api.get("/api/v1/roles/").json()

        assert [role["name"] for role in roles] == list(Role)
        assert set(roles[0]["permissions"]) == ROLE_PERMISSIONS[Role.LISTENER]

    def test_grantable_permissions_only_from_project(self, admin_api):
        codes = {item["code"] for item in admin_api.get("/api/v1/permissions/").json()}

        assert "catalog.trash_album" in codes
        assert not any(code.startswith(("sessions.", "auth.", "contenttypes.")) for code in codes)
