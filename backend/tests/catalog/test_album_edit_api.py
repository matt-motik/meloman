import pytest
from django.utils import timezone
from rest_framework import status

from apps.audit.models import JournalAction, JournalEntry
from apps.catalog import tasks
from apps.catalog.models import Album
from apps.core.models import ServiceSettings
from apps.users.roles import Role
from tests.factories import AlbumFactory, ArtistFactory, TrackFactory

pytestmark = pytest.mark.django_db

ALBUMS = "/api/v1/albums/"
TWIN = "В коллекции уже есть этот альбом с тем же изданием и качеством."
PATH = "The Beatles/1965 - Help! (Remaster 2009) [FLAC 16-44]"


@pytest.fixture
def editor(make_user):
    return make_user(Role.EDITOR, username="elena")


@pytest.fixture
def api(editor, client_for):
    return client_for(editor)


@pytest.fixture
def collection(tmp_path):
    service = ServiceSettings.load()
    service.collection_path = str(tmp_path)
    service.save()
    return tmp_path


@pytest.fixture
def sync(mocker):
    return mocker.patch.object(tasks.sync_album_files, "delay")


@pytest.fixture
def album():
    album = AlbumFactory.create(
        artist=ArtistFactory.create(name="The Beatles"),
        title="Help!",
        year=1965,
        genre="Rock",
        edition="Remaster 2009",
        quality="FLAC 16-44",
        path=PATH,
    )
    TrackFactory.create(album=album, track_number=1, title="Help!")
    return album


def url(album):
    return f"{ALBUMS}{album.pk}/"


def updates():
    return JournalEntry.objects.filter(action=JournalAction.UPDATE)


class TestEdit:
    def test_fields_are_saved_and_the_card_is_returned(self, api, album, collection, sync):
        other = ArtistFactory.create(name="Beatles")

        response = api.patch(
            url(album),
            {
                "title": "Help",
                "year": 1966,
                "genre": "Beat",
                "edition": "Mono",
                "release_year": 2014,
                "country": "gb",
                "label": "Apple",
                "catalog_number": "PMC 1255",
                "artist": other.pk,
            },
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["title"] == "Help"
        assert data["artist"]["id"] == other.pk
        assert data["country"] == "GB"
        assert data["discs"][0]["tracks"][0]["title"] == "Help!"
        assert data["track_count"] == 1
        # Папка переименуется в фоне, пока в ответе прежняя.
        assert data["path"] == PATH
        album.refresh_from_db()
        assert (album.title, album.year, album.genre, album.edition) == (
            "Help",
            1966,
            "Beat",
            "Mono",
        )
        assert (album.release_year, album.country, album.label) == (2014, "GB", "Apple")
        assert (album.catalog_number, album.artist) == ("PMC 1255", other)

    def test_one_field_is_enough(self, api, album, collection, sync):
        response = api.patch(url(album), {"genre": "Beat"}, format="json")

        assert response.status_code == status.HTTP_200_OK
        album.refresh_from_db()
        assert (album.genre, album.title) == ("Beat", "Help!")

    def test_year_and_country_can_be_cleared(self, api, album, collection, sync):
        album.release_year = 2009
        album.country = "GB"
        album.save()

        response = api.patch(url(album), {"release_year": None, "country": ""}, format="json")

        assert response.status_code == status.HTTP_200_OK
        album.refresh_from_db()
        assert (album.release_year, album.country) == (None, "")

    def test_quality_and_path_cannot_be_edited(self, api, album, collection, sync):
        api.patch(url(album), {"quality": "MP3 320", "path": "x", "genre": "Beat"}, format="json")

        album.refresh_from_db()
        assert (album.quality, album.path) == ("FLAC 16-44", PATH)

    def test_album_in_the_trash_is_not_found(self, api, album, sync):
        album.deleted_at = timezone.now()
        album.save()

        response = api.patch(url(album), {"genre": "Beat"}, format="json")

        assert response.status_code == status.HTTP_404_NOT_FOUND


class TestCountry:
    @pytest.mark.parametrize("value", ["j", "JPN", "J1", "яп"])
    def test_wrong_code_is_rejected(self, api, album, sync, value):
        response = api.patch(url(album), {"country": value}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "country" in response.json()
        album.refresh_from_db()
        assert album.country == ""

    def test_message(self, api, album, sync):
        response = api.patch(url(album), {"country": "JPN"}, format="json")

        assert response.json() == {"country": ["Страна — две латинские буквы, например JP или US."]}


class TestArtist:
    def test_unknown_artist(self, api, album, sync):
        response = api.patch(url(album), {"artist": 999_999}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {"artist": ["Такого исполнителя в словаре нет."]}

    def test_artist_in_the_trash_cannot_be_chosen(self, api, album, sync):
        gone = ArtistFactory.create(deleted_at=timezone.now())

        response = api.patch(url(album), {"artist": gone.pk}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "artist" in response.json()
        album.refresh_from_db()
        assert album.artist.name == "The Beatles"


class TestChecks:
    def test_same_album_exists(self, api, album, collection, sync):
        AlbumFactory.create(
            artist=album.artist, title="Rubber Soul", edition="Remaster 2009", quality="FLAC 16-44"
        )

        response = api.patch(url(album), {"title": "RUBBER soul"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {"non_field_errors": [TWIN]}
        album.refresh_from_db()
        assert album.title == "Help!"
        assert not updates().exists()
        sync.assert_not_called()

    def test_another_edition_is_not_the_same_album(self, api, album, collection, sync):
        AlbumFactory.create(artist=album.artist, title="Rubber Soul", edition="Mono")

        response = api.patch(url(album), {"title": "Rubber Soul"}, format="json")

        assert response.status_code == status.HTTP_200_OK

    def test_album_from_the_trash_does_not_count(self, api, album, collection, sync):
        AlbumFactory.create(
            artist=album.artist,
            title="Rubber Soul",
            edition="Remaster 2009",
            quality="FLAC 16-44",
            deleted_at=timezone.now(),
        )

        response = api.patch(url(album), {"title": "Rubber Soul"}, format="json")

        assert response.status_code == status.HTTP_200_OK

    def test_folder_exists_on_disk(self, api, album, collection, sync):
        taken = collection / "The Beatles/1965 - Help (Remaster 2009) [FLAC 16-44]"
        taken.mkdir(parents=True)

        response = api.patch(url(album), {"title": "Help"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {
            "non_field_errors": [
                "Папка «The Beatles/1965 - Help (Remaster 2009) [FLAC 16-44]» уже занята."
            ]
        }
        album.refresh_from_db()
        assert album.title == "Help!"
        sync.assert_not_called()

    def test_folder_belongs_to_another_album(self, api, album, collection, sync):
        AlbumFactory.create(path="The Beatles/1965 - Help (Remaster 2009) [FLAC 16-44]")

        response = api.patch(url(album), {"title": "Help"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "уже занята" in response.json()["non_field_errors"][0]
        album.refresh_from_db()
        assert album.title == "Help!"

    def test_template_cannot_be_filled(self, api, album, collection, sync):
        service = ServiceSettings.load()
        service.folder_template = "{genre}/{album}/{track:02} - {title}"
        service.save()

        response = api.patch(url(album), {"genre": ""}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "жанр" in response.json()["non_field_errors"][0]
        album.refresh_from_db()
        assert album.genre == "Rock"


class TestJournal:
    def test_only_changed_fields_with_before_and_after(self, api, album, editor, collection, sync):
        other = ArtistFactory.create(name="Beatles")

        api.patch(
            url(album),
            {"title": "Help", "year": 1965, "genre": "Beat", "artist": other.pk},
            format="json",
        )

        [entry] = updates()
        assert entry.user == editor
        assert entry.object_id == album.pk
        assert entry.message == "Изменён альбом"
        assert entry.details == {
            "before": {"title": "Help!", "genre": "Rock", "artist": "The Beatles"},
            "after": {"title": "Help", "genre": "Beat", "artist": "Beatles"},
        }

    def test_nothing_changed(
        self, api, album, collection, sync, django_capture_on_commit_callbacks
    ):
        with django_capture_on_commit_callbacks(execute=True) as callbacks:
            response = api.patch(
                url(album),
                {"title": "Help!", "year": 1965, "country": "", "artist": album.artist_id},
                format="json",
            )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["title"] == "Help!"
        assert not updates().exists()
        assert callbacks == []
        sync.assert_not_called()

    def test_empty_request(self, api, album, sync):
        response = api.patch(url(album), {}, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert not updates().exists()
        sync.assert_not_called()

    def test_current_folder_is_not_checked_when_nothing_changes(self, api, album, collection, sync):
        # Шаблон с тех пор поменяли, и по нему папка альбома уже занята, но правки нет.
        album.path = "Old/Place"
        album.save()
        (collection / PATH).mkdir(parents=True)

        response = api.patch(url(album), {"title": "Help!"}, format="json")

        assert response.status_code == status.HTTP_200_OK


class TestSyncTask:
    def test_queued_after_the_commit(
        self, api, album, collection, sync, django_capture_on_commit_callbacks
    ):
        with django_capture_on_commit_callbacks(execute=True):
            response = api.patch(url(album), {"title": "Help"}, format="json")
            sync.assert_not_called()

        assert response.status_code == status.HTTP_200_OK
        sync.assert_called_once_with(album.pk)

    def test_refused_edit_queues_nothing(
        self, api, album, sync, django_capture_on_commit_callbacks
    ):
        with django_capture_on_commit_callbacks(execute=True) as callbacks:
            api.patch(url(album), {"country": "JPN"}, format="json")

        assert callbacks == []
        sync.assert_not_called()


class TestPermissions:
    def test_editor_edits(self, api, album, collection, sync):
        assert api.patch(url(album), {"genre": "Beat"}, format="json").status_code == 200

    def test_listener_cannot(self, make_user, client_for, album, sync):
        listener = client_for(make_user(Role.LISTENER))

        response = listener.patch(url(album), {"genre": "Beat"}, format="json")

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert Album.objects.get(pk=album.pk).genre == "Rock"
        assert not updates().exists()
        sync.assert_not_called()

    def test_anonymous(self, api_client, album):
        response = api_client.patch(url(album), {"genre": "Beat"}, format="json")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_put_is_not_allowed(self, api, album, sync):
        body = {"title": "Help", "artist": album.artist_id}

        assert api.put(url(album), body, format="json").status_code == 405
