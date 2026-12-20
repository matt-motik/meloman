import uuid

import pytest

from apps.audio.writer import TagValues
from apps.intake.chosen import chosen_album
from apps.intake.models import ProposalField
from apps.intake.tagging import track_tags
from tests.factories import (
    ArtistFactory,
    CandidateFactory,
    CandidateTrackFactory,
    ProposalFactory,
)

pytestmark = pytest.mark.django_db

RELEASE_ID = "0b1f0c42-5a2a-4c4b-9e3b-1d2f9c0d1e2f"


def choose(candidate, field, value, *, track=None):
    ProposalFactory.create(
        candidate=candidate, track=track, field=field, proposed_value=value, is_selected=True
    )


def tags_of(candidate, **options):
    return track_tags(candidate, chosen_album(candidate), **options)


class TestValues:
    def test_every_field(self):
        artist = ArtistFactory.create(name="The Beatles", sort_name="Beatles, The")
        candidate = CandidateFactory.create(
            chosen_artist=artist, musicbrainz_release_id=uuid.UUID(RELEASE_ID)
        )
        track = CandidateTrackFactory.create(candidate=candidate, disc_number=1, track_number=2)
        for field, value in {
            ProposalField.ALBUM: "Help!",
            ProposalField.YEAR: "1965",
            ProposalField.GENRE: "Rock",
            ProposalField.RELEASE_YEAR: "2009",
            ProposalField.COUNTRY: "GB",
            ProposalField.LABEL: "Parlophone",
            ProposalField.CATALOG_NUMBER: "CDP 7 46439 2",
        }.items():
            choose(candidate, field, value)
        choose(candidate, ProposalField.TRACK_TITLE, "Help!", track=track)
        choose(candidate, ProposalField.TRACK_ARTIST, "Beatles", track=track)
        choose(candidate, ProposalField.TRACK_GENRE, "Pop", track=track)

        assert tags_of(candidate) == {
            track.pk: TagValues(
                artist="Beatles",
                album_artist="The Beatles",
                album_artist_sort="Beatles, The",
                album="Help!",
                title="Help!",
                track_number=2,
                track_total=1,
                disc_number=1,
                disc_total=1,
                genre="Pop",
                year=1965,
                release_year=2009,
                country="GB",
                label="Parlophone",
                catalog_number="CDP 7 46439 2",
                musicbrainz_album_id=RELEASE_ID,
            )
        }

    def test_nothing_chosen(self):
        track = CandidateTrackFactory.create(track_number=None)

        values = tags_of(track.candidate)[track.pk]

        assert values.track_number is None
        assert (values.year, values.release_year) == (None, None)
        assert (values.album, values.title, values.genre, values.label) == ("", "", "", "")

    def test_keys_are_track_ids(self):
        candidate = CandidateFactory.create()
        tracks = CandidateTrackFactory.create_batch(3, candidate=candidate)

        assert set(tags_of(candidate)) == {track.pk for track in tracks}

    def test_other_candidates_tracks_ignored(self):
        candidate = CandidateFactory.create()
        CandidateTrackFactory.create(candidate=candidate)
        CandidateTrackFactory.create()

        assert len(tags_of(candidate)) == 1


class TestTotals:
    def test_tracks_on_each_disc(self):
        candidate = CandidateFactory.create()
        first = [
            CandidateTrackFactory.create(candidate=candidate, disc_number=1, track_number=n)
            for n in (1, 2, 3)
        ]
        second = [
            CandidateTrackFactory.create(candidate=candidate, disc_number=2, track_number=n)
            for n in (1, 2)
        ]

        tags = tags_of(candidate)

        assert [tags[track.pk].track_total for track in first] == [3, 3, 3]
        assert [tags[track.pk].track_total for track in second] == [2, 2]
        assert {tag.disc_total for tag in tags.values()} == {2}
        assert [tags[track.pk].disc_number for track in (first[0], second[0])] == [1, 2]

    def test_track_without_number_is_counted(self):
        candidate = CandidateFactory.create()
        CandidateTrackFactory.create(candidate=candidate, track_number=1)
        bonus = CandidateTrackFactory.create(candidate=candidate, track_number=None)

        assert tags_of(candidate)[bonus.pk].track_total == 2

    def test_discs_counted_by_distinct_numbers(self):
        candidate = CandidateFactory.create()
        for disc in (1, 3):
            CandidateTrackFactory.create(candidate=candidate, disc_number=disc, track_number=1)

        assert {tag.disc_total for tag in tags_of(candidate).values()} == {2}

    def test_disc_total_given_by_caller(self):
        candidate = CandidateFactory.create()
        CandidateTrackFactory.create(candidate=candidate, disc_number=3, track_number=1)

        assert {tag.disc_total for tag in tags_of(candidate, disc_total=4).values()} == {4}


class TestFallbacks:
    def test_track_artist_and_genre_from_album(self):
        candidate = CandidateFactory.create(new_artist_name="Мельница")
        track = CandidateTrackFactory.create(candidate=candidate)
        choose(candidate, ProposalField.GENRE, "Folk Rock")

        values = tags_of(candidate)[track.pk]

        assert values.artist == "Мельница"
        assert values.album_artist == "Мельница"
        assert values.genre == "Folk Rock"

    def test_own_track_artist_and_genre(self):
        candidate = CandidateFactory.create(new_artist_name="Мельница")
        track = CandidateTrackFactory.create(candidate=candidate)
        choose(candidate, ProposalField.GENRE, "Folk Rock")
        choose(candidate, ProposalField.TRACK_ARTIST, "Хелависа", track=track)
        choose(candidate, ProposalField.TRACK_GENRE, "Folk", track=track)

        values = tags_of(candidate)[track.pk]

        assert (values.artist, values.album_artist) == ("Хелависа", "Мельница")
        assert values.genre == "Folk"


class TestArtistSort:
    def test_dictionary_artist_with_sort_name(self):
        artist = ArtistFactory.create(name="The Beatles", sort_name="Beatles, The")
        track = CandidateTrackFactory.create(
            candidate=CandidateFactory.create(chosen_artist=artist)
        )

        assert tags_of(track.candidate)[track.pk].album_artist_sort == "Beatles, The"

    def test_dictionary_artist_without_sort_name(self):
        artist = ArtistFactory.create(name="Мельница", sort_name="")
        track = CandidateTrackFactory.create(
            candidate=CandidateFactory.create(chosen_artist=artist)
        )

        assert tags_of(track.candidate)[track.pk].album_artist_sort == ""

    def test_new_artist_has_no_sort_name(self):
        track = CandidateTrackFactory.create(
            candidate=CandidateFactory.create(new_artist_name="Мельница")
        )

        values = tags_of(track.candidate)[track.pk]

        assert values.album_artist == "Мельница"
        assert values.album_artist_sort == ""


class TestMusicBrainz:
    def test_release_id(self):
        candidate = CandidateFactory.create(musicbrainz_release_id=uuid.UUID(RELEASE_ID))
        track = CandidateTrackFactory.create(candidate=candidate)

        assert tags_of(candidate)[track.pk].musicbrainz_album_id == RELEASE_ID

    def test_no_release(self):
        track = CandidateTrackFactory.create()

        assert tags_of(track.candidate)[track.pk].musicbrainz_album_id == ""
