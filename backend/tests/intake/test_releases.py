import httpx
import pytest

from apps.core.models import ServiceSettings
from apps.intake import releases
from apps.intake.issues import IssueCode
from apps.intake.models import CandidateStatus, ProposalField, ProposalSource
from apps.integrations.musicbrainz import MusicBrainzError
from tests.conftest import musicbrainz_json
from tests.factories import AlbumFactory, CandidateFactory
from tests.intake.test_analysis import codes, flac, run, selected, variants

pytestmark = pytest.mark.django_db

JP_RISK = "1d78017f-eeca-45ab-9bf2-681b67dfd464"
US_RISK = "84d9cf53-5dd7-4fb5-8987-f587f8391766"
JAPAN_FOLDER = "Megadeth/1999 - Risk (1999 Toshiba _ EMI, TOCP-65272, Japan)"


@pytest.fixture
def incoming(tmp_path):
    service = ServiceSettings.load()
    service.incoming_path = str(tmp_path)
    service.save()
    return tmp_path


@pytest.fixture
def risk(musicbrainz):
    """MusicBrainz отвечает про Megadeth — Risk: поиск по номеру, по названию и релиз."""

    def search(request):
        query = request.url.params["query"]
        name = "search_catno_tocp_65272" if query.startswith("catno:") else "search_risk"
        return httpx.Response(200, json=musicbrainz_json(name))

    musicbrainz.get("release/").mock(side_effect=search)
    musicbrainz.get(f"release/{JP_RISK}").respond(json=musicbrainz_json("release_risk_jp"))
    return musicbrainz


def us_release():
    """Американское издание: как японское, но 12 треков, своя страна и номер."""
    data = musicbrainz_json("release_risk_jp")
    data.update(id=US_RISK, country="US", date="1999-08-31")
    data["label-info"] = [
        {"catalog-number": "CDP 7243 4 99134 2 4-V", "label": {"name": "Capitol Records"}}
    ]
    data["media"][0]["tracks"] = data["media"][0]["tracks"][:12]
    return data


def make_album(root, folder, tracks, *, tagged=True):
    for number in range(1, tracks + 1):
        tags = {"ARTIST": "Megadeth", "ALBUM": "Risk", "TITLE": f"Track {number}"}
        flac(root, f"{folder}/{number:02} - Track {number}.flac", **(tags if tagged else {}))


EDITION = [
    ProposalField.EDITION,
    ProposalField.RELEASE_YEAR,
    ProposalField.COUNTRY,
    ProposalField.LABEL,
    ProposalField.CATALOG_NUMBER,
]


def musicbrainz_selected(candidate, field):
    return candidate.proposals.get(
        field=field, track=None, source=ProposalSource.MUSICBRAINZ
    ).is_selected


class TestMarking:
    def test_by_catalog_number(self, incoming, risk):
        make_album(incoming, JAPAN_FOLDER, 13)

        candidate = run(JAPAN_FOLDER)

        assert str(candidate.musicbrainz_release_id) == JP_RISK
        assert len(candidate.musicbrainz_releases) == 6
        assert candidate.musicbrainz_releases[0]["catalog_number"] == "TOCP-65272"
        found = variants(candidate, ProposalField.EDITION)[ProposalSource.MUSICBRAINZ]
        assert found == (
            "1999, Capitol Records, JP, TOCP-65272",
            releases.MUSICBRAINZ_CATALOG_CONFIDENCE,
        )
        # Издание найдено по номеру — его поля отмечаются, как любые другие.
        assert all(musicbrainz_selected(candidate, field) for field in EDITION)
        assert IssueCode.CATALOG_NUMBER_MISMATCH not in codes(candidate)

    def test_catalog_number_of_other_edition(self, incoming, risk):
        # В тегах номер японского издания (13 треков), а треков у кандидата 12.
        risk.get(f"release/{US_RISK}").respond(json=us_release())
        make_album(incoming, JAPAN_FOLDER, 12)

        candidate = run(JAPAN_FOLDER)

        assert str(candidate.musicbrainz_release_id) == US_RISK
        found = variants(candidate, ProposalField.COUNTRY)[ProposalSource.MUSICBRAINZ]
        assert found == ("US", releases.MUSICBRAINZ_TRACKS_CONFIDENCE)
        assert not any(musicbrainz_selected(candidate, field) for field in EDITION)
        [issue] = [
            i for i in candidate.parse_errors if i["code"] == IssueCode.CATALOG_NUMBER_MISMATCH
        ]
        assert issue["level"] == "warning"
        assert "«TOCP-65272»" in issue["message"]
        assert "(13 вместо 12)" in issue["message"]

    def test_by_track_count(self, incoming, risk):
        risk.get(f"release/{US_RISK}").respond(json=us_release())
        make_album(incoming, "Megadeth/1999 - Risk [Remaster 2004]", 12)

        candidate = run("Megadeth/1999 - Risk [Remaster 2004]")

        # Каталожного номера нет: отмечено первое издание с теми же 12 треками.
        assert str(candidate.musicbrainz_release_id) == US_RISK
        found = variants(candidate, ProposalField.COUNTRY)[ProposalSource.MUSICBRAINZ]
        assert found == ("US", releases.MUSICBRAINZ_TRACKS_CONFIDENCE)
        # Издание угадано: его поля предложены, но не отмечены...
        assert not any(musicbrainz_selected(candidate, field) for field in EDITION)
        assert not candidate.proposals.filter(field=ProposalField.COUNTRY, is_selected=True)
        # ...а вариант из имени папки по тому же полю отмечен как обычно.
        assert selected(candidate, ProposalField.EDITION) == (
            "Remaster 2004",
            ProposalSource.FOLDER,
        )
        assert selected(candidate, ProposalField.RELEASE_YEAR) == ("2004", ProposalSource.FOLDER)

    def test_nothing_marked(self, incoming, risk):
        make_album(incoming, "Megadeth/1999 - Risk", 11)

        candidate = run("Megadeth/1999 - Risk")

        assert candidate.musicbrainz_release_id is None
        assert len(candidate.musicbrainz_releases) == 5
        assert not candidate.proposals.filter(source=ProposalSource.MUSICBRAINZ).exists()


class TestTrackCountConfidence:
    def test_tags_win_over_guessed_release(self, incoming, risk):
        risk.get(f"release/{US_RISK}").respond(json=us_release())
        make_album(incoming, "Megadeth/1999 - Risk", 12)

        candidate = run("Megadeth/1999 - Risk")

        assert selected(candidate, ProposalField.ARTIST) == ("Megadeth", ProposalSource.TAG)

    def test_guessed_release_wins_over_folder_name(self, incoming, risk):
        risk.get(f"release/{US_RISK}").respond(json=us_release())
        make_album(incoming, "Megadeth/1999 - Risk", 12, tagged=False)

        candidate = run("Megadeth/1999 - Risk")

        assert selected(candidate, ProposalField.ALBUM) == ("Risk", ProposalSource.MUSICBRAINZ)
        assert selected(candidate, ProposalField.ARTIST) == (
            "Megadeth",
            ProposalSource.MUSICBRAINZ,
        )
        first = candidate.tracks.get(track_number=1)
        assert selected(candidate, ProposalField.TRACK_TITLE, first) == (
            "Insomnia",
            ProposalSource.MUSICBRAINZ,
        )


class TestVariants:
    def test_fields_from_marked_release(self, incoming, risk):
        make_album(incoming, JAPAN_FOLDER, 13)

        candidate = run(JAPAN_FOLDER)

        mb = ProposalSource.MUSICBRAINZ
        assert variants(candidate, ProposalField.YEAR)[mb] == ("1999", 99)
        assert variants(candidate, ProposalField.COUNTRY)[mb][0] == "JP"
        assert variants(candidate, ProposalField.LABEL)[mb][0] == "Capitol Records"
        assert variants(candidate, ProposalField.GENRE)[mb][0] == "Heavy Metal"
        assert selected(candidate, ProposalField.ARTIST) == ("Megadeth", mb)
        assert selected(candidate, ProposalField.ALBUM) == ("Risk", mb)

    def test_track_titles_by_position(self, incoming, risk):
        make_album(incoming, JAPAN_FOLDER, 13)

        candidate = run(JAPAN_FOLDER)

        first = candidate.tracks.get(track_number=1)
        assert selected(candidate, ProposalField.TRACK_TITLE, first) == (
            "Insomnia",
            ProposalSource.MUSICBRAINZ,
        )

    def test_genre_spelling_from_collection(self, incoming, risk):
        AlbumFactory.create(genre="Heavy metal")
        make_album(incoming, JAPAN_FOLDER, 13)

        candidate = run(JAPAN_FOLDER)

        assert variants(candidate, ProposalField.GENRE)[ProposalSource.MUSICBRAINZ][0] == (
            "Heavy metal"
        )


class TestUnavailable:
    def test_busy_server_does_not_stop_analysis(self, incoming, musicbrainz):
        musicbrainz.get("release/").respond(503)
        make_album(incoming, "Megadeth/1999 - Risk", 2)

        candidate = run("Megadeth/1999 - Risk")

        assert candidate.status == CandidateStatus.READY
        assert IssueCode.MUSICBRAINZ_UNAVAILABLE in codes(candidate)
        assert candidate.musicbrainz_releases == []

    def test_disabled_means_no_requests_and_no_warning(self, incoming):
        make_album(incoming, "Megadeth/1999 - Risk", 2)

        candidate = run("Megadeth/1999 - Risk")

        assert IssueCode.MUSICBRAINZ_UNAVAILABLE not in codes(candidate)

    def test_not_looked_up_for_broken_candidate(self, incoming, musicbrainz):
        route = musicbrainz.get("release/").respond(json={"releases": []})
        flac(incoming, "Mix/01.flac", ALBUM="Risk")
        flac(incoming, "Mix/02.flac", ALBUM="Youthanasia")

        run("Mix")

        assert not route.called


class TestHelpers:
    @pytest.mark.parametrize(
        ("album", "expected"),
        [
            ("Risk (1999 Toshiba / EMI, TOCP-65272, Japan)", "Risk"),
            ("Help! [Remaster] (2009)", "Help!"),
            ("Help!", "Help!"),
            ("(Untitled)", "(Untitled)"),
        ],
    )
    def test_search_title(self, album, expected):
        assert releases.search_title(album) == expected

    def test_catalog_number_compared_loosely(self):
        found = [
            releases.Release(id="a", title="Risk", catalog_number="tocp 65272", track_count=13)
        ]

        assert releases.mark_release(found, "TOCP-65272", 13) == releases.Marking(
            found[0], releases.MUSICBRAINZ_CATALOG_CONFIDENCE
        )

    def test_unknown_catalog_number_falls_back_to_track_count(self):
        found = [
            releases.Release(id="a", title="Risk", track_count=12),
            releases.Release(id="b", title="Risk", catalog_number="CDLRL 014", track_count=13),
        ]

        assert releases.mark_release(found, "TOCP-65272", 13) == releases.Marking(
            found[1], releases.MUSICBRAINZ_TRACKS_CONFIDENCE
        )

    def test_catalog_number_of_other_edition(self):
        # Номер совпал, но треков в том издании 13, а у кандидата 12.
        neighbour = releases.Release(
            id="jp", title="Risk", catalog_number="TOCP-65272", track_count=13
        )
        us = releases.Release(id="us", title="Risk", track_count=12)

        assert releases.mark_release([neighbour, us], "TOCP-65272", 12) == releases.Marking(
            us, releases.MUSICBRAINZ_TRACKS_CONFIDENCE, mismatch=neighbour
        )
        assert releases.mark_release([neighbour], "TOCP-65272", 12) == releases.Marking(
            mismatch=neighbour
        )


class TestReselect:
    def test_other_release_replaces_musicbrainz_proposals(self, incoming, risk):
        make_album(incoming, JAPAN_FOLDER, 13)
        candidate = run(JAPAN_FOLDER)
        risk.get(f"release/{US_RISK}").respond(json=us_release())

        releases.reselect_release(candidate, US_RISK)

        candidate.refresh_from_db()
        assert str(candidate.musicbrainz_release_id) == US_RISK
        mb = candidate.proposals.filter(source=ProposalSource.MUSICBRAINZ)
        assert mb.get(field=ProposalField.COUNTRY).proposed_value == "US"
        assert not mb.filter(is_selected=True).exists()
        # Треков у кандидата 13, в издании 12 — названия по позиции не сопоставить.
        assert not mb.filter(field=ProposalField.TRACK_TITLE).exists()

    def test_track_titles_when_counts_match(self, incoming, risk):
        make_album(incoming, JAPAN_FOLDER, 13)
        candidate = run(JAPAN_FOLDER)

        releases.reselect_release(candidate, JP_RISK)

        titles = candidate.proposals.filter(
            source=ProposalSource.MUSICBRAINZ, field=ProposalField.TRACK_TITLE
        )
        assert titles.count() == 13
        assert titles.get(track__track_number=1).current_value == "Track 1"

    def test_unavailable(self, musicbrainz):
        candidate = CandidateFactory.create()
        musicbrainz.get(f"release/{US_RISK}").respond(503)

        with pytest.raises(MusicBrainzError):
            releases.reselect_release(candidate, US_RISK)
