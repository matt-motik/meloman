from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework import status

from apps.audit.models import JournalAction, JournalEntry
from apps.intake.models import CandidateStatus
from apps.users.roles import Role
from tests.factories import ArtistFactory, CandidateFactory

pytestmark = pytest.mark.django_db

CANDIDATES = "/api/v1/candidates/"


def url(candidate, name: str) -> str:
    return f"{CANDIDATES}{candidate.pk}/{name}/"


@pytest.fixture
def anna(make_user):
    return make_user(Role.INTAKE, username="anna")


@pytest.fixture
def boris(make_user):
    return make_user(Role.INTAKE, username="boris")


class TestTake:
    def test_intake_role_takes_candidate(self, anna, client_for):
        candidate = CandidateFactory.create(status=CandidateStatus.READY)

        response = client_for(anna).post(url(candidate, "take"))

        assert response.status_code == status.HTTP_200_OK
        card = response.json()
        assert card["status"] == CandidateStatus.IN_PROGRESS
        assert card["taken_by"]["username"] == "anna"
        # Ответ — полная карточка, чтобы фронтенду не требовался повторный запрос.
        assert {"tracks", "proposals", "chosen_artist"} <= card.keys()

    def test_listener_cannot_take(self, make_user, client_for):
        candidate = CandidateFactory.create(status=CandidateStatus.READY)

        response = client_for(make_user(Role.LISTENER)).post(url(candidate, "take"))

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_taken_candidate_is_conflict(self, anna, boris, client_for):
        candidate = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=boris)

        response = client_for(anna).post(url(candidate, "take"))

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json() == {"detail": "Кандидат уже в работе у boris."}

    def test_unknown_candidate(self, anna, client_for):
        response = client_for(anna).post(f"{CANDIDATES}999999/take/")

        assert response.status_code == status.HTTP_404_NOT_FOUND


class TestReturn:
    def test_own_candidate_with_comment(self, anna, client_for):
        candidate = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=anna)

        response = client_for(anna).post(url(candidate, "return"), {"comment": "Позже"})

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["status"] == CandidateStatus.READY
        assert response.json()["taken_by"] is None
        entry = JournalEntry.objects.get(action=JournalAction.CANDIDATE_RELEASE)
        assert entry.details == {"comment": "Позже"}

    def test_without_body(self, anna, client_for):
        candidate = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=anna)

        response = client_for(anna).post(url(candidate, "return"))

        assert response.status_code == status.HTTP_200_OK

    def test_foreign_candidate_forbidden(self, anna, boris, client_for):
        candidate = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=boris)

        response = client_for(anna).post(url(candidate, "return"))

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "в работе у boris" in response.json()["detail"]

    def test_listener_forbidden(self, boris, make_user, client_for):
        candidate = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=boris)

        response = client_for(make_user(Role.LISTENER)).post(url(candidate, "return"))

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_owner_returns_foreign_candidate(self, boris, make_user, client_for):
        candidate = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=boris)
        owner = make_user(Role.OWNER)

        response = client_for(owner).post(url(candidate, "return"), {"comment": "Висит"})

        assert response.status_code == status.HTTP_200_OK
        entry = JournalEntry.objects.get(action=JournalAction.CANDIDATE_RELEASE)
        assert entry.user == owner
        assert entry.details == {"comment": "Висит", "taken_by": "boris"}

    def test_ready_candidate_is_conflict(self, anna, client_for):
        candidate = CandidateFactory.create(status=CandidateStatus.READY)

        response = client_for(anna).post(url(candidate, "return"))

        assert response.status_code == status.HTTP_409_CONFLICT

    def test_comment_too_long(self, anna, client_for):
        candidate = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=anna)

        response = client_for(anna).post(url(candidate, "return"), {"comment": "x" * 1001})

        assert response.status_code == status.HTTP_400_BAD_REQUEST


class TestFilters:
    def test_taken_by(self, anna, boris, client_for):
        mine = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=anna)
        CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=boris)

        response = client_for(anna).get(CANDIDATES, {"taken_by": anna.pk})

        assert [c["id"] for c in response.json()["results"]] == [mine.pk]

    def test_taken_before_finds_stuck(self, anna, boris, client_for):
        now = timezone.now()
        stuck = CandidateFactory.create(
            status=CandidateStatus.IN_PROGRESS, taken_by=anna, taken_at=now - timedelta(days=3)
        )
        CandidateFactory.create(
            status=CandidateStatus.IN_PROGRESS, taken_by=boris, taken_at=now - timedelta(hours=1)
        )

        since = (now - timedelta(days=1)).isoformat()
        response = client_for(anna).get(CANDIDATES, {"taken_before": since})

        assert [c["id"] for c in response.json()["results"]] == [stuck.pk]


def test_card_shows_artist_choice(anna, client_for):
    artist = ArtistFactory.create(name="Beck", disambiguation="американский музыкант")
    candidate = CandidateFactory.create(
        chosen_artist=artist, new_artist_name="", new_artist_disambiguation=""
    )

    card = client_for(anna).get(f"{CANDIDATES}{candidate.pk}/").json()

    assert card["chosen_artist"] == {
        "id": artist.pk,
        "name": "Beck",
        "disambiguation": "американский музыкант",
    }
    assert (card["new_artist_name"], card["new_artist_disambiguation"]) == ("", "")
