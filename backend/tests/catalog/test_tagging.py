import io
import uuid

import pytest
from PIL import Image

from apps.audio.writer import TagValues
from apps.catalog.tagging import album_tags
from apps.core.models import ServiceSettings
from apps.intake.covers import COVER_FILE, CoverError
from tests.factories import AlbumFactory, ArtistFactory, TrackFactory
from tests.images import image_bytes

pytestmark = pytest.mark.django_db


@pytest.fixture
def collection(tmp_path):
    service = ServiceSettings.load()
    service.collection_path = str(tmp_path)
    service.save()
    return tmp_path


@pytest.fixture
def album():
    return AlbumFactory.create(
        artist=ArtistFactory.create(name="The Beatles", sort_name="Beatles, The"),
        title="Help!",
        year=1965,
        genre="Rock",
    )


def put_cover(collection, album, content):
    file = collection / album.path / COVER_FILE
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(content)


class TestAlbumTags:
    def test_values_come_from_the_records(self, album):
        release = uuid.uuid4()
        album.edition = "Remaster 2009"
        album.release_year = 2009
        album.country = "GB"
        album.label = "Parlophone"
        album.catalog_number = "PCS 3071"
        album.musicbrainz_release_id = release
        album.save()
        track = TrackFactory.create(
            album=album,
            disc_number=1,
            track_number=3,
            title="Ticket to Ride",
            artist_display="The Beatles feat. Someone",
            genre="Pop",
        )

        assert album_tags(album) == {
            track.pk: TagValues(
                artist="The Beatles feat. Someone",
                album_artist="The Beatles",
                album_artist_sort="Beatles, The",
                album="Help!",
                title="Ticket to Ride",
                track_number=3,
                track_total=1,
                disc_number=1,
                disc_total=1,
                genre="Pop",
                year=1965,
                release_year=2009,
                country="GB",
                label="Parlophone",
                catalog_number="PCS 3071",
                musicbrainz_album_id=str(release),
                picture=None,
            )
        }

    def test_artist_and_genre_fall_back_to_the_album(self, album):
        track = TrackFactory.create(album=album, artist_display="", genre="")

        tags = album_tags(album)[track.pk]

        assert (tags.artist, tags.genre) == ("The Beatles", "Rock")

    def test_empty_values(self):
        album = AlbumFactory.create(year=None)
        track = TrackFactory.create(album=album)

        tags = album_tags(album)[track.pk]

        assert (tags.album_artist_sort, tags.year, tags.musicbrainz_album_id) == ("", None, "")

    def test_totals_count_tracks_on_the_disc_and_discs_of_the_album(self, album):
        first = TrackFactory.create(album=album, disc_number=1, track_number=1)
        second = TrackFactory.create(album=album, disc_number=1, track_number=2)
        third = TrackFactory.create(album=album, disc_number=2, track_number=1)
        # Число дисков в самой записи устарело, а теги считаются по трекам.
        album.disc_total = 1
        album.save()

        tags = album_tags(album)

        assert [
            (tags[track.pk].track_total, tags[track.pk].disc_total)
            for track in (first, second, third)
        ] == [(2, 2), (2, 2), (1, 2)]

    def test_album_without_tracks(self, album):
        assert album_tags(album) == {}


class TestPicture:
    def test_embedded_cover_is_written_to_every_track(self, album, collection):
        content = image_bytes(600, 400)
        put_cover(collection, album, content)
        album.cover_embedded = True
        tracks = [TrackFactory.create(album=album, track_number=n) for n in (1, 2)]

        tags = album_tags(album)

        assert [tags[track.pk].picture for track in tracks] == [content, content]

    def test_large_cover_is_shrunk(self, album, collection):
        put_cover(collection, album, image_bytes(2000, 1500))
        album.cover_embedded = True
        track = TrackFactory.create(album=album)

        picture = album_tags(album)[track.pk].picture

        assert picture is not None
        assert max(Image.open(io.BytesIO(picture)).size) == 1000

    def test_cover_stays_out_of_the_files_unless_it_was_embedded(self, album, collection):
        put_cover(collection, album, image_bytes())
        track = TrackFactory.create(album=album)

        assert album_tags(album)[track.pk].picture is None

    def test_no_picture_when_the_file_is_gone(self, album, collection):
        album.cover_embedded = True
        track = TrackFactory.create(album=album)

        assert album_tags(album)[track.pk].picture is None

    def test_unreadable_cover(self, album, collection):
        put_cover(collection, album, b"not an image")
        album.cover_embedded = True
        TrackFactory.create(album=album)

        with pytest.raises(CoverError):
            album_tags(album)
