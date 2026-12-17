import uuid

import pytest
from django.utils import timezone

from apps.intake.collection import albums_like, collection_albums
from apps.intake.models import ProposalField
from tests.factories import (
    AlbumFactory,
    ArtistAliasFactory,
    ArtistFactory,
    CandidateFactory,
    ProposalFactory,
)

pytestmark = pytest.mark.django_db

RELEASE_ID = "11111111-2222-3333-4444-555555555555"


@pytest.fixture
def megadeth():
    return ArtistFactory.create(name="Megadeth")


def titles(albums) -> list[str]:
    return [album.title for album in albums]


class TestAlbumsLike:
    def test_other_editions_and_quality_side_by_side(self, megadeth):
        AlbumFactory.create(
            artist=megadeth, title="Risk", edition="Japan", country="JP", quality="FLAC 16-44"
        )
        AlbumFactory.create(
            artist=megadeth, title="Risk", edition="EU, Remastered", path="eu", quality="FLAC 16-44"
        )
        AlbumFactory.create(
            artist=megadeth, title="Risk", edition="Japan", path="hires", quality="FLAC 24-192"
        )

        albums = albums_like("Megadeth", "Risk")

        assert len(albums) == 3
        assert {a.quality for a in albums} == {"FLAC 16-44", "FLAC 24-192"}
        japan = next(a for a in albums if a.country == "JP")
        assert japan.artist == "Megadeth"
        assert japan.edition == "Japan"
        assert japan.similarity == 1.0
        assert not japan.same_release

    def test_title_with_tail_in_brackets(self, megadeth):
        AlbumFactory.create(artist=megadeth, title="Risk (Remastered)")

        assert titles(albums_like("Megadeth", "Risk")) == ["Risk (Remastered)"]

    def test_candidate_title_tail_ignored(self, megadeth):
        AlbumFactory.create(artist=megadeth, title="Risk")

        albums = albums_like("Megadeth", "Risk (1999 Toshiba / EMI, TOCP-65272, Japan)")

        assert titles(albums) == ["Risk"]

    def test_other_title_not_listed(self, megadeth):
        AlbumFactory.create(artist=megadeth, title="Rust In Peace")

        assert albums_like("Megadeth", "Risk") == []

    def test_trashed_album_not_listed(self, megadeth):
        AlbumFactory.create(artist=megadeth, title="Risk", deleted_at=timezone.now())

        assert albums_like("Megadeth", "Risk") == []

    def test_other_artist_not_listed(self, megadeth):
        AlbumFactory.create(artist=ArtistFactory.create(name="Metallica"), title="Risk")

        assert albums_like("Megadeth", "Risk") == []

    def test_artist_by_key_and_alias(self, megadeth):
        ArtistAliasFactory.create(artist=megadeth, name="Мегадэт")
        AlbumFactory.create(artist=megadeth, title="Risk")

        assert titles(albums_like("MEGADETH", "risk")) == ["Risk"]
        assert titles(albums_like("Мегадэт", "Risk")) == ["Risk"]

    def test_new_artist_has_nothing(self):
        AlbumFactory.create(title="Risk")

        assert albums_like("Неизвестный исполнитель", "Risk") == []

    def test_same_named_artists_both_listed(self):
        beck = ArtistFactory.create(name="Beck", disambiguation="американский музыкант")
        other = ArtistFactory.create(name="BECK", disambiguation="японская группа")
        AlbumFactory.create(artist=beck, title="Odelay")
        AlbumFactory.create(artist=other, title="Odelay", path="other")

        albums = albums_like("Beck", "Odelay")

        assert sorted(a.artist for a in albums) == [
            "BECK (японская группа)",
            "Beck (американский музыкант)",
        ]

    def test_same_release_first_even_with_other_title(self, megadeth):
        AlbumFactory.create(artist=megadeth, title="Risk")
        AlbumFactory.create(
            artist=ArtistFactory.create(name="Мегадет"),
            title="Риск",
            path="same",
            musicbrainz_release_id=uuid.UUID(RELEASE_ID),
        )

        albums = albums_like("Megadeth", "Risk", RELEASE_ID)

        assert titles(albums) == ["Риск", "Risk"]
        assert albums[0].same_release
        assert not albums[1].same_release

    def test_same_release_found_for_new_artist(self):
        AlbumFactory.create(title="Risk", musicbrainz_release_id=uuid.UUID(RELEASE_ID))

        assert titles(albums_like("Хелависа", "Люцифераза", RELEASE_ID)) == ["Risk"]

    def test_order_by_similarity_then_year(self, megadeth):
        AlbumFactory.create(artist=megadeth, title="Risk", year=2004, path="b")
        AlbumFactory.create(artist=megadeth, title="Risk", year=1999, path="a", edition="Japan")
        AlbumFactory.create(artist=megadeth, title="Risk Live", year=1998, path="c")

        albums = albums_like("Megadeth", "Risk")

        assert [(a.title, a.year) for a in albums] == [
            ("Risk", 1999),
            ("Risk", 2004),
            ("Risk Live", 1998),
        ]

    def test_nothing_to_search(self):
        assert albums_like("", "") == []

    def test_queries_do_not_grow_with_collection(self, megadeth, django_assert_max_num_queries):
        for number in range(30):
            AlbumFactory.create(
                artist=megadeth, title="Risk", edition=f"Издание {number}", path=f"risk-{number}"
            )

        # Словарь — два запроса по ключу, альбомы — один.
        with django_assert_max_num_queries(3):
            assert len(albums_like("Megadeth", "Risk", RELEASE_ID)) == 30


class TestCollectionAlbums:
    def test_from_selected_proposals(self, megadeth):
        AlbumFactory.create(artist=megadeth, title="Risk")
        candidate = CandidateFactory.create(detected_artist="MEGADETH", detected_album="Risky")
        ProposalFactory.create(candidate=candidate, proposed_value="Megadeth", is_selected=True)
        ProposalFactory.create(
            candidate=candidate, field=ProposalField.ALBUM, proposed_value="Risk", is_selected=True
        )
        ProposalFactory.create(
            candidate=candidate, field=ProposalField.ALBUM, proposed_value="Другое"
        )

        assert titles(collection_albums(candidate)) == ["Risk"]

    def test_falls_back_to_detected_values(self, megadeth):
        AlbumFactory.create(artist=megadeth, title="Risk")
        candidate = CandidateFactory.create(detected_artist="Megadeth", detected_album="Risk")

        assert titles(collection_albums(candidate)) == ["Risk"]

    def test_marked_release(self):
        AlbumFactory.create(title="Риск", musicbrainz_release_id=uuid.UUID(RELEASE_ID))
        candidate = CandidateFactory.create(
            detected_artist="Неизвестный",
            detected_album="Risk",
            musicbrainz_release_id=uuid.UUID(RELEASE_ID),
        )

        albums = collection_albums(candidate)

        assert titles(albums) == ["Риск"]
        assert albums[0].same_release
