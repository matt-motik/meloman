import pytest
from django.utils import timezone

from apps.core.models import CaseStyle
from apps.intake.artists import (
    artist_key,
    find_in_dictionary,
    find_similar_artists,
    style_artist,
    style_title,
)
from tests.factories import AlbumFactory, ArtistAliasFactory, ArtistFactory


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("The Beatles", "beatles"),
        ("BEATLES", "beatles"),
        ("  the   Beatles ", "beatles"),
        ("Simon & Garfunkel", "simon and garfunkel"),
        ("Simon and Garfunkel", "simon and garfunkel"),
        ("Santana feat. Rob Thomas", "santana"),
        ("Daft Punk ft. Pharrell", "daft punk"),
        ("Jay-Z featuring Rihanna", "jay-z"),
        ("Theatre of Tragedy", "theatre of tragedy"),
    ],
)
def test_artist_key(name, key):
    assert artist_key(name) == key


@pytest.mark.django_db
class TestDictionary:
    def test_found_by_key(self):
        artist = ArtistFactory.create(name="The Beatles")

        assert find_in_dictionary("BEATLES").artist == artist

    def test_found_by_alias(self):
        alias = ArtistAliasFactory.create(name="Битлз")
        ArtistAliasFactory.create(name="Роллинги")

        assert find_in_dictionary("битлз").artist == alias.artist

    def test_alias_and_name_of_same_artist_count_once(self):
        artist = ArtistFactory.create(name="The Beatles")
        ArtistAliasFactory.create(artist=artist, name="Beatles")

        assert find_in_dictionary("beatles").artist == artist

    def test_trashed_artist_ignored(self):
        ArtistFactory.create(name="The Beatles", deleted_at=timezone.now())

        match = find_in_dictionary("Beatles")

        assert match.artist is None
        assert match.ambiguous is None

    def test_namesakes_are_ambiguous(self):
        first = ArtistFactory.create(name="Beck", disambiguation="американский музыкант")
        second = ArtistFactory.create(name="BECK", disambiguation="японская группа")

        match = find_in_dictionary("Beck")

        assert match.artist is None
        assert match.ambiguous == [first, second]

    def test_nothing_found(self):
        ArtistFactory.create(name="Queen")

        assert find_in_dictionary("Metallica").artist is None

    def test_empty_name(self):
        assert find_in_dictionary("  ").artist is None

    def test_two_queries_whatever_dictionary_size(self, django_assert_num_queries):
        ArtistFactory.create_batch(30)
        ArtistAliasFactory.create_batch(30)

        # Поиск идёт по хранимому ключу: эталоны и псевдонимы — по запросу на каждых.
        with django_assert_num_queries(2):
            find_in_dictionary("The Beatles")


@pytest.mark.django_db
class TestSimilarArtists:
    def test_close_spelling(self):
        artist = ArtistFactory.create(name="Metallica")
        ArtistFactory.create(name="Queen")

        similar = find_similar_artists("Metalica")

        assert [s.id for s in similar] == [artist.pk]
        assert 0.4 <= similar[0].similarity < 1

    def test_same_key_is_full_match(self):
        ArtistFactory.create(name="The Beatles")

        similar = find_similar_artists("BEATLES")

        assert similar[0].name == "The Beatles"
        assert similar[0].similarity == 1.0

    def test_alias_counts_once_with_best_similarity(self):
        artist = ArtistFactory.create(name="Ария")
        ArtistAliasFactory.create(artist=artist, name="Aria")

        similar = find_similar_artists("Aria")

        assert len(similar) == 1
        assert similar[0].similarity == 1.0

    def test_album_count_only_active(self):
        artist = ArtistFactory.create(name="Saxon", disambiguation="британская группа")
        AlbumFactory.create(artist=artist)
        AlbumFactory.create(artist=artist, deleted_at=timezone.now())

        similar = find_similar_artists("Saxon")

        assert similar[0].album_count == 1
        assert similar[0].disambiguation == "британская группа"

    def test_limit_and_order(self):
        for name in ["Beatles", "Beatlez", "Beat Les", "Beetles"]:
            ArtistFactory.create(name=name)

        similar = find_similar_artists("Beatles", limit=2)

        assert len(similar) == 2
        assert similar[0].name == "Beatles"

    def test_unrelated_names_skipped(self):
        ArtistFactory.create(name="Queen")

        assert find_similar_artists("Metallica") == []


@pytest.mark.parametrize(
    ("name", "style", "expected"),
    [
        ("BEATLES", CaseStyle.TITLE, "Beatles"),
        ("the beatles", CaseStyle.TITLE, "The Beatles"),
        (
            "CHOR UND ORCHESTER DER DEUTSCHEN OPER BERLIN",
            CaseStyle.TITLE,
            "Chor Und Orchester Der Deutschen Oper Berlin",
        ),
        ("BBC Symphony Orchestra", CaseStyle.TITLE, "BBC Symphony Orchestra"),
        ("AC/DC", CaseStyle.TITLE, "AC/DC"),
        ("E.S.T.", CaseStyle.TITLE, "E.S.T."),
        ("MD.45", CaseStyle.TITLE, "MD.45"),
        ("Poets of the Fall", CaseStyle.TITLE, "Poets of the Fall"),
        ("paul McCartney", CaseStyle.TITLE, "paul McCartney"),
        ("PINK FLOYD", CaseStyle.SENTENCE, "Pink floyd"),
        ("BEATLES", CaseStyle.AS_IS, "BEATLES"),
    ],
)
def test_style_artist(name, style, expected):
    assert style_artist(name, style) == expected


@pytest.mark.parametrize(
    ("title", "style", "expected"),
    [
        ("ONE VISION", CaseStyle.TITLE, "One Vision"),
        ("one vision", CaseStyle.TITLE, "One Vision"),
        ("ONE VISION", CaseStyle.SENTENCE, "One vision"),
        ("MCMXC a.D.", CaseStyle.TITLE, "MCMXC a.D."),
        (
            "Sgt. Pepper's Lonely Hearts Club Band",
            CaseStyle.TITLE,
            "Sgt. Pepper's Lonely Hearts Club Band",
        ),
        ("SYMPHONY NO. IV", CaseStyle.TITLE, "Symphony No. IV"),
        ("I CAN'T WAIT", CaseStyle.SENTENCE, "I can't wait"),
        ("LIONHEART (LIVE)", CaseStyle.TITLE, "Lionheart (Live)"),
        ("PART ONE - INTRO", CaseStyle.TITLE, "Part One - Intro"),
        ("LIVE : 1986", CaseStyle.TITLE, "Live : 1986"),
        ("ONE VISION", CaseStyle.AS_IS, "ONE VISION"),
        ("1986", CaseStyle.TITLE, "1986"),
    ],
)
def test_style_title(title, style, expected):
    assert style_title(title, style) == expected
