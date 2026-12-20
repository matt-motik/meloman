import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.utils import timezone

from apps.catalog.models import Album, Artist, AudioFormat, Track
from tests.factories import (
    AlbumFactory,
    ArtistAliasFactory,
    ArtistFactory,
    TrackArtistFactory,
    TrackFactory,
)

pytestmark = pytest.mark.django_db


def assert_integrity_error(create):
    # Без отдельной транзакции ошибка базы сломала бы всю транзакцию теста.
    with pytest.raises(IntegrityError), transaction.atomic():
        create()


class TestArtist:
    def test_same_name_in_other_case_rejected(self):
        ArtistFactory.create(name="Beck")

        assert_integrity_error(lambda: ArtistFactory.create(name="BECK"))

    def test_same_name_with_disambiguation_allowed(self):
        ArtistFactory.create(name="Beck")
        ArtistFactory.create(name="Beck", disambiguation="американский музыкант")

        assert Artist.objects.filter(name="Beck").count() == 2

    def test_str_includes_disambiguation(self):
        artist = ArtistFactory.build(name="Beck", disambiguation="американский музыкант")

        assert str(artist) == "Beck (американский музыкант)"

    def test_str_without_disambiguation(self):
        assert str(ArtistFactory.build(name="The Beatles")) == "The Beatles"

    def test_active_and_trashed(self):
        active = ArtistFactory.create()
        trashed = ArtistFactory.create(deleted_at=timezone.now())

        assert list(Artist.objects.active()) == [active]
        assert list(Artist.objects.trashed()) == [trashed]

    def test_artist_with_albums_cannot_be_deleted(self):
        album = AlbumFactory.create()

        with pytest.raises(ProtectedError):
            album.artist.delete()


class TestArtistAlias:
    def test_alias_unique_ignoring_case(self):
        ArtistAliasFactory.create(name="Beatles")

        assert_integrity_error(lambda: ArtistAliasFactory.create(name="BEATLES"))

    def test_str(self):
        assert str(ArtistAliasFactory.build(name="Beatles")) == "Beatles"


class TestAlbum:
    def test_same_album_twice_rejected(self):
        album = AlbumFactory.create(title="Help!")

        assert_integrity_error(
            lambda: AlbumFactory.create(artist=album.artist, title="HELP!", path="other")
        )

    def test_other_edition_allowed(self):
        album = AlbumFactory.create(title="Help!")
        AlbumFactory.create(
            artist=album.artist, title="Help!", edition="Remaster 2009", path="remaster"
        )

        assert album.artist.albums.count() == 2

    def test_other_quality_allowed(self):
        album = AlbumFactory.create(title="Risk", quality="FLAC 16-44")
        AlbumFactory.create(artist=album.artist, title="Risk", quality="FLAC 24-192", path="hires")

        assert album.artist.albums.count() == 2

    def test_same_edition_and_quality_rejected(self):
        album = AlbumFactory.create(title="Risk", edition="Japan", quality="FLAC 16-44")

        assert_integrity_error(
            lambda: AlbumFactory.create(
                artist=album.artist,
                title="Risk",
                edition="Japan",
                quality="FLAC 16-44",
                path="copy",
            )
        )

    def test_release_year_out_of_range_rejected_by_database(self):
        assert_integrity_error(lambda: AlbumFactory.create(release_year=999))

    def test_same_album_allowed_when_old_one_in_trash(self):
        album = AlbumFactory.create(title="Help!", deleted_at=timezone.now())
        AlbumFactory.create(artist=album.artist, title="Help!", path="new")

        assert Album.objects.active().count() == 1
        assert Album.objects.trashed().count() == 1

    def test_same_path_rejected_while_both_albums_are_active(self):
        album = AlbumFactory.create(path="The Beatles/Help!")

        assert_integrity_error(
            lambda: AlbumFactory.create(path=album.path, title="Rubber Soul", artist=album.artist)
        )

    def test_same_path_allowed_when_old_album_in_trash(self):
        old = AlbumFactory.create(path="The Beatles/Help!", deleted_at=timezone.now())
        new = AlbumFactory.create(path=old.path)

        assert list(Album.objects.active()) == [new]
        assert list(Album.objects.trashed()) == [old]

    def test_year_out_of_range_rejected_by_database(self):
        assert_integrity_error(lambda: AlbumFactory.create(year=3000))

    def test_year_out_of_range_rejected_by_validation(self):
        album = AlbumFactory.build(year=999)

        with pytest.raises(ValidationError) as error:
            album.full_clean(exclude=["artist"])

        assert "year" in error.value.message_dict

    def test_str(self):
        artist = ArtistFactory.build(name="The Beatles")
        album = AlbumFactory.build(artist=artist, title="Help!", year=1965, edition="Remaster 2009")

        assert str(album) == "The Beatles — Help! (1965) [Remaster 2009]"

    def test_str_without_year(self):
        artist = ArtistFactory.build(name="The Beatles")
        album = AlbumFactory.build(artist=artist, title="Help!", year=None)

        assert str(album) == "The Beatles — Help!"


class TestTrack:
    def test_same_position_in_album_rejected(self):
        track = TrackFactory.create(track_number=1)

        assert_integrity_error(
            lambda: TrackFactory.create(album=track.album, track_number=1, path="other.flac")
        )

    def test_same_number_on_other_disc_allowed(self):
        track = TrackFactory.create(track_number=1)
        TrackFactory.create(album=track.album, disc_number=2, track_number=1)

        assert track.album.tracks.count() == 2

    def test_same_path_allowed(self):
        # Трек альбома из корзины хранит прежний путь, а на нём лежит новый альбом.
        track = TrackFactory.create(path="The Beatles/Help!/01.flac")
        other = TrackFactory.create(path=track.path)

        assert Track.objects.filter(path=track.path).count() == 2
        assert other.album != track.album

    def test_disc_zero_rejected(self):
        assert_integrity_error(lambda: TrackFactory.create(disc_number=0))

    def test_cue_end_before_start_rejected(self):
        assert_integrity_error(lambda: TrackFactory.create(cue_start_ms=60_000, cue_end_ms=30_000))

    @pytest.mark.parametrize(
        ("audio_format", "sample_rate", "bit_depth", "bitrate", "expected"),
        [
            (AudioFormat.FLAC, 44_100, 16, None, "FLAC 16-44"),
            (AudioFormat.FLAC, 192_000, 24, None, "FLAC 24-192"),
            (AudioFormat.ALAC, 96_000, 24, None, "ALAC 24-96"),
            (AudioFormat.WAVPACK, 88_200, 24, None, "WV 24-88"),
            (AudioFormat.DSF, 2_822_400, None, None, "DSD64"),
            (AudioFormat.DFF, 11_289_600, None, None, "DSD256"),
            (AudioFormat.MP3, 44_100, None, 320, "MP3 320"),
            (AudioFormat.OPUS, 48_000, None, 160, "Opus 160"),
            (AudioFormat.VORBIS, 44_100, None, None, "OGG"),
        ],
    )
    def test_quality(self, audio_format, sample_rate, bit_depth, bitrate, expected):
        track = TrackFactory.build(
            format=audio_format, sample_rate=sample_rate, bit_depth=bit_depth, bitrate=bitrate
        )

        assert track.quality == expected

    def test_quality_of_empty_row(self):
        # Admin показывает качество и для пустой строки-шаблона инлайна.
        assert Track().quality == ""

    @pytest.mark.parametrize(
        ("audio_format", "playable"),
        [
            (AudioFormat.FLAC, True),
            (AudioFormat.WAV, True),
            (AudioFormat.MP3, True),
            (AudioFormat.AAC, True),
            (AudioFormat.VORBIS, True),
            (AudioFormat.OPUS, True),
            (AudioFormat.ALAC, False),
            (AudioFormat.AIFF, False),
            (AudioFormat.APE, False),
            (AudioFormat.WAVPACK, False),
            (AudioFormat.DSF, False),
            (AudioFormat.DFF, False),
        ],
    )
    def test_playable(self, audio_format, playable):
        assert TrackFactory.build(format=audio_format).playable is playable

    def test_playable_of_empty_row(self):
        assert Track().playable is False

    def test_str(self):
        track = TrackFactory.build(disc_number=2, track_number=3, title="Yesterday")

        assert str(track) == "2-03. Yesterday"


class TestTrackArtist:
    def test_artists_in_order(self):
        track = TrackFactory.create()
        daft_punk = ArtistFactory.create(name="Daft Punk")
        pharrell = ArtistFactory.create(name="Pharrell Williams")
        TrackArtistFactory.create(track=track, artist=pharrell, position=1)
        TrackArtistFactory.create(track=track, artist=daft_punk, position=0)

        names = [link.artist.name for link in track.artist_links.all()]

        assert names == ["Daft Punk", "Pharrell Williams"]
        assert set(track.artists.all()) == {daft_punk, pharrell}

    def test_same_position_twice_rejected(self):
        link = TrackArtistFactory.create(position=0)

        assert_integrity_error(lambda: TrackArtistFactory.create(track=link.track, position=0))

    def test_same_artist_twice_rejected(self):
        link = TrackArtistFactory.create(position=0)

        assert_integrity_error(
            lambda: TrackArtistFactory.create(track=link.track, artist=link.artist, position=1)
        )

    def test_artist_used_in_track_cannot_be_deleted(self):
        link = TrackArtistFactory.create()

        with pytest.raises(ProtectedError):
            link.artist.delete()

    def test_str(self):
        link = TrackArtistFactory.build(artist=ArtistFactory.build(name="Daft Punk"), position=0)

        assert str(link) == "0. Daft Punk"


@pytest.mark.parametrize(
    ("duration_ms", "expected"),
    [(0, "0:00"), (205_400, "3:25"), (59_600, "1:00"), (3_727_000, "1:02:07")],
)
def test_duration_for_people(duration_ms, expected):
    assert TrackFactory.build(duration_ms=duration_ms).duration == expected
