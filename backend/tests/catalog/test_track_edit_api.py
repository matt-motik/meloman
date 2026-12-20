import pytest
from django.utils import timezone
from rest_framework import status

from apps.audit.models import JournalAction, JournalEntry
from apps.catalog import tasks
from apps.catalog.models import Track
from apps.core.models import ServiceSettings
from apps.users.roles import Role
from tests.factories import AlbumFactory, ArtistFactory, TrackFactory

pytestmark = pytest.mark.django_db

TRACKS = "/api/v1/tracks/"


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
    return AlbumFactory.create(artist=ArtistFactory.create(name="The Beatles"), title="Help!")


@pytest.fixture
def track(album):
    TrackFactory.create(album=album, track_number=3, title="Another Girl")
    return TrackFactory.create(
        album=album, track_number=1, title="Help!", artist_display="", genre="Rock"
    )


def url(track):
    return f"{TRACKS}{track.pk}/"


def updates():
    return JournalEntry.objects.filter(action=JournalAction.UPDATE)


class TestEdit:
    def test_fields_are_saved_and_the_track_is_returned(self, api, track, collection, sync):
        response = api.patch(
            url(track),
            {
                "title": "Help",
                "artist_display": "The Beatles feat. Someone",
                "genre": "Beat",
                "disc_number": 2,
                "track_number": 7,
            },
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["id"] == track.pk
        assert data["album"]["title"] == "Help!"
        assert (data["title"], data["disc_number"], data["track_number"]) == ("Help", 2, 7)
        assert data["duration"] == "3:00"
        track.refresh_from_db()
        assert (track.title, track.artist_display, track.genre) == (
            "Help",
            "The Beatles feat. Someone",
            "Beat",
        )
        assert (track.disc_number, track.track_number) == (2, 7)

    def test_one_field_is_enough(self, api, track, collection, sync):
        response = api.patch(url(track), {"genre": "Beat"}, format="json")

        assert response.status_code == status.HTTP_200_OK
        track.refresh_from_db()
        assert (track.genre, track.title, track.track_number) == ("Beat", "Help!", 1)

    def test_own_position_is_not_taken(self, api, track, collection, sync):
        response = api.patch(url(track), {"track_number": 1, "title": "Help"}, format="json")

        assert response.status_code == status.HTTP_200_OK

    def test_same_number_on_another_disc_is_free(self, api, track, collection, sync):
        response = api.patch(url(track), {"disc_number": 2, "track_number": 3}, format="json")

        assert response.status_code == status.HTTP_200_OK

    @pytest.mark.parametrize("field", ["disc_number", "track_number"])
    def test_numbers_start_from_one(self, api, track, sync, field):
        response = api.patch(url(track), {field: 0}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert field in response.json()

    def test_track_of_a_trashed_album_is_not_found(self, api, track, sync):
        track.album.deleted_at = timezone.now()
        track.album.save()

        response = api.patch(url(track), {"genre": "Beat"}, format="json")

        assert response.status_code == status.HTTP_404_NOT_FOUND


class TestChecks:
    def test_position_is_taken(self, api, track, collection, sync):
        response = api.patch(url(track), {"track_number": 3}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {"non_field_errors": ["На диске 1 уже есть трек с номером 3."]}
        track.refresh_from_db()
        assert track.track_number == 1
        assert not updates().exists()
        sync.assert_not_called()

    def test_position_on_the_other_disc_is_taken(self, api, track, collection, sync):
        TrackFactory.create(album=track.album, disc_number=2, track_number=5, title="Other")

        response = api.patch(url(track), {"disc_number": 2, "track_number": 5}, format="json")

        assert response.json() == {"non_field_errors": ["На диске 2 уже есть трек с номером 5."]}

    def test_track_of_another_album_does_not_interfere(self, api, track, collection, sync):
        TrackFactory.create(album=AlbumFactory.create(), track_number=9)

        response = api.patch(url(track), {"track_number": 9}, format="json")

        assert response.status_code == status.HTTP_200_OK

    def test_two_tracks_would_get_one_file(self, api, album, collection, sync):
        # Без номера в шаблоне имя файла — только название.
        service = ServiceSettings.load()
        service.folder_template = "{artist}/{album}/{title}"
        service.save()
        TrackFactory.create(album=album, track_number=1, title="Help!")
        second = TrackFactory.create(album=album, track_number=2, title="Ticket")

        response = api.patch(url(second), {"title": "help!"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "один файл" in response.json()["non_field_errors"][0]
        second.refresh_from_db()
        assert second.title == "Ticket"
        sync.assert_not_called()

    def test_folder_of_the_album_is_taken(self, api, track, collection, sync):
        # Альбом лежит не там, где велит шаблон, а на нужном месте уже есть папка.
        (collection / "The Beatles/1965 - Help!").mkdir(parents=True)
        album = track.album
        album.path = "Old/Place"
        album.save()

        response = api.patch(url(track), {"title": "Help"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {
            "non_field_errors": ["Папка «The Beatles/1965 - Help!» уже занята."]
        }


class TestJournal:
    def test_only_changed_fields_with_before_and_after(self, api, track, editor, collection, sync):
        api.patch(
            url(track),
            {"title": "Help", "genre": "Rock", "track_number": 2},
            format="json",
        )

        [entry] = updates()
        assert entry.user == editor
        assert entry.object_id == track.pk
        assert entry.message == "Изменён трек"
        assert entry.details == {
            "before": {"title": "Help!", "track_number": 1},
            "after": {"title": "Help", "track_number": 2},
        }

    def test_nothing_changed(
        self, api, track, collection, sync, django_capture_on_commit_callbacks
    ):
        with django_capture_on_commit_callbacks(execute=True) as callbacks:
            response = api.patch(
                url(track),
                {"title": "Help!", "genre": "Rock", "disc_number": 1, "track_number": 1},
                format="json",
            )

        assert response.status_code == status.HTTP_200_OK
        assert not updates().exists()
        assert callbacks == []
        sync.assert_not_called()


class TestSyncTask:
    def test_queued_for_the_album_after_the_commit(
        self, api, track, collection, sync, django_capture_on_commit_callbacks
    ):
        with django_capture_on_commit_callbacks(execute=True):
            response = api.patch(url(track), {"title": "Help"}, format="json")
            sync.assert_not_called()

        assert response.status_code == status.HTTP_200_OK
        sync.assert_called_once_with(track.album_id)

    def test_refused_edit_queues_nothing(
        self, api, track, collection, sync, django_capture_on_commit_callbacks
    ):
        with django_capture_on_commit_callbacks(execute=True) as callbacks:
            api.patch(url(track), {"track_number": 3}, format="json")

        assert callbacks == []
        sync.assert_not_called()


class TestPermissions:
    def test_listener_cannot(self, make_user, client_for, track, sync):
        listener = client_for(make_user(Role.LISTENER))

        response = listener.patch(url(track), {"genre": "Beat"}, format="json")

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert Track.objects.get(pk=track.pk).genre == "Rock"
        assert not updates().exists()
        sync.assert_not_called()

    def test_anonymous(self, api_client, track):
        response = api_client.patch(url(track), {"genre": "Beat"}, format="json")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_put_is_not_allowed(self, api, track, sync):
        response = api.put(url(track), {"title": "Help"}, format="json")

        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED
