import pytest

from apps.intake.chosen import chosen_album
from apps.intake.models import ProposalField, ProposalSource
from tests.factories import (
    ArtistFactory,
    CandidateFactory,
    CandidateTrackFactory,
    ProposalFactory,
)

pytestmark = pytest.mark.django_db


def propose(candidate, field, value, *, track=None, **extra):
    return ProposalFactory.create(
        candidate=candidate, track=track, field=field, proposed_value=value, **extra
    )


class TestAlbumFields:
    def test_selected_variant(self):
        candidate = CandidateFactory.create()
        propose(candidate, ProposalField.ALBUM, "Help!", is_selected=True, current_value="HELP")
        propose(candidate, ProposalField.ALBUM, "Help", confidence=90)

        assert chosen_album(candidate).album == "Help!"

    def test_nothing_selected_takes_value_from_file(self):
        candidate = CandidateFactory.create()
        propose(candidate, ProposalField.ALBUM, "Help!", current_value="HELP")

        assert chosen_album(candidate).album == "HELP"

    def test_selected_wins_over_file(self):
        candidate = CandidateFactory.create()
        propose(candidate, ProposalField.ALBUM, "Help!", current_value="HELP", is_selected=True)

        assert chosen_album(candidate).album == "Help!"

    def test_own_value(self):
        candidate = CandidateFactory.create()
        propose(candidate, ProposalField.ALBUM, "Help!", is_selected=False)
        propose(
            candidate,
            ProposalField.ALBUM,
            "Help! (Mono)",
            source=ProposalSource.USER,
            confidence=100,
            is_selected=True,
        )

        assert chosen_album(candidate).album == "Help! (Mono)"

    def test_blank_file_value_is_not_a_value(self):
        candidate = CandidateFactory.create()
        propose(candidate, ProposalField.ALBUM, "Help!", current_value="  ")
        propose(candidate, ProposalField.ALBUM, "Help", current_value="Help me")

        assert chosen_album(candidate).album == "Help me"

    def test_nothing_at_all(self):
        album = chosen_album(CandidateFactory.create())

        assert (album.album, album.edition, album.genre) == ("", "", "")
        assert (album.year, album.release_year) == (None, None)
        assert album.tracks == ()

    def test_every_field(self):
        candidate = CandidateFactory.create()
        values = {
            ProposalField.ALBUM: "Help!",
            ProposalField.YEAR: "1965",
            ProposalField.GENRE: "Rock",
            ProposalField.EDITION: "Remaster 2009",
            ProposalField.RELEASE_YEAR: "2009",
            ProposalField.COUNTRY: "GB",
            ProposalField.LABEL: "Parlophone",
            ProposalField.CATALOG_NUMBER: "CDP 7 46439 2",
        }
        for field, value in values.items():
            propose(candidate, field, value, is_selected=True)

        album = chosen_album(candidate)

        assert album.album == "Help!"
        assert album.year == 1965
        assert album.genre == "Rock"
        assert album.edition == "Remaster 2009"
        assert album.release_year == 2009
        assert album.country == "GB"
        assert album.label == "Parlophone"
        assert album.catalog_number == "CDP 7 46439 2"

    def test_values_are_trimmed(self):
        candidate = CandidateFactory.create()
        propose(candidate, ProposalField.ALBUM, "  Help! ", is_selected=True)

        assert chosen_album(candidate).album == "Help!"

    def test_other_candidates_do_not_leak(self):
        candidate = CandidateFactory.create()
        propose(CandidateFactory.create(), ProposalField.ALBUM, "Other", is_selected=True)

        assert chosen_album(candidate).album == ""


class TestYear:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("1965", 1965),
            ("1965-03-01", 1965),
            ("12.03.1965", 1965),
            ("", None),
            ("unknown", None),
            ("65", None),
            ("19650301", None),
            ("0000", None),
            ("3000", None),
        ],
    )
    def test_parsing(self, text, expected):
        candidate = CandidateFactory.create()
        propose(candidate, ProposalField.YEAR, "x", current_value=text)

        assert chosen_album(candidate).year == expected

    def test_year_comes_from_selected_variant(self):
        candidate = CandidateFactory.create()
        propose(candidate, ProposalField.YEAR, "1965", current_value="1966", is_selected=True)

        assert chosen_album(candidate).year == 1965


class TestArtist:
    def test_existing_artist(self):
        artist = ArtistFactory.create(name="The Beatles", disambiguation="UK")
        candidate = CandidateFactory.create(chosen_artist=artist, new_artist_name="Other")

        # В имени папки без уточнения: оно нужно только словарю.
        assert chosen_album(candidate).artist == "The Beatles"

    def test_new_artist(self):
        candidate = CandidateFactory.create(new_artist_name="Мельница")

        assert chosen_album(candidate).artist == "Мельница"

    def test_no_artist(self):
        assert chosen_album(CandidateFactory.create()).artist == ""


class TestTracks:
    def test_values_of_each_track(self):
        candidate = CandidateFactory.create()
        first = CandidateTrackFactory.create(candidate=candidate, disc_number=1, track_number=1)
        second = CandidateTrackFactory.create(candidate=candidate, disc_number=2, track_number=5)
        propose(candidate, ProposalField.TRACK_TITLE, "Help!", track=first, is_selected=True)
        propose(candidate, ProposalField.TRACK_ARTIST, "Beatles", track=first, is_selected=True)
        propose(candidate, ProposalField.TRACK_GENRE, "Pop", track=first, current_value="Rock")
        propose(candidate, ProposalField.TRACK_TITLE, "Yesterday", track=second, current_value="Y")

        tracks = chosen_album(candidate).tracks

        assert [(t.id, t.disc_number, t.track_number) for t in tracks] == [
            (first.pk, 1, 1),
            (second.pk, 2, 5),
        ]
        assert (tracks[0].title, tracks[0].artist, tracks[0].genre) == ("Help!", "Beatles", "Rock")
        assert (tracks[1].title, tracks[1].artist, tracks[1].genre) == ("Y", "", "")
        assert tracks[0].source == first

    def test_track_without_number(self):
        candidate = CandidateFactory.create()
        CandidateTrackFactory.create(candidate=candidate, track_number=None)

        assert chosen_album(candidate).tracks[0].track_number is None

    def test_track_fields_do_not_mix_with_album_fields(self):
        candidate = CandidateFactory.create()
        track = CandidateTrackFactory.create(candidate=candidate)
        propose(candidate, ProposalField.TRACK_TITLE, "Yesterday", track=track, is_selected=True)

        album = chosen_album(candidate)

        assert album.album == ""
        assert album.tracks[0].title == "Yesterday"

    def test_two_queries_whatever_the_size(self, django_assert_num_queries):
        candidate = CandidateFactory.create(chosen_artist=ArtistFactory.create())
        for number in range(1, 6):
            track = CandidateTrackFactory.create(candidate=candidate, track_number=number)
            propose(candidate, ProposalField.TRACK_TITLE, f"T{number}", track=track)
        candidate = type(candidate).objects.select_related("chosen_artist").get(pk=candidate.pk)

        with django_assert_num_queries(2):
            chosen_album(candidate)


class TestHasNames:
    def test_everything_named(self):
        candidate = CandidateFactory.create(new_artist_name="Мельница")
        track = CandidateTrackFactory.create(candidate=candidate)
        propose(candidate, ProposalField.ALBUM, "Help!", is_selected=True)
        propose(candidate, ProposalField.TRACK_TITLE, "Yesterday", track=track, is_selected=True)

        assert chosen_album(candidate).has_names

    @pytest.mark.parametrize("missing", ["artist", "album", "title"])
    def test_something_missing(self, missing):
        candidate = CandidateFactory.create(new_artist_name="" if missing == "artist" else "A")
        track = CandidateTrackFactory.create(candidate=candidate)
        if missing != "album":
            propose(candidate, ProposalField.ALBUM, "Help!", is_selected=True)
        if missing != "title":
            propose(
                candidate, ProposalField.TRACK_TITLE, "Yesterday", track=track, is_selected=True
            )

        assert not chosen_album(candidate).has_names
