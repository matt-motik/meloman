import factory
from factory.django import DjangoModelFactory, Password

from apps.catalog.models import Album, Artist, ArtistAlias, AudioFormat, Track, TrackArtist
from apps.intake.models import (
    Candidate,
    CandidateCover,
    CandidateTrack,
    CoverSource,
    Proposal,
    ProposalField,
    ProposalSource,
)
from apps.reports.models import Report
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


class CandidateFactory(DjangoModelFactory[Candidate]):
    class Meta:
        model = Candidate

    path = factory.Sequence(lambda n: f"Incoming album {n}")
    source = factory.LazyAttribute(lambda candidate: candidate.path.split("/")[0])


class CandidateTrackFactory(DjangoModelFactory[CandidateTrack]):
    class Meta:
        model = CandidateTrack

    candidate = factory.SubFactory(CandidateFactory)
    path = factory.Sequence(lambda n: f"Incoming album/{n:02} - Track.flac")
    track_number = factory.Sequence(lambda n: n + 1)
    duration_ms = 180_000
    format = AudioFormat.FLAC
    sample_rate = 44_100
    bit_depth = 16
    file_size = 30_000_000


class CandidateCoverFactory(DjangoModelFactory[CandidateCover]):
    class Meta:
        model = CandidateCover

    candidate = factory.SubFactory(CandidateFactory)
    source = CoverSource.FOLDER
    path = factory.Sequence(lambda n: f"Incoming album/cover{n}.jpg")
    width = 600
    height = 600
    file_size = 40_000


class ProposalFactory(DjangoModelFactory[Proposal]):
    class Meta:
        model = Proposal

    candidate = factory.SubFactory(CandidateFactory)
    field = ProposalField.ARTIST
    proposed_value = "The Beatles"
    source = ProposalSource.TAG
    confidence = 80


class ReportFactory(DjangoModelFactory[Report]):
    class Meta:
        model = Report

    album = factory.SubFactory(AlbumFactory)
    author = factory.SubFactory(UserFactory)
    description = "Опечатка в названии"
