import pytest
from rest_framework import status

from apps.audit.models import JournalAction, JournalEntry
from apps.core.models import CaseStyle, ServiceSettings
from apps.users.roles import Role

pytestmark = pytest.mark.django_db

SETTINGS = "/api/v1/settings/"


@pytest.fixture
def owner(make_user):
    return make_user(Role.OWNER, username="owner")


@pytest.fixture
def owner_api(client_for, owner):
    return client_for(owner)


@pytest.fixture
def folders(tmp_path):
    """Четыре настоящие папки во временном каталоге."""
    paths = {name: tmp_path / name for name in ("incoming", "collection", "trash", "backup")}
    for path in paths.values():
        path.mkdir()
    return paths


@pytest.mark.parametrize("role", [Role.LISTENER, Role.INTAKE, Role.EDITOR, Role.DELETION])
def test_only_owner_sees_settings(make_user, client_for, role):
    client = client_for(make_user(role))

    assert client.get(SETTINGS).status_code == status.HTTP_403_FORBIDDEN
    assert client.patch(SETTINGS, {}).status_code == status.HTTP_403_FORBIDDEN


def test_owner_reads_defaults(owner_api):
    data = owner_api.get(SETTINGS).json()

    assert data["incoming_path"] == "/music/incoming"
    assert data["case_style"] == "title"
    assert data["updated_by"] is None


def test_put_and_delete_not_allowed(make_user, client_for):
    # У суперпользователя есть любые права, поэтому ответ показывает именно отсутствие метода.
    api = client_for(make_user(is_superuser=True))

    assert api.put(SETTINGS, {}).status_code == status.HTTP_405_METHOD_NOT_ALLOWED
    assert api.delete(SETTINGS).status_code == status.HTTP_405_METHOD_NOT_ALLOWED


def test_change_applies_without_restart(owner_api):
    ServiceSettings.load()

    response = owner_api.patch(
        SETTINGS, {"case_style": "sentence", "lms_url": "http://nas.local:9000"}, format="json"
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["updated_by"] == "owner"
    fresh = ServiceSettings.load()
    assert fresh.case_style == CaseStyle.SENTENCE
    assert fresh.lms_url == "http://nas.local:9000"


def test_embed_cover_is_off_until_owner_turns_it_on(owner_api):
    assert owner_api.get(SETTINGS).json()["embed_cover"] is False

    response = owner_api.patch(SETTINGS, {"embed_cover": True}, format="json")

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["embed_cover"] is True
    assert ServiceSettings.load().embed_cover is True
    entry = JournalEntry.objects.get(action=JournalAction.UPDATE)
    assert entry.details == {"before": {"embed_cover": False}, "after": {"embed_cover": True}}


def test_quality_accepted_in_folder_template(owner_api):
    template = "{artist}/{album} [{quality}]/{track:02} - {title}"

    response = owner_api.patch(SETTINGS, {"folder_template": template}, format="json")

    assert response.status_code == status.HTTP_200_OK
    assert ServiceSettings.load().folder_template == template


def test_journal_keeps_only_changed_fields(owner_api, owner):
    owner_api.patch(SETTINGS, {"settle_minutes": 10, "case_style": "title"}, format="json")

    entry = JournalEntry.objects.get(action=JournalAction.UPDATE)
    assert entry.user == owner
    assert entry.details == {"before": {"settle_minutes": 5}, "after": {"settle_minutes": 10}}


def test_nothing_changed_nothing_journaled(owner_api):
    owner_api.patch(SETTINGS, {"case_style": "title"}, format="json")

    assert not JournalEntry.objects.exists()


@pytest.mark.parametrize(
    ("data", "field"),
    [
        ({"folder_template": "{artist}/{nope}"}, "folder_template"),
        ({"incoming_path": "music/incoming"}, "incoming_path"),
        ({"trash_path": "/music/collection"}, "non_field_errors"),
        ({"lms_url": "nas.local"}, "lms_url"),
        ({"case_style": "upper"}, "case_style"),
        ({"scan_interval_minutes": -1}, "scan_interval_minutes"),
    ],
)
def test_invalid_values_rejected(owner_api, data, field):
    response = owner_api.patch(SETTINGS, data, format="json")

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert field in response.json()
    assert ServiceSettings.load().incoming_path == "/music/incoming"


def test_folder_states(owner_api, folders):
    folders["backup"].chmod(0o555)
    try:
        response = owner_api.patch(
            SETTINGS,
            {
                "incoming_path": str(folders["incoming"]),
                "collection_path": str(folders["collection"]),
                "trash_path": str(folders["trash"].parent / "not-mounted"),
                "backup_path": str(folders["backup"]),
            },
            format="json",
        )
    finally:
        folders["backup"].chmod(0o755)

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["folders"] == {
        "incoming": {"exists": True, "writable": True},
        "collection": {"exists": True, "writable": True},
        "trash": {"exists": False, "writable": False},
        "backup": {"exists": True, "writable": False},
    }
