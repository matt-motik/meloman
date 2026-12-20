import io
import os
import uuid
from urllib.parse import parse_qs, urlsplit

import pytest
from django.utils import timezone
from PIL import Image
from rest_framework import status

from apps.catalog.models import AudioFormat
from apps.core.models import ServiceSettings
from apps.core.pictures import CACHE_CONTROL, DENIED, signer
from apps.intake.covers import COVER_FILE
from apps.users.roles import Role
from tests.factories import AlbumFactory, ArtistFactory, TrackFactory
from tests.images import image_bytes

pytestmark = pytest.mark.django_db

ALBUMS = "/api/v1/albums/"


@pytest.fixture
def api(make_user, client_for):
    return client_for(make_user(Role.LISTENER))


@pytest.fixture
def collection(tmp_path):
    service = ServiceSettings.load()
    service.collection_path = str(tmp_path)
    service.save()
    return tmp_path


def results(response):
    assert response.status_code == status.HTTP_200_OK
    return response.json()["results"]


def titles(response):
    return [album["title"] for album in results(response)]


def put_cover(collection, album, content=None):
    """Кладёт обложку в папку альбома и возвращает её байты."""
    content = content or image_bytes(600, 400)
    file = collection / album.path / COVER_FILE
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(content)
    return content


class TestList:
    def test_format(self, api, collection):
        artist = ArtistFactory.create(name="Beck", disambiguation="американский музыкант")
        album = AlbumFactory.create(
            artist=artist,
            title="Odelay",
            year=1996,
            genre="Alternative",
            edition="1996, DGC, US",
            quality="FLAC 16-44",
            has_cover=True,
        )
        TrackFactory.create_batch(3, album=album)
        put_cover(collection, album)

        item = results(api.get(ALBUMS))[0]

        assert item.pop("created_at")
        assert item.pop("cover_url").startswith(f"http://testserver{ALBUMS}{album.pk}/cover/?sign=")
        assert item.pop("thumb_url").startswith(f"http://testserver{ALBUMS}{album.pk}/thumb/?sign=")
        assert item == {
            "id": album.pk,
            "artist": {
                "id": artist.pk,
                "name": "Beck",
                "disambiguation": "американский музыкант",
            },
            "title": "Odelay",
            "year": 1996,
            "genre": "Alternative",
            "edition": "1996, DGC, US",
            "quality": "FLAC 16-44",
            "track_count": 3,
        }

    def test_pagination(self, api):
        AlbumFactory.create_batch(51)

        first = api.get(ALBUMS).json()
        small = api.get(ALBUMS, {"page_size": 10}).json()

        assert first["count"] == 51
        assert len(first["results"]) == 50
        assert small["count"] == 51
        assert len(small["results"]) == 10

    def test_trashed_album_is_hidden(self, api):
        AlbumFactory.create(title="В коллекции")
        AlbumFactory.create(title="В корзине", deleted_at=timezone.now())

        response = api.get(ALBUMS)

        assert titles(response) == ["В коллекции"]
        assert response.json()["count"] == 1


class TestSearch:
    def test_by_album_title(self, api):
        AlbumFactory.create(title="Abbey Road")
        AlbumFactory.create(title="Revolver")

        assert titles(api.get(ALBUMS, {"search": "abbey"})) == ["Abbey Road"]

    def test_by_artist_name(self, api):
        AlbumFactory.create(title="Abbey Road", artist=ArtistFactory.create(name="The Beatles"))
        AlbumFactory.create(title="Wish You Were Here", artist=ArtistFactory.create(name="Pink"))

        assert titles(api.get(ALBUMS, {"search": "beatles"})) == ["Abbey Road"]

    def test_by_track_title(self, api):
        album = AlbumFactory.create(title="Abbey Road")
        TrackFactory.create(album=album, title="Come Together")
        TrackFactory.create(album=AlbumFactory.create(title="Revolver"), title="Taxman")

        assert titles(api.get(ALBUMS, {"search": "come together"})) == ["Abbey Road"]

    def test_several_matching_tracks_give_one_album(self, api):
        album = AlbumFactory.create(title="Abbey Road")
        for number, title in enumerate(("Love one", "Love two", "Love three", "Other"), start=1):
            TrackFactory.create(album=album, track_number=number, title=title)

        albums = results(api.get(ALBUMS, {"search": "love"}))

        assert [album["title"] for album in albums] == ["Abbey Road"]
        # Считаются все треки альбома, не только найденные.
        assert albums[0]["track_count"] == 4

    def test_every_word_must_match(self, api):
        beatles = ArtistFactory.create(name="The Beatles")
        AlbumFactory.create(title="Abbey Road", artist=beatles)
        AlbumFactory.create(title="Revolver", artist=beatles)

        assert titles(api.get(ALBUMS, {"search": "beatles revolver"})) == ["Revolver"]

    def test_trashed_album_is_not_found(self, api):
        AlbumFactory.create(title="Abbey Road", deleted_at=timezone.now())

        assert titles(api.get(ALBUMS, {"search": "abbey"})) == []


class TestFilters:
    def test_by_artist(self, api):
        wanted = ArtistFactory.create()
        AlbumFactory.create(title="Мой", artist=wanted)
        AlbumFactory.create(title="Чужой")

        assert titles(api.get(ALBUMS, {"artist": wanted.pk})) == ["Мой"]

    def test_by_genre_ignores_case(self, api):
        AlbumFactory.create(title="Тяжёлый", genre="Heavy Metal")
        AlbumFactory.create(title="Лёгкий", genre="Pop")

        assert titles(api.get(ALBUMS, {"genre": "heavy metal"})) == ["Тяжёлый"]
        # Не подстрока: «Metal» — другой жанр.
        assert titles(api.get(ALBUMS, {"genre": "metal"})) == []

    def test_by_year(self, api):
        AlbumFactory.create(title="Семидесятый", year=1970)
        AlbumFactory.create(title="Шестьдесят пятый", year=1965)

        assert titles(api.get(ALBUMS, {"year": 1970})) == ["Семидесятый"]

    def test_by_format_lists_album_once(self, api):
        mixed = AlbumFactory.create(title="Смешанный")
        TrackFactory.create(album=mixed, track_number=1, format=AudioFormat.FLAC)
        TrackFactory.create(album=mixed, track_number=2, format=AudioFormat.FLAC)
        TrackFactory.create(album=mixed, track_number=3, format=AudioFormat.MP3)
        only_flac = AlbumFactory.create(title="Только FLAC")
        TrackFactory.create(album=only_flac, format=AudioFormat.FLAC)
        only_mp3 = AlbumFactory.create(title="Только MP3")
        TrackFactory.create(album=only_mp3, format=AudioFormat.MP3)

        flac = {a["title"]: a for a in results(api.get(ALBUMS, {"audio_format": "flac"}))}
        mp3 = {a["title"]: a for a in results(api.get(ALBUMS, {"audio_format": "mp3"}))}

        assert sorted(flac) == ["Смешанный", "Только FLAC"]
        assert sorted(mp3) == ["Смешанный", "Только MP3"]
        # Счётчик — все треки альбома, а не треки нужного формата.
        assert flac["Смешанный"]["track_count"] == 3

    def test_unknown_format_is_rejected(self, api):
        response = api.get(ALBUMS, {"audio_format": "xyz"})

        assert response.status_code == status.HTTP_400_BAD_REQUEST


class TestOrdering:
    def test_artist_sort_uses_sort_name(self, api):
        cream = ArtistFactory.create(name="Cream")
        beatles = ArtistFactory.create(name="The Beatles", sort_name="Beatles, The")
        AlbumFactory.create(title="Wheels of Fire", artist=cream)
        AlbumFactory.create(title="Abbey Road", artist=beatles)

        response = api.get(ALBUMS, {"ordering": "artist_sort"})

        assert titles(response) == ["Abbey Road", "Wheels of Fire"]

    def test_artist_sort_without_sort_name_goes_by_name_ignoring_case(self, api):
        for name in ("cream", "Beck", "ABBA"):
            AlbumFactory.create(title=name, artist=ArtistFactory.create(name=name))

        response = api.get(ALBUMS, {"ordering": "artist_sort"})

        assert titles(response) == ["ABBA", "Beck", "cream"]

    def test_artist_sort_descending(self, api):
        for name in ("Beck", "Cream"):
            AlbumFactory.create(title=name, artist=ArtistFactory.create(name=name))

        assert titles(api.get(ALBUMS, {"ordering": "-artist_sort"})) == ["Cream", "Beck"]

    def test_default_is_by_artist_year_and_title(self, api):
        cream = ArtistFactory.create(name="Cream")
        beck = ArtistFactory.create(name="Beck")
        AlbumFactory.create(title="Б", artist=cream, year=1968)
        AlbumFactory.create(title="В", artist=beck, year=1996)
        AlbumFactory.create(title="Г", artist=beck, year=1994)
        AlbumFactory.create(title="Д", artist=beck, year=1994)

        assert titles(api.get(ALBUMS)) == ["Г", "Д", "В", "Б"]

    def test_by_year(self, api):
        AlbumFactory.create(title="Поздний", year=1996)
        AlbumFactory.create(title="Ранний", year=1965)

        assert titles(api.get(ALBUMS, {"ordering": "year"})) == ["Ранний", "Поздний"]
        assert titles(api.get(ALBUMS, {"ordering": "-year"})) == ["Поздний", "Ранний"]

    def test_by_title(self, api):
        AlbumFactory.create(title="Revolver")
        AlbumFactory.create(title="Abbey Road")

        assert titles(api.get(ALBUMS, {"ordering": "title"})) == ["Abbey Road", "Revolver"]


class TestCard:
    def test_edition_and_discs(self, make_user, client_for, collection):
        user = make_user(Role.LISTENER, username="anna")
        artist = ArtistFactory.create(name="The Beatles")
        mb_id = uuid.uuid4()
        album = AlbumFactory.create(
            artist=artist,
            title="The Beatles",
            year=1968,
            genre="Rock",
            edition="2018, Apple, EU, Remastered",
            release_year=2018,
            country="XE",
            label="Apple",
            catalog_number="0602567572327",
            quality="FLAC 24-96",
            disc_total=2,
            musicbrainz_release_id=mb_id,
            path="The Beatles/1968 - The Beatles",
            has_cover=True,
            cover_embedded=True,
            added_by=user,
        )
        # Создаются вперемешку: карточка сама расставляет диски и треки по номерам.
        second = TrackFactory.create(album=album, disc_number=2, track_number=1, title="Birthday")
        last = TrackFactory.create(
            album=album, disc_number=1, track_number=2, title="Dear Prudence"
        )
        first = TrackFactory.create(
            album=album,
            disc_number=1,
            track_number=1,
            title="Back in the U.S.S.R.",
            artist_display="The Beatles",
            genre="Rock",
            duration_ms=163_000,
            format=AudioFormat.FLAC,
            sample_rate=96_000,
            bit_depth=24,
        )

        put_cover(collection, album)

        response = client_for(user).get(f"{ALBUMS}{album.pk}/")

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data.pop("created_at")
        assert data.pop("cover_url").startswith(f"http://testserver{ALBUMS}{album.pk}/cover/?sign=")
        assert data.pop("thumb_url").startswith(f"http://testserver{ALBUMS}{album.pk}/thumb/?sign=")
        discs = data.pop("discs")
        assert data == {
            "id": album.pk,
            "artist": {"id": artist.pk, "name": "The Beatles", "disambiguation": ""},
            "title": "The Beatles",
            "year": 1968,
            "genre": "Rock",
            "edition": "2018, Apple, EU, Remastered",
            "quality": "FLAC 24-96",
            "track_count": 3,
            "release_year": 2018,
            "country": "XE",
            "label": "Apple",
            "catalog_number": "0602567572327",
            "disc_total": 2,
            "musicbrainz_release_id": str(mb_id),
            "path": "The Beatles/1968 - The Beatles",
            "cover_embedded": True,
            "added_by": {"id": user.pk, "username": "anna"},
        }
        assert [(disc["number"], [t["id"] for t in disc["tracks"]]) for disc in discs] == [
            (1, [first.pk, last.pk]),
            (2, [second.pk]),
        ]
        track = discs[0]["tracks"][0]
        assert track.pop("audio_url").startswith(
            f"http://testserver/api/v1/tracks/{first.pk}/audio/?sign="
        )
        assert track == {
            "id": first.pk,
            "track_number": 1,
            "title": "Back in the U.S.S.R.",
            "artist_display": "The Beatles",
            "genre": "Rock",
            "duration_ms": 163_000,
            "duration": "2:43",
            "format": "flac",
            "quality": "FLAC 24-96",
            "playable": True,
        }

    def test_album_without_tracks_and_author(self, api):
        album = AlbumFactory.create(added_by=None)

        data = api.get(f"{ALBUMS}{album.pk}/").json()

        assert data["added_by"] is None
        assert data["discs"] == []
        assert data["track_count"] == 0

    def test_trashed_album_is_not_found(self, api):
        album = AlbumFactory.create(deleted_at=timezone.now())

        assert api.get(f"{ALBUMS}{album.pk}/").status_code == status.HTTP_404_NOT_FOUND


def sign_of(url):
    return parse_qs(urlsplit(url).query)["sign"][0]


def link(api, album, field="cover_url"):
    """Ссылка на картинку, как её отдаёт список альбомов."""
    item = next(item for item in results(api.get(ALBUMS)) if item["id"] == album.pk)
    return item[field]


def signed(path, version=0):
    """Ссылка на картинку, подписанная вручную, — без списка альбомов."""
    return f"{path}?sign={signer.sign(f'{path}:{version}')}"


def cover_path(album, name="cover"):
    return f"{ALBUMS}{album.pk}/{name}/"


def opened(response):
    return Image.open(io.BytesIO(response.content))


def set_mtime(collection, album, seconds):
    os.utime(collection / album.path / COVER_FILE, times=(seconds, seconds))


class TestLinks:
    def test_card_and_list_give_the_same_links(self, api, collection):
        album = AlbumFactory.create(has_cover=True)
        put_cover(collection, album)

        card = api.get(f"{ALBUMS}{album.pk}/").json()

        assert card["cover_url"] == link(api, album)
        assert card["thumb_url"] == link(api, album, "thumb_url")

    @pytest.mark.parametrize("has_cover", [False, True], ids=["no-cover", "file-is-gone"])
    def test_no_cover(self, api, collection, has_cover):
        album = AlbumFactory.create(has_cover=has_cover)

        assert link(api, album) is None
        assert link(api, album, "thumb_url") is None
        assert api.get(f"{ALBUMS}{album.pk}/").json()["cover_url"] is None

    def test_link_stays_while_cover_is_same(self, api, collection):
        album = AlbumFactory.create(has_cover=True)
        put_cover(collection, album)

        assert link(api, album) == link(api, album)

    def test_new_cover_new_link(self, api, collection):
        album = AlbumFactory.create(has_cover=True)
        put_cover(collection, album)
        set_mtime(collection, album, 1_700_000_000)
        before = (link(api, album), link(api, album, "thumb_url"))

        put_cover(collection, album, image_bytes(500, 500))
        set_mtime(collection, album, 1_700_000_100)

        after = (link(api, album), link(api, album, "thumb_url"))
        assert after[0] != before[0]
        assert after[1] != before[1]

    def test_albums_of_artist_have_links(self, api, collection):
        album = AlbumFactory.create(has_cover=True)
        put_cover(collection, album)

        card = api.get(f"/api/v1/artists/{album.artist_id}/").json()

        assert card["albums"][0]["cover_url"] == link(api, album)
        assert card["albums"][0]["thumb_url"] == link(api, album, "thumb_url")


class TestCover:
    def test_returns_file_as_is(self, api, api_client, collection):
        album = AlbumFactory.create(has_cover=True)
        content = put_cover(collection, album)

        response = api_client.get(link(api, album))

        assert response.status_code == status.HTTP_200_OK
        assert response["Content-Type"] == "image/jpeg"
        assert response["Cache-Control"] == CACHE_CONTROL
        assert b"".join(response.streaming_content) == content

    def test_missing_file_is_not_found(self, api_client, collection):
        album = AlbumFactory.create(has_cover=True)

        response = api_client.get(signed(cover_path(album)))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_album_without_cover_is_not_found(self, api_client, collection):
        album = AlbumFactory.create(has_cover=False)
        put_cover(collection, album)

        response = api_client.get(signed(cover_path(album)))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_trashed_album_is_not_found(self, api, api_client, collection):
        album = AlbumFactory.create(has_cover=True)
        put_cover(collection, album)
        url = link(api, album)

        album.deleted_at = timezone.now()
        album.save()

        assert api_client.get(url).status_code == status.HTTP_404_NOT_FOUND

    def test_unknown_album_is_not_found(self, api_client):
        assert api_client.get(signed(f"{ALBUMS}999999/cover/")).status_code == 404


class TestThumb:
    def test_shrunk_to_300_px(self, api, api_client, collection):
        album = AlbumFactory.create(has_cover=True)
        put_cover(collection, album, image_bytes(1200, 900))

        response = api_client.get(link(api, album, "thumb_url"))

        assert response.status_code == status.HTTP_200_OK
        assert response["Content-Type"] == "image/jpeg"
        assert response["Cache-Control"] == CACHE_CONTROL
        image = opened(response)
        assert image.format == "JPEG"
        assert image.size == (300, 225)

    def test_small_cover_is_not_enlarged(self, api, api_client, collection):
        album = AlbumFactory.create(has_cover=True)
        put_cover(collection, album, image_bytes(120, 80))

        response = api_client.get(link(api, album, "thumb_url"))

        assert opened(response).size == (120, 80)

    def test_not_an_image_is_not_found(self, api, api_client, collection):
        album = AlbumFactory.create(has_cover=True)
        put_cover(collection, album, b"not an image")

        response = api_client.get(link(api, album, "thumb_url"))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_album_without_cover_is_not_found(self, api_client, collection):
        album = AlbumFactory.create(has_cover=False)

        response = api_client.get(signed(cover_path(album, "thumb")))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_trashed_album_is_not_found(self, api, api_client, collection):
        album = AlbumFactory.create(has_cover=True)
        put_cover(collection, album)
        url = link(api, album, "thumb_url")

        album.deleted_at = timezone.now()
        album.save()

        assert api_client.get(url).status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.parametrize("name", ["cover", "thumb"])
class TestSign:
    def test_without_sign(self, api_client, collection, name):
        album = AlbumFactory.create(has_cover=True)
        put_cover(collection, album)

        response = api_client.get(cover_path(album, name))

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json() == {"detail": DENIED}

    def test_damaged_sign(self, api, api_client, collection, name):
        album = AlbumFactory.create(has_cover=True)
        put_cover(collection, album)
        url = link(api, album, f"{name}_url")

        response = api_client.get(url + "x")

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json() == {"detail": DENIED}

    def test_sign_of_other_album(self, api, api_client, collection, name):
        album, other = AlbumFactory.create_batch(2, has_cover=True)
        put_cover(collection, album)
        put_cover(collection, other)
        sign = sign_of(link(api, other, f"{name}_url"))

        response = api_client.get(cover_path(album, name), {"sign": sign})

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_sign_of_other_picture(self, api, api_client, collection, name):
        album = AlbumFactory.create(has_cover=True)
        put_cover(collection, album)
        wrong = "thumb" if name == "cover" else "cover"
        sign = sign_of(link(api, album, f"{wrong}_url"))

        response = api_client.get(cover_path(album, name), {"sign": sign})

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_old_link_opens_current_cover(self, api_client, collection, name):
        album = AlbumFactory.create(has_cover=True)
        put_cover(collection, album)

        response = api_client.get(signed(cover_path(album, name), version=12345))

        assert response.status_code == status.HTTP_200_OK


@pytest.fixture
def card_urls(collection):
    album = AlbumFactory.create(has_cover=True)
    put_cover(collection, album)
    return [ALBUMS, f"{ALBUMS}{album.pk}/"]


class TestPermissions:
    def test_listener_reads_everything(self, api, card_urls):
        for url in card_urls:
            assert api.get(url).status_code == status.HTTP_200_OK, url

    def test_user_without_roles_is_forbidden(self, make_user, client_for, card_urls):
        api = client_for(make_user())

        for url in card_urls:
            assert api.get(url).status_code == status.HTTP_403_FORBIDDEN, url

    def test_anonymous_is_unauthorized(self, api_client, card_urls):
        for url in card_urls:
            assert api_client.get(url).status_code == status.HTTP_401_UNAUTHORIZED, url
