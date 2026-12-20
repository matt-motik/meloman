import pytest
from django.utils import timezone

from apps.catalog.artists import artist_album_ids, rename_artist
from apps.catalog.models import ArtistAlias
from tests.factories import (
    AlbumFactory,
    ArtistAliasFactory,
    ArtistFactory,
    TrackArtistFactory,
    TrackFactory,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def beatles():
    return ArtistFactory.create(name="Beatles")


def rename(artist, name):
    """Переименовывает так же, как вью: сохраняет и вызывает логику переименования."""
    old_name = artist.name
    artist.name = name
    artist.save()
    return rename_artist(artist, old_name)


def credit(album, display, *artists):
    """Трек альбома с исполнителями по порядку."""
    track = TrackFactory.create(album=album, artist_display=display)
    for position, artist in enumerate(artists):
        TrackArtistFactory.create(track=track, artist=artist, position=position)
    return track


def display_of(track):
    track.refresh_from_db()
    return track.artist_display


class TestAlias:
    def test_old_name_becomes_an_alias(self, beatles):
        rename(beatles, "Fab Four")

        alias = ArtistAlias.objects.get()
        assert (alias.artist, alias.name, alias.name_key) == (beatles, "Beatles", "beatles")

    @pytest.mark.parametrize(
        ("old", "new"),
        [
            ("Beatles", "The Beatles"),
            ("BEATLES", "Beatles"),
            ("Simon & Garfunkel", "Simon and Garfunkel"),
        ],
    )
    def test_not_needed_when_the_key_is_the_same(self, old, new):
        artist = ArtistFactory.create(name=old)

        rename(artist, new)

        assert not ArtistAlias.objects.exists()

    @pytest.mark.parametrize("spelling", ["Beatles", "BEATLES"])
    def test_not_added_when_the_spelling_is_an_alias_already(self, beatles, spelling):
        other = ArtistFactory.create(name="Mersey Beat")
        alias = ArtistAliasFactory.create(artist=other, name=spelling)

        rename(beatles, "Fab Four")

        assert list(ArtistAlias.objects.all()) == [alias]

    def test_not_duplicated_when_it_is_an_alias_of_the_same_artist(self, beatles):
        ArtistAliasFactory.create(artist=beatles, name="Beatles")

        rename(beatles, "Fab Four")

        assert ArtistAlias.objects.count() == 1


class TestTracks:
    def test_exact_old_name_is_replaced(self, beatles):
        album = AlbumFactory.create(artist=beatles)
        same = credit(album, "Beatles", beatles)
        other = credit(album, "Beatles, The", beatles)
        feat = credit(album, "Beatles feat. Billy Preston", beatles)

        rename(beatles, "Fab Four")

        assert display_of(same) == "Fab Four"
        assert display_of(other) == "Beatles, The"
        assert display_of(feat) == "Beatles feat. Billy Preston"

    def test_only_tracks_of_this_artist(self, beatles):
        stranger = credit(AlbumFactory.create(), "Beatles", ArtistFactory.create())

        rename(beatles, "Fab Four")

        assert display_of(stranger) == "Beatles"

    def test_track_on_another_album_with_the_artist_credited(self, beatles):
        album = AlbumFactory.create(artist=ArtistFactory.create(name="Various"))
        track = credit(album, "Beatles", album.artist, beatles)

        rename(beatles, "Fab Four")

        assert display_of(track) == "Fab Four"

    def test_key_does_not_change_but_the_spelling_does(self, beatles):
        track = credit(AlbumFactory.create(artist=beatles), "Beatles", beatles)

        rename(beatles, "The Beatles")

        assert display_of(track) == "The Beatles"


class TestAlbums:
    def test_albums_of_the_artist_and_of_the_renamed_tracks(self, beatles):
        own = AlbumFactory.create(artist=beatles)
        credit(own, "Beatles, The", beatles)
        various = AlbumFactory.create()
        credit(various, "Beatles", various.artist, beatles)
        untouched = AlbumFactory.create()
        credit(untouched, "Beatles feat. Billy Preston", untouched.artist, beatles)

        assert rename(beatles, "Fab Four") == {own.pk, various.pk}

    def test_trashed_albums_are_skipped_but_their_tracks_are_renamed(self, beatles):
        album = AlbumFactory.create(artist=beatles, deleted_at=timezone.now())
        track = credit(album, "Beatles", beatles)
        various = AlbumFactory.create(deleted_at=timezone.now())
        stray = credit(various, "Beatles", various.artist, beatles)

        assert rename(beatles, "Fab Four") == set()
        assert display_of(track) == display_of(stray) == "Fab Four"

    def test_artist_without_albums(self, beatles):
        assert rename(beatles, "Fab Four") == set()


class TestArtistAlbumIds:
    def test_active_albums_only(self, beatles):
        album = AlbumFactory.create(artist=beatles)
        AlbumFactory.create(artist=beatles, deleted_at=timezone.now())
        AlbumFactory.create()

        assert artist_album_ids(beatles) == {album.pk}
