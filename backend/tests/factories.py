import factory
from factory.django import DjangoModelFactory, Password

from apps.catalog.models import Album, Artist, ArtistAlias, AudioFormat, Track, TrackArtist
from apps.users.models import User

DEFAULT_PASSWORD = "test-password"


class UserFactory(DjangoModelFactory[User]):
    class Meta:
        model = User
        skip_postgeneration_save = True

    username = factory.Sequence(lambda n: f"user{n}")
    email = factory.LazyAttribute(lambda user: f"{user.username}@example.com")
    password = Password(DEFAULT_PASSWORD)


class ArtistFactory(DjangoModelFactory[Artist]):
    class Meta:
        model = Artist

    name = factory.Sequence(lambda n: f"Artist {n}")


class ArtistAliasFactory(DjangoModelFactory[ArtistAlias]):
    class Meta:
        model = ArtistAlias

    artist = factory.SubFactory(ArtistFactory)
    name = factory.Sequence(lambda n: f"Alias {n}")


class AlbumFactory(DjangoModelFactory[Album]):
    class Meta:
        model = Album

    artist = factory.SubFactory(ArtistFactory)
    title = factory.Sequence(lambda n: f"Album {n}")
    year = 1965
    path = factory.LazyAttribute(lambda album: f"{album.artist.name}/{album.year} - {album.title}")


class TrackFactory(DjangoModelFactory[Track]):
    class Meta:
        model = Track

    album = factory.SubFactory(AlbumFactory)
    track_number = factory.Sequence(lambda n: n + 1)
    title = factory.Sequence(lambda n: f"Track {n}")
    duration_ms = 180_000
    format = AudioFormat.FLAC
    sample_rate = 44_100
    bit_depth = 16
    file_size = 30_000_000
    path = factory.LazyAttribute(
        lambda track: f"{track.album.path}/{track.track_number:02} - {track.title}.flac"
    )


class TrackArtistFactory(DjangoModelFactory[TrackArtist]):
    class Meta:
        model = TrackArtist

    track = factory.SubFactory(TrackFactory)
    artist = factory.SubFactory(ArtistFactory)
    position = 0
