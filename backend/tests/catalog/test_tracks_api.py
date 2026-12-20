import pytest
from django.utils import timezone
from rest_framework import status

from apps.catalog.models import AudioFormat
from apps.users.roles import Role
from tests.factories import AlbumFactory, ArtistFactory, TrackArtistFactory, TrackFactory

pytestmark = pytest.mark.django_db

TRACKS = "/api/v1/tracks/"


@pytest.fixture
def api(make_user, client_for):
    return client_for(make_user(Role.LISTENER))


def results(response):
    assert response.status_code == status.HTTP_200_OK
    return response.json()["results"]


def titles(response):
    return [track["title"] for track in results(response)]


class TestList:
    def test_format(self, api):
        artist = ArtistFactory.create(name="Beck", disambiguation="американский музыкант")
        album = AlbumFactory.create(artist=artist, title="Odelay")
        track = TrackFactory.create(
            album=album,
            disc_number=2,
            track_number=3,
            title="Devils Haircut",
            artist_display="Beck feat. Someone",
            genre="Alternative",
            duration_ms=3_727_000,
            format=AudioFormat.FLAC,
            sample_rate=96_000,
            bit_depth=24,
        )

        data = results(api.get(TRACKS))

        assert (
            data[0]
            .pop("audio_url")
            .startswith(f"http://testserver/api/v1/tracks/{track.pk}/audio/?sign=")
        )
        assert data == [
            {
                "id": track.pk,
                "album": {
                    "id": album.pk,
                    "title": "Odelay",
                    "artist": {
                        "id": artist.pk,
                        "name": "Beck",
                        "disambiguation": "американский музыкант",
                    },
                },
                "disc_number": 2,
                "track_number": 3,
                "title": "Devils Haircut",
                "artist_display": "Beck feat. Someone",
                "genre": "Alternative",
                "duration_ms": 3_727_000,
                "duration": "1:02:07",
                "format": "flac",
                "quality": "FLAC 24-96",
                "playable": True,
            }
        ]

    def test_pagination(self, api):
        album = AlbumFactory.create()
        for number in range(1, 52):
            TrackFactory.create(album=album, track_number=number)

        first = api.get(TRACKS).json()
        small = api.get(TRACKS, {"page_size": 10}).json()

        assert first["count"] == 51
        assert len(first["results"]) == 50
        assert len(small["results"]) == 10

    def test_track_of_trashed_album_is_hidden(self, api):
        TrackFactory.create(title="В коллекции")
        TrackFactory.create(album=AlbumFactory.create(deleted_at=timezone.now()), title="В корзине")

        response = api.get(TRACKS)

        assert titles(response) == ["В коллекции"]
        assert response.json()["count"] == 1

    def test_default_order_is_by_album_disc_and_number(self, api):
        album = AlbumFactory.create()
        TrackFactory.create(album=album, disc_number=2, track_number=1, title="Д2-1")
        TrackFactory.create(album=album, disc_number=1, track_number=2, title="Д1-2")
        TrackFactory.create(album=album, disc_number=1, track_number=1, title="Д1-1")

        assert titles(api.get(TRACKS)) == ["Д1-1", "Д1-2", "Д2-1"]

    def test_ordering_by_title(self, api):
        album = AlbumFactory.create()
        TrackFactory.create(album=album, track_number=1, title="B")
        TrackFactory.create(album=album, track_number=2, title="A")

        assert titles(api.get(TRACKS, {"ordering": "title"})) == ["A", "B"]
        assert titles(api.get(TRACKS, {"ordering": "-title"})) == ["B", "A"]


class TestSearch:
    def test_by_title(self, api):
        TrackFactory.create(title="Come Together")
        TrackFactory.create(title="Taxman")

        assert titles(api.get(TRACKS, {"search": "together"})) == ["Come Together"]

    def test_by_track_artist(self, api):
        TrackFactory.create(title="Один", artist_display="Daft Punk feat. Pharrell Williams")
        TrackFactory.create(title="Другой", artist_display="Beck")

        assert titles(api.get(TRACKS, {"search": "pharrell"})) == ["Один"]

    def test_by_album_artist(self, api):
        beatles = AlbumFactory.create(artist=ArtistFactory.create(name="The Beatles"))
        TrackFactory.create(album=beatles, title="Один")
        TrackFactory.create(title="Другой")

        assert titles(api.get(TRACKS, {"search": "beatles"})) == ["Один"]

    def test_track_of_trashed_album_is_not_found(self, api):
        album = AlbumFactory.create(deleted_at=timezone.now())
        TrackFactory.create(album=album, title="Come Together")

        assert titles(api.get(TRACKS, {"search": "together"})) == []


class TestFilters:
    def test_by_album(self, api):
        album = AlbumFactory.create()
        TrackFactory.create(album=album, title="Мой")
        TrackFactory.create(title="Чужой")

        assert titles(api.get(TRACKS, {"album": album.pk})) == ["Мой"]

    def test_by_track_artist(self, api):
        wanted = ArtistFactory.create()
        solo = TrackFactory.create(title="Соло")
        duet = TrackFactory.create(title="Дуэт")
        TrackFactory.create(title="Чужой")
        TrackArtistFactory.create(track=solo, artist=wanted)
        TrackArtistFactory.create(track=duet, artist=wanted, position=0)
        TrackArtistFactory.create(track=duet, artist=ArtistFactory.create(), position=1)

        # Дуэт один раз: исполнителей у него двое, но искомый — один.
        assert sorted(titles(api.get(TRACKS, {"artist": wanted.pk}))) == ["Дуэт", "Соло"]

    def test_by_genre_ignores_case(self, api):
        TrackFactory.create(title="Тяжёлый", genre="Heavy Metal")
        TrackFactory.create(title="Лёгкий", genre="Pop")

        assert titles(api.get(TRACKS, {"genre": "heavy metal"})) == ["Тяжёлый"]

    def test_by_format(self, api):
        TrackFactory.create(title="Без потерь", format=AudioFormat.FLAC)
        TrackFactory.create(title="Со сжатием", format=AudioFormat.MP3)

        assert titles(api.get(TRACKS, {"audio_format": "mp3"})) == ["Со сжатием"]


class TestCard:
    def test_track(self, api):
        track = TrackFactory.create(title="Come Together")

        data = api.get(f"{TRACKS}{track.pk}/").json()

        assert data["id"] == track.pk
        assert data["title"] == "Come Together"
        assert data["album"]["id"] == track.album_id

    def test_track_of_trashed_album_is_not_found(self, api):
        track = TrackFactory.create(album=AlbumFactory.create(deleted_at=timezone.now()))

        assert api.get(f"{TRACKS}{track.pk}/").status_code == status.HTTP_404_NOT_FOUND


class TestPermissions:
    def test_listener_reads_list_and_card(self, api):
        track = TrackFactory.create()

        assert api.get(TRACKS).status_code == status.HTTP_200_OK
        assert api.get(f"{TRACKS}{track.pk}/").status_code == status.HTTP_200_OK

    def test_user_without_roles_is_forbidden(self, make_user, client_for):
        api = client_for(make_user())
        track = TrackFactory.create()

        assert api.get(TRACKS).status_code == status.HTTP_403_FORBIDDEN
        assert api.get(f"{TRACKS}{track.pk}/").status_code == status.HTTP_403_FORBIDDEN

    def test_anonymous_is_unauthorized(self, api_client):
        track = TrackFactory.create()

        assert api_client.get(TRACKS).status_code == status.HTTP_401_UNAUTHORIZED
        assert api_client.get(f"{TRACKS}{track.pk}/").status_code == status.HTTP_401_UNAUTHORIZED
