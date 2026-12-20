import errno
from types import SimpleNamespace

import pytest
from django.utils import timezone
from rest_framework import status

from apps.audit.models import JournalAction, JournalEntry
from apps.catalog import tasks, trash, views
from apps.catalog.models import Album, Artist, ArtistAlias, Track, TrackArtist
from apps.core.models import ServiceSettings
from apps.users.roles import Role
from tests.factories import (
    AlbumFactory,
    ArtistAliasFactory,
    ArtistFactory,
    CandidateFactory,
    TrackArtistFactory,
    TrackFactory,
)
from tests.intake.test_incoming import touch

pytestmark = pytest.mark.django_db

ARTISTS = "/api/v1/artists/"
ALBUMS = "/api/v1/albums/"
TRASH = "/api/v1/trash/"
NO_ACCESS = "Отказано в доступе"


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
def api(denis, client_for):
    return client_for(denis)


@pytest.fixture
def rescan(mocker):
    return mocker.patch.object(views, "request_lms_rescan")


@pytest.fixture
def sync(mocker):
    return mocker.patch.object(tasks.sync_album_files, "delay")


@pytest.fixture
def beatles():
    return ArtistFactory.create(name="Beatles")


def url(artist):
    return f"{ARTISTS}{artist.pk}/"


def make_album(folders, artist, title="Help!", year=1965, **fields):
    """Альбом с треком и папкой в коллекции."""
    album = AlbumFactory.create(artist=artist, title=title, year=year, **fields)
    TrackFactory.create(album=album, path=f"{album.path}/01.flac")
    touch(folders.collection, f"{album.path}/01.flac")
    return album


def entries(action):
    return JournalEntry.objects.filter(action=action)


class TestWithoutAlbums:
    def test_record_is_removed_at_once(self, api, denis, beatles, rescan):
        ArtistAliasFactory.create(artist=beatles, name="Fab Four")
        # Участие в чужом треке: строка с именем остаётся как была.
        foreign = TrackFactory.create(artist_display="Beatles & Friend")
        TrackArtistFactory.create(track=foreign, artist=beatles)
        candidate = CandidateFactory.create(chosen_artist=beatles)

        response = api.delete(url(beatles))

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not response.content
        assert not Artist.objects.filter(pk=beatles.pk).exists()
        assert not ArtistAlias.objects.exists()
        assert not TrackArtist.objects.exists()
        foreign.refresh_from_db()
        assert foreign.artist_display == "Beatles & Friend"
        candidate.refresh_from_db()
        assert candidate.chosen_artist is None
        entry = entries(JournalAction.DELETE).get()
        assert entry.user == denis
        assert entry.object_id == beatles.pk
        assert entry.message == "Исполнитель «Beatles» удалён из словаря."
        rescan.assert_not_called()

    def test_disambiguation_is_in_the_message(self, api):
        artist = ArtistFactory.create(name="Beck", disambiguation="американский музыкант")

        api.delete(url(artist))

        message = entries(JournalAction.DELETE).get().message
        assert message == "Исполнитель «Beck (американский музыкант)» удалён из словаря."


class TestWithAlbums:
    def test_active_albums_go_to_the_trash(self, api, denis, beatles, folders, rescan):
        help_ = make_album(folders, beatles, "Help!", 1965)
        revolver = make_album(folders, beatles, "Revolver", 1966)
        old = make_album(folders, beatles, "Please Please Me", 1963)
        trash.trash_album(old, denis)
        trashed_at, trash_path = Album.objects.get(pk=old.pk).deleted_at, old.trash_path

        response = api.delete(url(beatles))

        assert response.status_code == status.HTTP_204_NO_CONTENT
        for album in (help_, revolver):
            album.refresh_from_db()
            assert album.deleted_at is not None
            assert album.deleted_by == denis
            assert (folders.trash / album.trash_path / "01.flac").exists()
            assert not (folders.collection / album.path).exists()
        old.refresh_from_db()
        assert (old.deleted_at, old.trash_path) == (trashed_at, trash_path)
        beatles.refresh_from_db()
        assert beatles.deleted_at is not None
        assert Track.objects.count() == 3
        rescan.assert_called_once_with()

    def test_artist_leaves_the_dictionary(self, api, beatles, folders, rescan):
        make_album(folders, beatles)

        api.delete(url(beatles))

        assert api.get(ARTISTS).json()["results"] == []
        assert api.get(url(beatles)).status_code == status.HTTP_404_NOT_FOUND
        assert api.get(ALBUMS).json()["results"] == []

    def test_journal(self, api, denis, beatles, folders, rescan):
        make_album(folders, beatles, "Help!", 1965)
        make_album(folders, beatles, "Revolver", 1966)

        api.delete(url(beatles))

        entry = entries(JournalAction.DELETE).get()
        assert entry.user == denis
        assert entry.object_id == beatles.pk
        assert entry.message == "Исполнитель «Beatles» удалён, альбомов в корзине: 2."
        assert entries(JournalAction.TRASH).count() == 2

    def test_only_albums_in_the_trash(self, api, denis, beatles, folders, rescan):
        album = make_album(folders, beatles)
        trash.trash_album(album, denis)

        response = api.delete(url(beatles))

        assert response.status_code == status.HTTP_204_NO_CONTENT
        beatles.refresh_from_db()
        assert beatles.deleted_at is not None
        assert Album.objects.trashed().get() == album
        assert entries(JournalAction.DELETE).get().message == (
            "Исполнитель «Beatles» удалён, альбомов в корзине: 1."
        )
        # В корзину ничего не ушло, и LMS обновлять не нужно.
        rescan.assert_not_called()


class TestChains:
    def test_purge_removes_the_artist_for_good(self, api, client_for, make_user, beatles, folders):
        album = make_album(folders, beatles)
        foreign = TrackFactory.create()
        TrackArtistFactory.create(track=foreign, artist=beatles)
        api.delete(url(beatles))
        owner = client_for(make_user(Role.OWNER))

        response = owner.post(
            f"{TRASH}purge/", {"albums": [album.pk], "rejected": []}, format="json"
        )

        assert response.json() == {"albums": 1, "rejected": 0}
        assert not Artist.objects.filter(pk=beatles.pk).exists()
        assert not TrackArtist.objects.exists()
        assert not Album.objects.filter(pk=album.pk).exists()

    def test_restoring_an_album_brings_the_artist_back(self, api, beatles, folders, sync):
        album = make_album(folders, beatles)
        api.delete(url(beatles))

        response = api.post(f"{ALBUMS}{album.pk}/restore/")

        assert response.status_code == status.HTTP_200_OK
        beatles.refresh_from_db()
        assert beatles.deleted_at is None
        assert [item["name"] for item in api.get(ARTISTS).json()["results"]] == ["Beatles"]
        assert (folders.collection / album.path / "01.flac").exists()


class TestFailure:
    def test_stops_on_the_failed_album_and_keeps_what_moved(
        self, api, beatles, folders, rescan, mocker
    ):
        first = make_album(folders, beatles, "Help!", 1965)
        second = make_album(folders, beatles, "Revolver", 1966)
        real = trash.move_album_to_trash

        def move(album):
            if album.pk == second.pk:
                raise OSError(errno.EACCES, NO_ACCESS)
            return real(album)

        mocker.patch.object(trash, "move_album_to_trash", side_effect=move)

        response = api.delete(url(beatles))

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json() == {
            "detail": (
                f"Не удалось перенести в корзину альбом «Beatles — Revolver (1966)»: {NO_ACCESS}."
            )
        }
        first.refresh_from_db()
        assert first.deleted_at is not None
        assert (folders.trash / first.trash_path / "01.flac").exists()
        second.refresh_from_db()
        assert second.deleted_at is None
        assert (folders.collection / second.path / "01.flac").exists()
        beatles.refresh_from_db()
        assert beatles.deleted_at is None
        assert [item["name"] for item in api.get(ARTISTS).json()["results"]] == ["Beatles"]
        assert not entries(JournalAction.DELETE).exists()
        # Первый альбом уже ушёл, и LMS должен о нём узнать.
        rescan.assert_called_once_with()


class TestPermissions:
    @pytest.mark.parametrize("role", [Role.DELETION, Role.OWNER])
    def test_allowed(self, make_user, client_for, beatles, rescan, role):
        response = client_for(make_user(role)).delete(url(beatles))

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not Artist.objects.exists()

    @pytest.mark.parametrize("role", [Role.EDITOR, Role.LISTENER])
    def test_others_cannot(self, make_user, client_for, beatles, folders, rescan, role):
        album = make_album(folders, beatles)

        response = client_for(make_user(role)).delete(url(beatles))

        assert response.status_code == status.HTTP_403_FORBIDDEN
        beatles.refresh_from_db()
        assert beatles.deleted_at is None
        assert Album.objects.active().get() == album
        assert not entries(JournalAction.DELETE).exists()
        rescan.assert_not_called()

    def test_anonymous(self, api_client, beatles):
        assert api_client.delete(url(beatles)).status_code == status.HTTP_401_UNAUTHORIZED
        assert Artist.objects.filter(pk=beatles.pk).exists()

    def test_deleted_artist_is_not_found(self, api, rescan):
        artist = ArtistFactory.create(deleted_at=timezone.now())

        assert api.delete(url(artist)).status_code == status.HTTP_404_NOT_FOUND
        assert not entries(JournalAction.DELETE).exists()

    def test_unknown_artist(self, api, rescan):
        assert api.delete(f"{ARTISTS}9999/").status_code == status.HTTP_404_NOT_FOUND
