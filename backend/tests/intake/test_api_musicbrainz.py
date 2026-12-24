import httpx
import pytest
from django.utils import timezone
from rest_framework import status

from apps.audit.models import JournalAction, JournalEntry
from apps.core.models import ServiceSettings
from apps.intake import analysis
from apps.intake.issues import IssueCode
from apps.intake.models import Candidate, CandidateStatus, ProposalField, ProposalSource
from apps.integrations.musicbrainz import MusicBrainzError
from apps.users.roles import Role
from tests.conftest import musicbrainz_json
from tests.factories import CandidateFactory, ProposalFactory
from tests.intake.test_analysis import run, selected
from tests.intake.test_releases import JAPAN_FOLDER, JP_RISK, US_RISK, make_album, us_release

pytestmark = pytest.mark.django_db

FOUND_IN_SEARCH = "5b0c5c1e-9f1a-4f43-8a1e-111111111111"
MISSING = "5b0c5c1e-9f1a-4f43-8a1e-222222222222"


@pytest.fixture
def anna(make_user):
    return make_user(Role.INTAKE, username="anna")


@pytest.fixture
def boris(make_user):
    return make_user(Role.INTAKE, username="boris")


@pytest.fixture
def incoming(tmp_path):
    service = ServiceSettings.load()
    service.incoming_path = str(tmp_path)
    service.save()
    return tmp_path


@pytest.fixture
def risk(musicbrainz):
    """MusicBrainz отвечает про Megadeth — Risk: поиск, японское и американское издания."""

    def search(request):
        query = request.url.params["query"]
        name = "search_catno_tocp_65272" if query.startswith("catno:") else "search_risk"
        return httpx.Response(200, json=musicbrainz_json(name))

    musicbrainz.get("release/").mock(side_effect=search)
    musicbrainz.get(f"release/{JP_RISK}").respond(json=musicbrainz_json("release_risk_jp"))
    musicbrainz.get(f"release/{US_RISK}").respond(json=us_release())
    return musicbrainz


@pytest.fixture
def in_work(incoming, risk, anna):
    """Японский Risk разобран (издание отмечено по номеру) и взят в работу."""
    make_album(incoming, JAPAN_FOLDER, 13)
    candidate = run(JAPAN_FOLDER)
    candidate.status = CandidateStatus.IN_PROGRESS
    candidate.taken_by = anna
    candidate.taken_at = timezone.now()
    candidate.save()
    return candidate


@pytest.fixture
def choose(anna, client_for):
    def send(candidate, release_id, user=None):
        client = client_for(user or anna)
        url = f"/api/v1/candidates/{candidate.pk}/musicbrainz-release/"
        return client.post(url, {"release_id": release_id}, format="json")

    return send


@pytest.fixture
def search(anna, client_for):
    def send(candidate, user=None, **params):
        client = client_for(user or anna)
        return client.get(f"/api/v1/candidates/{candidate.pk}/musicbrainz-search/", params)

    return send


def bare_release():
    """Издание из своего поиска: без даты, страны и лейбла."""
    data = us_release()
    data.update(id=FOUND_IN_SEARCH, country="", date="")
    data["label-info"] = []
    return data


class TestChooseRelease:
    def test_other_found_release(self, in_work, choose):
        response = choose(in_work, US_RISK)

        assert response.status_code == status.HTTP_200_OK
        assert response.data["musicbrainz_release_id"] == US_RISK
        in_work.refresh_from_db()
        mb = in_work.proposals.filter(source=ProposalSource.MUSICBRAINZ, track=None)
        assert mb.get(field=ProposalField.COUNTRY).proposed_value == "US"

    def test_fields_taken_from_musicbrainz_follow_new_release(self, in_work, choose):
        # Японское издание отмечено по номеру — его поля издания взяты из MusicBrainz.
        assert selected(in_work, ProposalField.COUNTRY) == ("JP", ProposalSource.MUSICBRAINZ)

        choose(in_work, US_RISK)

        assert selected(in_work, ProposalField.COUNTRY) == ("US", ProposalSource.MUSICBRAINZ)
        assert selected(in_work, ProposalField.CATALOG_NUMBER) == (
            "CDP 7243 4 99134 2 4-V",
            ProposalSource.MUSICBRAINZ,
        )

    def test_track_titles_without_match_stay_as_in_file(self, in_work, choose):
        # У американского издания 12 треков против 13 — названия по позиции не сопоставить.
        choose(in_work, US_RISK)

        titles = in_work.proposals.filter(field=ProposalField.TRACK_TITLE, is_selected=True)
        assert not titles.filter(source=ProposalSource.MUSICBRAINZ).exists()

    def test_choice_of_other_sources_kept(self, in_work, choose, anna):
        label = in_work.proposals.filter(field=ProposalField.LABEL, track=None)
        label.update(is_selected=False)
        own = ProposalFactory.create(
            candidate=in_work,
            field=ProposalField.LABEL,
            proposed_value="Toshiba EMI",
            source=ProposalSource.USER,
            confidence=100,
            is_selected=True,
            created_by=anna,
        )

        choose(in_work, US_RISK)

        own.refresh_from_db()
        assert own.is_selected
        assert selected(in_work, ProposalField.LABEL) == ("Toshiba EMI", ProposalSource.USER)

    def test_journal(self, in_work, choose, anna):
        choose(in_work, US_RISK)

        entry = JournalEntry.objects.get(action=JournalAction.CANDIDATE_EDIT)
        assert entry.user == anna
        assert entry.message == (
            "Издание MusicBrainz: «Risk» (1999, JP, TOCP-65272) → «Risk» (1999, US, "
            "CDP 7243 4 99134 2 4-V)."
        )
        assert entry.details == {
            "field": "musicbrainz_release",
            "before": JP_RISK,
            "after": US_RISK,
        }

    def test_same_release_changes_nothing(self, in_work, choose):
        before = list(in_work.proposals.values_list("pk", flat=True))

        response = choose(in_work, JP_RISK)

        assert response.status_code == status.HTTP_200_OK
        assert list(in_work.proposals.values_list("pk", flat=True)) == before
        assert not JournalEntry.objects.filter(action=JournalAction.CANDIDATE_EDIT).exists()

    def test_release_from_own_search_added_to_found(self, in_work, choose, risk):
        risk.get(f"release/{FOUND_IN_SEARCH}").respond(json=bare_release())
        found = len(in_work.musicbrainz_releases)

        response = choose(in_work, FOUND_IN_SEARCH)

        assert response.status_code == status.HTTP_200_OK
        in_work.refresh_from_db()
        assert len(in_work.musicbrainz_releases) == found + 1
        added = in_work.musicbrainz_releases[-1]
        assert (added["id"], added["track_count"], added["disc_count"]) == (FOUND_IN_SEARCH, 12, 1)
        entry = JournalEntry.objects.get(action=JournalAction.CANDIDATE_EDIT)
        assert entry.message.endswith("→ «Risk».")

    def test_unknown_previous_release_shown_by_id(self, musicbrainz, choose, anna):
        candidate = CandidateFactory.create(
            status=CandidateStatus.IN_PROGRESS, taken_by=anna, musicbrainz_release_id=JP_RISK
        )
        musicbrainz.get(f"release/{US_RISK}").respond(json=us_release())

        choose(candidate, US_RISK)

        entry = JournalEntry.objects.get(action=JournalAction.CANDIDATE_EDIT)
        assert entry.message.startswith(f"Издание MusicBrainz: {JP_RISK} → «Risk»")

    def test_first_choice(self, musicbrainz, choose, anna):
        candidate = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=anna)
        musicbrainz.get(f"release/{US_RISK}").respond(json=us_release())

        choose(candidate, US_RISK)

        entry = JournalEntry.objects.get(action=JournalAction.CANDIDATE_EDIT)
        assert entry.message.startswith("Издание MusicBrainz: не выбрано → «Risk»")

    def test_release_missing_in_musicbrainz(self, in_work, choose, risk):
        risk.get(f"release/{MISSING}").respond(404)

        response = choose(in_work, MISSING)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"release_id": ["В MusicBrainz такого издания нет."]}

    def test_not_a_release_id(self, in_work, choose):
        response = choose(in_work, "risk")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "release_id" in response.data

    def test_musicbrainz_unavailable(self, in_work, choose, risk):
        risk.get(f"release/{MISSING}").respond(503)

        response = choose(in_work, MISSING)

        assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert "недоступен" in response.data["detail"]

    def test_musicbrainz_turned_off(self, choose, anna):
        candidate = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=anna)

        response = choose(candidate, US_RISK)

        assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert "выключен" in response.data["detail"]


class TestChooseReleaseAccess:
    def test_not_in_work(self, choose):
        candidate = CandidateFactory.create(status=CandidateStatus.READY)

        assert choose(candidate, US_RISK).status_code == status.HTTP_409_CONFLICT

    def test_someone_elses(self, choose, anna, boris):
        candidate = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=anna)

        response = choose(candidate, US_RISK, user=boris)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "anna" in response.data["detail"]

    def test_listener(self, choose, make_user, anna):
        candidate = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=anna)

        response = choose(candidate, US_RISK, user=make_user(Role.LISTENER))

        assert response.status_code == status.HTTP_403_FORBIDDEN


class TestSearch:
    def test_by_artist_and_album(self, in_work, search):
        response = search(in_work, artist="Megadeth", album="Risk")

        assert response.status_code == status.HTTP_200_OK
        assert [r["country"] for r in response.data] == ["US", "GB", "XE", "CA", "JP"]
        assert set(response.data[0]) == {
            "id",
            "title",
            "artist",
            "country",
            "date",
            "label",
            "catalog_number",
            "track_count",
            "disc_count",
            "media",
        }

    def test_tail_in_brackets_dropped(self, search, musicbrainz, anna):
        candidate = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=anna)
        route = musicbrainz.get("release/").respond(json=musicbrainz_json("search_risk"))

        search(candidate, artist="Megadeth", album="Risk (Remastered)")

        # С хвостом в скобках поиск не нашёл бы ничего.
        query = route.calls.last.request.url.params["query"]
        assert query == 'release:"Risk" AND artist:"Megadeth"'

    def test_by_catalog_number(self, in_work, search):
        response = search(in_work, catalog_number="TOCP-65272")

        assert response.status_code == status.HTTP_200_OK
        assert response.data[0]["catalog_number"] == "TOCP-65272"

    def test_search_does_not_change_candidate(self, in_work, search):
        before = list(in_work.musicbrainz_releases)

        search(in_work, album="Risk")

        in_work.refresh_from_db()
        assert in_work.musicbrainz_releases == before

    @pytest.mark.parametrize("params", [{}, {"artist": "Megadeth"}, {"album": "  "}])
    def test_nothing_to_search(self, in_work, search, params):
        response = search(in_work, **params)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"non_field_errors": ["Укажите альбом или каталожный номер."]}

    def test_musicbrainz_unavailable(self, search, musicbrainz, anna):
        candidate = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=anna)
        musicbrainz.get("release/").respond(503)

        response = search(candidate, album="Risk")

        assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE

    def test_musicbrainz_turned_off(self, search, anna):
        candidate = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=anna)

        response = search(candidate, album="Risk")

        assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert "выключен" in response.data["detail"]

    def test_not_in_work(self, search):
        candidate = CandidateFactory.create(status=CandidateStatus.READY)

        assert search(candidate, album="Risk").status_code == status.HTTP_409_CONFLICT

    def test_someone_elses(self, search, anna, boris):
        candidate = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=anna)

        response = search(candidate, user=boris, album="Risk")

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_listener(self, search, make_user, anna):
        candidate = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=anna)

        response = search(candidate, user=make_user(Role.LISTENER), album="Risk")

        assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.fixture
def reparse(anna, client_for, django_capture_on_commit_callbacks):
    """Повторный разбор через API; задача разбора выполняется сразу после записи."""

    def send(candidate, user=None):
        with django_capture_on_commit_callbacks(execute=True):
            response = client_for(user or anna).post(f"/api/v1/candidates/{candidate.pk}/reparse/")
        assert response.status_code == status.HTTP_200_OK
        candidate.refresh_from_db()
        return candidate

    return send


class TestReparseKeepsChosenRelease:
    def test_release_chosen_by_person_survives(self, in_work, choose, reparse):
        choose(in_work, US_RISK)
        in_work.refresh_from_db()
        assert in_work.musicbrainz_release_chosen

        candidate = reparse(in_work)

        assert candidate.status == CandidateStatus.IN_PROGRESS
        assert str(candidate.musicbrainz_release_id) == US_RISK
        assert candidate.musicbrainz_release_chosen
        # Поле было взято из MusicBrainz — и после разбора оно из выбранного издания.
        assert selected(candidate, ProposalField.COUNTRY) == ("US", ProposalSource.MUSICBRAINZ)
        country = candidate.proposals.get(
            field=ProposalField.COUNTRY, source=ProposalSource.MUSICBRAINZ
        )
        assert country.confidence >= 95
        assert US_RISK in {release["id"] for release in candidate.musicbrainz_releases}

    def test_release_from_own_search_stays_in_list(self, in_work, choose, reparse, risk):
        risk.get(f"release/{FOUND_IN_SEARCH}").respond(json=bare_release())
        choose(in_work, FOUND_IN_SEARCH)

        candidate = reparse(in_work)

        assert str(candidate.musicbrainz_release_id) == FOUND_IN_SEARCH
        ids = [release["id"] for release in candidate.musicbrainz_releases]
        assert ids.count(FOUND_IN_SEARCH) == 1

    def test_unavailable_musicbrainz_keeps_choice(self, in_work, choose, reparse, mocker):
        choose(in_work, US_RISK)
        in_work.refresh_from_db()
        before = in_work.musicbrainz_releases
        mocker.patch.object(
            analysis, "look_up_chosen", side_effect=MusicBrainzError("MusicBrainz не отвечает.")
        )

        candidate = reparse(in_work)

        assert str(candidate.musicbrainz_release_id) == US_RISK
        assert candidate.musicbrainz_release_chosen
        assert candidate.musicbrainz_releases == before
        assert IssueCode.MUSICBRAINZ_UNAVAILABLE in [i["code"] for i in candidate.parse_errors]
        # Старые варианты не сохраняются: треки собраны заново, их названия не сопоставить.
        assert not candidate.proposals.filter(source=ProposalSource.MUSICBRAINZ).exists()

    def test_turned_off_musicbrainz_keeps_choice(self, in_work, choose, reparse, settings):
        choose(in_work, US_RISK)
        settings.MUSICBRAINZ_ENABLED = False

        candidate = reparse(in_work)

        assert str(candidate.musicbrainz_release_id) == US_RISK
        assert candidate.musicbrainz_release_chosen
        assert IssueCode.MUSICBRAINZ_UNAVAILABLE not in [i["code"] for i in candidate.parse_errors]

    def test_confirming_marked_release_counts_as_choice(self, in_work, choose):
        assert not in_work.musicbrainz_release_chosen

        choose(in_work, JP_RISK)
        response = choose(in_work, JP_RISK)

        assert response.status_code == status.HTTP_200_OK
        in_work.refresh_from_db()
        assert in_work.musicbrainz_release_chosen
        assert not JournalEntry.objects.filter(action=JournalAction.CANDIDATE_EDIT).exists()

    def test_reparse_without_owner_marks_by_rules(self, in_work, choose, reparse):
        choose(in_work, US_RISK)
        Candidate.objects.filter(pk=in_work.pk).update(
            status=CandidateStatus.READY, taken_by=None, taken_at=None
        )

        candidate = reparse(in_work)

        assert candidate.status == CandidateStatus.READY
        # Отмечено по каталожному номеру из имени папки, признак выбора снят.
        assert str(candidate.musicbrainz_release_id) == JP_RISK
        assert not candidate.musicbrainz_release_chosen

    def test_card_shows_who_chose(self, in_work, choose, anna, client_for):
        choose(in_work, US_RISK)

        card = client_for(anna).get(f"/api/v1/candidates/{in_work.pk}/").json()

        assert card["musicbrainz_release_chosen"] is True
