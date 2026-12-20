import errno
import logging
from types import SimpleNamespace

import pytest
from django.utils import timezone
from rest_framework import status

from apps.audit.models import JournalAction, JournalEntry
from apps.catalog import tasks, trash, views
from apps.catalog.models import Album
from apps.core.models import ServiceSettings
from apps.intake.models import Candidate, CandidateStatus
from apps.users.roles import Role
from tests.factories import AlbumFactory, ArtistFactory, CandidateFactory, TrackFactory
from tests.intake.test_incoming import touch

pytestmark = pytest.mark.django_db

ALBUMS = "/api/v1/albums/"
TRASH = "/api/v1/trash/"
PURGE = "/api/v1/trash/purge/"
HELP = "The Beatles/1965 - Help!"
IN_TRASH = f"collection/{HELP}"


@pytest.fixture
def folders(tmp_path):
    """Коллекция и корзина — во временных папках."""
    service = ServiceSettings.load()
    names = ("collection", "trash")
    for name in names:
        (tmp_path / name).mkdir()
        setattr(service, f"{name}_path", str(tmp_path / name))
    service.save()
    return SimpleNamespace(**{name: tmp_path / name for name in names})


@pytest.fixture
def denis(make_user):
    return make_user(Role.DELETION, username="denis")


@pytest.fixture
def owner(make_user):
    return make_user(Role.OWNER, username="olga")


@pytest.fixture
def api(denis, client_for):
    return client_for(denis)


@pytest.fixture
def rescan(mocker):
    return mocker.patch.object(views, "request_lms_rescan")


@pytest.fixture
def sync(mocker):
    return mocker.patch.object(tasks.sync_album_files, "delay")


@pytest.fixture
def album(folders):
    """Альбом из двух треков с папкой в коллекции."""
    album = AlbumFactory.create(
        artist=ArtistFactory.create(name="The Beatles"),
        title="Help!",
        year=1965,
        quality="FLAC 16-44",
        path=HELP,
    )
    for number in (1, 2):
        TrackFactory.create(album=album, track_number=number, path=f"{HELP}/0{number}.flac")
    touch(folders.collection, f"{HELP}/01.flac", f"{HELP}/02.flac", content=b"audio")
    return album


@pytest.fixture
def trashed(album, denis):
    trash.trash_album(album, denis)
    return album


def trash_url(album):
    return f"{ALBUMS}{album.pk}/trash/"


def restore_url(album):
    return f"{ALBUMS}{album.pk}/restore/"


def entries(action):
    return JournalEntry.objects.filter(action=action)


class TestTrash:
    def test_album_goes_to_the_trash(self, api, denis, album, folders, rescan):
        response = api.post(trash_url(album))

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not response.content
        assert not (folders.collection / HELP).exists()
        assert (folders.trash / IN_TRASH / "01.flac").exists()
        album.refresh_from_db()
        assert album.deleted_at is not None
        assert album.deleted_by == denis
        assert album.trash_path == IN_TRASH
        entry = entries(JournalAction.TRASH).get()
        assert (entry.user, entry.object_id) == (denis, album.pk)
        rescan.assert_called_once_with()

    def test_album_disappears_from_the_library(self, api, album, rescan):
        assert [item["id"] for item in api.get(ALBUMS).json()["results"]] == [album.pk]

        api.post(trash_url(album))

        assert api.get(ALBUMS).json()["results"] == []
        assert api.get(f"{ALBUMS}{album.pk}/").status_code == status.HTTP_404_NOT_FOUND

    def test_folder_already_gone(self, api, album, folders, rescan):
        (folders.collection / HELP / "01.flac").unlink()
        (folders.collection / HELP / "02.flac").unlink()
        (folders.collection / HELP).rmdir()

        response = api.post(trash_url(album))

        assert response.status_code == status.HTTP_204_NO_CONTENT
        album.refresh_from_db()
        assert album.deleted_at is not None
        assert album.trash_path == ""

    def test_failure_is_a_conflict_and_the_album_stays(self, api, album, folders, rescan, mocker):
        mocker.patch.object(
            trash,
            "move_album_to_trash",
            side_effect=OSError(errno.EACCES, "Отказано в доступе"),
        )

        response = api.post(trash_url(album))

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json() == {
            "detail": "Не удалось перенести папку в корзину: Отказано в доступе."
        }
        album.refresh_from_db()
        assert album.deleted_at is None
        assert album.trash_path == ""
        assert (folders.collection / HELP / "01.flac").exists()
        assert not entries(JournalAction.TRASH).exists()
        rescan.assert_not_called()

    def test_queue_failure_does_not_fail_the_request(self, api, album, rescan, caplog):
        rescan.side_effect = ConnectionError("Redis недоступен")

        with caplog.at_level(logging.ERROR):
            response = api.post(trash_url(album))

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert Album.objects.trashed().get() == album
        assert "Не удалось поставить в очередь обновление LMS" in caplog.text

    def test_album_already_in_the_trash_is_not_found(self, api, trashed, rescan):
        assert api.post(trash_url(trashed)).status_code == status.HTTP_404_NOT_FOUND
        rescan.assert_not_called()

    def test_unknown_album(self, api, rescan):
        assert api.post(f"{ALBUMS}9999/trash/").status_code == status.HTTP_404_NOT_FOUND


class TestRestore:
    def test_album_returns_with_its_card(self, api, trashed, folders, sync):
        response = api.post(restore_url(trashed))

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["id"] == trashed.pk
        assert data["title"] == "Help!"
        assert data["path"] == HELP
        assert data["track_count"] == 2
        assert [t["track_number"] for t in data["discs"][0]["tracks"]] == [1, 2]
        assert (folders.collection / HELP / "01.flac").read_bytes() == b"audio"
        assert not (folders.trash / "collection").exists()
        trashed.refresh_from_db()
        assert (trashed.deleted_at, trashed.deleted_by, trashed.trash_path) == (None, None, "")
        assert entries(JournalAction.RESTORE).count() == 1
        assert [item["id"] for item in api.get(ALBUMS).json()["results"]] == [trashed.pk]

    def test_files_are_synced_after_commit(
        self, api, trashed, sync, django_capture_on_commit_callbacks
    ):
        with django_capture_on_commit_callbacks(execute=True):
            api.post(restore_url(trashed))

        sync.assert_called_once_with(trashed.pk)

    def test_folder_is_taken(self, api, trashed, folders, sync):
        touch(folders.collection, f"{HELP}/other.flac")

        response = api.post(restore_url(trashed))

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json() == {"detail": f"Папка «{HELP}» уже занята."}
        assert (folders.trash / IN_TRASH / "01.flac").exists()
        assert Album.objects.trashed().get() == trashed
        assert not entries(JournalAction.RESTORE).exists()

    def test_path_belongs_to_another_album(self, api, trashed, folders, sync):
        AlbumFactory.create(path=HELP, title="Other")

        response = api.post(restore_url(trashed))

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json() == {"detail": f"Папка «{HELP}» уже занята."}
        assert (folders.trash / IN_TRASH / "01.flac").exists()

    def test_same_album_exists(self, api, trashed, folders, sync):
        AlbumFactory.create(
            artist=trashed.artist,
            title="help!",
            quality="FLAC 16-44",
            path="The Beatles/Help! (new)",
        )

        response = api.post(restore_url(trashed))

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json() == {
            "detail": "В коллекции уже есть этот альбом с тем же изданием и качеством."
        }
        assert (folders.trash / IN_TRASH / "01.flac").exists()
        assert Album.objects.trashed().get() == trashed

    def test_no_folder_in_the_trash(self, api, trashed, folders, sync):
        (folders.trash / IN_TRASH / "01.flac").unlink()
        (folders.trash / IN_TRASH / "02.flac").unlink()
        (folders.trash / IN_TRASH).rmdir()

        response = api.post(restore_url(trashed))

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json() == {
            "detail": "Папки альбома нет в корзине — восстанавливать нечего."
        }

    def test_active_album_is_not_found(self, api, album, sync):
        assert api.post(restore_url(album)).status_code == status.HTTP_404_NOT_FOUND

    def test_unknown_album(self, api, sync):
        assert api.post(f"{ALBUMS}9999/restore/").status_code == status.HTTP_404_NOT_FOUND


class TestContents:
    def test_format(self, api, denis, trashed, folders):
        touch(folders.trash, "rejected/Beatles/Revolver/01.flac", content=b"12345")
        candidate = CandidateFactory.create(
            path="Beatles/Revolver",
            status=CandidateStatus.REJECTED,
            trash_path="rejected/Beatles/Revolver",
            finished_at=timezone.now(),
            finished_by=denis,
        )

        response = api.get(TRASH)

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["albums"][0].pop("deleted_at")
        assert data["rejected"][0].pop("finished_at")
        assert data == {
            "albums": [
                {
                    "id": trashed.pk,
                    "artist": "The Beatles",
                    "title": "Help!",
                    "year": 1965,
                    "edition": "",
                    "quality": "FLAC 16-44",
                    "deleted_by": {"id": denis.pk, "username": "denis"},
                    "size": 10,
                }
            ],
            "rejected": [
                {
                    "id": candidate.pk,
                    "path": "Beatles/Revolver",
                    "finished_by": {"id": denis.pk, "username": "denis"},
                    "size": 5,
                }
            ],
        }

    def test_empty_trash(self, api):
        assert api.get(TRASH).json() == {"albums": [], "rejected": []}

    def test_active_albums_are_not_listed(self, api, album):
        assert api.get(TRASH).json()["albums"] == []


class TestPurge:
    @pytest.fixture
    def candidate(self, folders):
        touch(folders.trash, "rejected/Beatles/Revolver/01.flac")
        return CandidateFactory.create(
            path="Beatles/Revolver",
            status=CandidateStatus.REJECTED,
            trash_path="rejected/Beatles/Revolver",
        )

    def test_owner_purges_what_was_listed(self, client_for, owner, trashed, candidate, folders):
        response = client_for(owner).post(
            PURGE, {"albums": [trashed.pk], "rejected": [candidate.pk]}, format="json"
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json() == {"albums": 1, "rejected": 1}
        assert not Album.objects.exists()
        assert not (folders.trash / "collection").exists()
        assert not (folders.trash / "rejected").exists()
        assert Candidate.objects.get().trash_path == ""
        entry = entries(JournalAction.PURGE).get()
        assert entry.user == owner

    def test_unlisted_and_active_albums_are_skipped(self, client_for, owner, trashed, folders):
        active = AlbumFactory.create(path="Active/Album", title="Active")

        response = client_for(owner).post(
            PURGE, {"albums": [active.pk, 9999], "rejected": [9999]}, format="json"
        )

        assert response.json() == {"albums": 0, "rejected": 0}
        assert Album.objects.count() == 2
        assert (folders.trash / IN_TRASH / "01.flac").exists()

    def test_empty_lists_are_a_valid_confirmation(self, client_for, owner, trashed):
        response = client_for(owner).post(PURGE, {"albums": [], "rejected": []}, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert response.json() == {"albums": 0, "rejected": 0}
        assert Album.objects.trashed().count() == 1

    @pytest.mark.parametrize(
        ("body", "errors"),
        [
            ({"albums": []}, {"rejected": ["Обязательное поле."]}),
            ({"rejected": []}, {"albums": ["Обязательное поле."]}),
            ({}, {"albums": ["Обязательное поле."], "rejected": ["Обязательное поле."]}),
        ],
    )
    def test_both_lists_are_required(self, client_for, owner, trashed, body, errors):
        response = client_for(owner).post(PURGE, body, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == errors
        assert Album.objects.trashed().count() == 1

    def test_folder_cannot_be_deleted(self, client_for, owner, trashed, folders, mocker):
        mocker.patch.object(
            trash.shutil, "rmtree", side_effect=PermissionError(errno.EACCES, "Permission denied")
        )

        response = client_for(owner).post(
            PURGE, {"albums": [trashed.pk], "rejected": []}, format="json"
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json() == {"detail": "Не удалось очистить корзину: Permission denied."}
        assert Album.objects.trashed().count() == 1

    def test_ids_must_be_numbers(self, client_for, owner, trashed):
        response = client_for(owner).post(PURGE, {"albums": ["abc"], "rejected": []}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert list(response.json()) == ["albums"]


class TestPermissions:
    def test_deletion_trashes_and_restores_but_cannot_purge(
        self, api, album, folders, rescan, sync
    ):
        assert api.post(trash_url(album)).status_code == status.HTTP_204_NO_CONTENT
        assert api.post(restore_url(album)).status_code == status.HTTP_200_OK
        assert api.post(trash_url(album)).status_code == status.HTTP_204_NO_CONTENT

        response = api.post(PURGE, {"albums": [album.pk], "rejected": []}, format="json")

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert Album.objects.trashed().get() == album
        assert (folders.trash / IN_TRASH / "01.flac").exists()

    def test_listener_sees_the_list_and_nothing_else(
        self, make_user, client_for, trashed, rescan, sync
    ):
        listener = client_for(make_user(Role.LISTENER))

        assert listener.get(TRASH).status_code == status.HTTP_200_OK
        assert listener.post(trash_url(trashed)).status_code == status.HTTP_403_FORBIDDEN
        assert listener.post(restore_url(trashed)).status_code == status.HTTP_403_FORBIDDEN
        body = {"albums": [trashed.pk], "rejected": []}
        assert listener.post(PURGE, body, format="json").status_code == status.HTTP_403_FORBIDDEN
        assert Album.objects.trashed().get() == trashed

    def test_editor_cannot_trash(self, make_user, client_for, album, rescan):
        editor = client_for(make_user(Role.EDITOR))

        assert editor.post(trash_url(album)).status_code == status.HTTP_403_FORBIDDEN
        assert Album.objects.active().get() == album

    def test_anonymous(self, api_client, album):
        assert api_client.get(TRASH).status_code == status.HTTP_401_UNAUTHORIZED
        assert api_client.post(trash_url(album)).status_code == status.HTTP_401_UNAUTHORIZED
        assert api_client.post(restore_url(album)).status_code == status.HTTP_401_UNAUTHORIZED
        response = api_client.post(PURGE, {"albums": [], "rejected": []}, format="json")
        assert response.status_code == status.HTTP_401_UNAUTHORIZED
