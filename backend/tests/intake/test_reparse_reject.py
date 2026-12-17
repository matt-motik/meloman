from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework import status

from apps.audit.models import JournalAction, JournalEntry
from apps.core.models import ServiceSettings
from apps.intake import analysis, workflow
from apps.intake.issues import IssueCode
from apps.intake.models import (
    Candidate,
    CandidateStatus,
    DuplicateDecision,
    ProposalField,
    ProposalSource,
)
from apps.users.roles import Role
from tests.factories import AlbumFactory, ArtistFactory, CandidateFactory, ProposalFactory
from tests.intake.test_analysis import flac

pytestmark = pytest.mark.django_db

CANDIDATES = "/api/v1/candidates/"


def url(candidate, name: str) -> str:
    return f"{CANDIDATES}{candidate.pk}/{name}/"


@pytest.fixture
def folders(tmp_path):
    service = ServiceSettings.load()
    service.incoming_path = str(tmp_path / "incoming")
    service.trash_path = str(tmp_path / "trash")
    service.settle_minutes = 0
    service.save()
    (tmp_path / "incoming").mkdir()
    return tmp_path


@pytest.fixture
def incoming(folders):
    return folders / "incoming"


@pytest.fixture
def anna(make_user):
    return make_user(Role.INTAKE, username="anna")


@pytest.fixture
def boris(make_user):
    return make_user(Role.INTAKE, username="boris")


def analyzed(incoming, path="Beatles - Help!", **tags):
    """Кандидат после настоящего разбора папки с одним FLAC."""
    flac(incoming, f"{path}/01.flac", ARTIST="Beatles", ALBUM="Help!", TITLE="Help!", **tags)
    candidate = CandidateFactory.create(path=path, status=CandidateStatus.NEW)
    analysis.run_analysis(candidate.pk)
    candidate.refresh_from_db()
    return candidate


class TestReparse:
    @pytest.mark.parametrize("start", [CandidateStatus.READY, CandidateStatus.ERROR])
    def test_open_candidate_by_anyone(
        self, start, incoming, anna, client_for, django_capture_on_commit_callbacks
    ):
        candidate = analyzed(incoming)
        Candidate.objects.filter(pk=candidate.pk).update(status=start, analysis_attempts=2)

        with django_capture_on_commit_callbacks(execute=True):
            response = client_for(anna).post(url(candidate, "reparse"))

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["status"] == CandidateStatus.NEW
        candidate.refresh_from_db()
        # Задача разбора выполнилась сразу после записи перехода.
        assert candidate.status == CandidateStatus.READY
        assert candidate.analysis_attempts == 0
        assert candidate.taken_by is None
        entry = JournalEntry.objects.get(action=JournalAction.CANDIDATE_REPARSE)
        assert entry.user == anna

    def test_own_candidate_stays_in_work(
        self, incoming, anna, client_for, django_capture_on_commit_callbacks
    ):
        candidate = analyzed(incoming)
        Candidate.objects.filter(pk=candidate.pk).update(
            status=CandidateStatus.IN_PROGRESS, taken_by=anna, taken_at=timezone.now()
        )

        with django_capture_on_commit_callbacks(execute=True):
            response = client_for(anna).post(url(candidate, "reparse"))

        assert response.status_code == status.HTTP_200_OK
        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.IN_PROGRESS
        assert candidate.taken_by == anna

    def test_errors_do_not_take_candidate_away(
        self, incoming, anna, client_for, django_capture_on_commit_callbacks
    ):
        candidate = analyzed(incoming)
        Candidate.objects.filter(pk=candidate.pk).update(
            status=CandidateStatus.IN_PROGRESS, taken_by=anna
        )
        (incoming / "Beatles - Help!/01.flac").write_bytes(b"broken")

        with django_capture_on_commit_callbacks(execute=True):
            client_for(anna).post(url(candidate, "reparse"))

        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.IN_PROGRESS
        assert IssueCode.UNREADABLE_FILE in [i["code"] for i in candidate.parse_errors]
        assert JournalEntry.objects.filter(action=JournalAction.CANDIDATE_PARSE_FAILED).exists()

    def test_missing_folder_keeps_candidate_in_work(
        self, incoming, anna, client_for, django_capture_on_commit_callbacks
    ):
        candidate = CandidateFactory.create(
            path="Gone", status=CandidateStatus.IN_PROGRESS, taken_by=anna
        )

        with django_capture_on_commit_callbacks(execute=True):
            client_for(anna).post(url(candidate, "reparse"))

        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.IN_PROGRESS
        assert candidate.parse_errors[0]["code"] == IssueCode.FOLDER_MISSING

    def test_choices_survive(self, incoming, anna, client_for, django_capture_on_commit_callbacks):
        candidate = analyzed(incoming)
        Candidate.objects.filter(pk=candidate.pk).update(
            status=CandidateStatus.IN_PROGRESS, taken_by=anna
        )
        # Исполнитель — вариант из имени папки вместо отмеченного тега.
        candidate.proposals.filter(field=ProposalField.ARTIST).update(is_selected=False)
        candidate.proposals.filter(field=ProposalField.ARTIST, source=ProposalSource.FOLDER).update(
            is_selected=True
        )
        ProposalFactory.create(
            candidate=candidate,
            field=ProposalField.EDITION,
            source=ProposalSource.USER,
            proposed_value="Remaster 2009",
            is_selected=True,
        )
        artist = ArtistFactory.create(name="The Beatles")
        album = AlbumFactory.create(artist=artist, title="Help!")
        Candidate.objects.filter(pk=candidate.pk).update(
            chosen_artist=artist,
            duplicate_decision=DuplicateDecision.NEW_EDITION,
            duplicate_album=album,
        )

        with django_capture_on_commit_callbacks(execute=True):
            client_for(anna).post(url(candidate, "reparse"))

        candidate.refresh_from_db()
        artist_choice = candidate.proposals.get(field=ProposalField.ARTIST, is_selected=True)
        assert artist_choice.source == ProposalSource.FOLDER
        edition = candidate.proposals.get(field=ProposalField.EDITION, is_selected=True)
        assert edition.proposed_value == "Remaster 2009"
        assert candidate.chosen_artist == artist
        assert candidate.duplicate_decision == DuplicateDecision.NEW_EDITION
        assert candidate.duplicate_album == album

    def test_choice_lost_when_variant_is_gone(
        self, incoming, anna, client_for, django_capture_on_commit_callbacks
    ):
        candidate = analyzed(incoming)
        Candidate.objects.filter(pk=candidate.pk).update(
            status=CandidateStatus.IN_PROGRESS, taken_by=anna
        )
        candidate.proposals.filter(field=ProposalField.ALBUM).update(
            is_selected=False, proposed_value="Старое"
        )
        candidate.proposals.filter(field=ProposalField.ALBUM, source=ProposalSource.FOLDER).update(
            is_selected=True
        )

        with django_capture_on_commit_callbacks(execute=True):
            client_for(anna).post(url(candidate, "reparse"))

        # Такого варианта разбор больше не нашёл — поле отмечается заново, как обычно.
        assert candidate.proposals.get(field=ProposalField.ALBUM, is_selected=True)

    def test_other_persons_candidate_forbidden(self, anna, boris, client_for):
        candidate = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=boris)

        response = client_for(anna).post(url(candidate, "reparse"))

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json() == {
            "detail": "Кандидат в работе у boris — разобрать заново его может только тот, кто взял."
        }

    @pytest.mark.parametrize(
        ("start", "message"),
        [
            (CandidateStatus.NEW, "Кандидат сейчас разбирается — дождитесь окончания разбора."),
            (
                CandidateStatus.ANALYZING,
                "Кандидат сейчас разбирается — дождитесь окончания разбора.",
            ),
            (CandidateStatus.ADDING, "Альбом уже добавляется в коллекцию."),
            (
                CandidateStatus.ACCEPTED,
                "Разобрать заново можно только открытого кандидата, а этот уже «Принят».",
            ),
            (
                CandidateStatus.REJECTED,
                "Разобрать заново можно только открытого кандидата, а этот уже «Отклонён».",
            ),
        ],
    )
    def test_closed_or_busy_is_conflict(self, start, message, anna, client_for):
        taken = anna if start == CandidateStatus.ADDING else None
        candidate = CandidateFactory.create(status=start, taken_by=taken)

        response = client_for(anna).post(url(candidate, "reparse"))

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json() == {"detail": message}

    def test_listener_forbidden(self, make_user, client_for):
        candidate = CandidateFactory.create(status=CandidateStatus.READY)

        response = client_for(make_user(Role.LISTENER)).post(url(candidate, "reparse"))

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_stale_card_is_conflict(self, anna, mocker):
        candidate = CandidateFactory.create(status=CandidateStatus.READY)
        # Пока человек жал кнопку, кандидата взял другой.
        mocker.patch.object(Candidate, "refresh_from_db")

        Candidate.objects.filter(pk=candidate.pk).update(status=CandidateStatus.ERROR)
        with pytest.raises(workflow.WrongStatusError, match="обновите карточку"):
            workflow.reparse(candidate, anna)


class TestWhileReparsing:
    def test_return_is_conflict(self, anna, client_for):
        candidate = CandidateFactory.create(status=CandidateStatus.ANALYZING, taken_by=anna)

        response = client_for(anna).post(url(candidate, "return"))

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json() == {
            "detail": "Кандидат разбирается заново — подождите окончания разбора."
        }

    def test_selection_is_conflict(self, anna, client_for):
        candidate = CandidateFactory.create(status=CandidateStatus.NEW, taken_by=anna)

        response = client_for(anna).put(url(candidate, "selection"), {}, format="json")

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json() == {
            "detail": "Кандидат разбирается заново — подождите окончания разбора."
        }

    def test_crash_returns_to_same_person(self, anna, mocker):
        candidate = CandidateFactory.create(status=CandidateStatus.NEW, taken_by=anna)
        mocker.patch.object(analysis, "_collect", side_effect=RuntimeError("сбой"))

        analysis.run_analysis(candidate.pk)

        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.IN_PROGRESS
        assert candidate.parse_errors[0]["code"] == IssueCode.ANALYSIS_FAILED

    def test_stuck_analysis_returns_to_same_person(self, anna):
        candidate = CandidateFactory.create(
            status=CandidateStatus.ANALYZING, taken_by=anna, analysis_attempts=1
        )
        Candidate.objects.filter(pk=candidate.pk).update(
            updated_at=timezone.now() - timedelta(hours=1)
        )

        analysis.reset_stuck()

        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.IN_PROGRESS
        assert candidate.parse_errors[0]["code"] == IssueCode.ANALYSIS_INTERRUPTED


class TestReject:
    @pytest.mark.parametrize("start", [CandidateStatus.READY, CandidateStatus.ERROR])
    def test_open_candidate_by_anyone(
        self, start, incoming, anna, client_for, django_capture_on_commit_callbacks
    ):
        (incoming / "Help!").mkdir()
        (incoming / "Help!/01.flac").write_bytes(b"x")
        candidate = CandidateFactory.create(path="Help!", status=start)

        with django_capture_on_commit_callbacks(execute=True):
            response = client_for(anna).post(url(candidate, "reject"), {"comment": "Не наше"})

        assert response.status_code == status.HTTP_200_OK
        card = response.json()
        assert card["status"] == CandidateStatus.REJECTED
        assert card["resolution_comment"] == "Не наше"
        candidate.refresh_from_db()
        assert candidate.finished_by == anna
        assert candidate.finished_at is not None
        assert candidate.trash_path == "rejected/Help!"
        assert not (incoming / "Help!").exists()
        entry = JournalEntry.objects.get(action=JournalAction.CANDIDATE_REJECT)
        assert entry.message == "Отклонён: Не наше"
        assert entry.details == {"comment": "Не наше"}

    def test_own_candidate_in_work(self, anna, client_for):
        candidate = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=anna)

        response = client_for(anna).post(url(candidate, "reject"))

        assert response.status_code == status.HTTP_200_OK
        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.REJECTED
        assert JournalEntry.objects.get(action=JournalAction.CANDIDATE_REJECT).message == (
            "Отклонён."
        )

    def test_other_persons_candidate_forbidden(self, anna, boris, client_for):
        candidate = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=boris)

        response = client_for(anna).post(url(candidate, "reject"))

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json() == {
            "detail": "Кандидат в работе у boris — отклонить его может только тот, кто взял."
        }

    @pytest.mark.parametrize(
        "start",
        [
            CandidateStatus.NEW,
            CandidateStatus.ANALYZING,
            CandidateStatus.ADDING,
            CandidateStatus.ACCEPTED,
            CandidateStatus.REJECTED,
        ],
    )
    def test_closed_or_busy_is_conflict(self, start, anna, client_for):
        taken = anna if start == CandidateStatus.ADDING else None
        candidate = CandidateFactory.create(status=start, taken_by=taken)

        response = client_for(anna).post(url(candidate, "reject"))

        assert response.status_code == status.HTTP_409_CONFLICT
        candidate.refresh_from_db()
        assert candidate.status == start

    def test_listener_forbidden(self, make_user, client_for):
        candidate = CandidateFactory.create(status=CandidateStatus.READY)

        response = client_for(make_user(Role.LISTENER)).post(url(candidate, "reject"))

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_comment_too_long(self, anna, client_for):
        candidate = CandidateFactory.create(status=CandidateStatus.READY)

        response = client_for(anna).post(url(candidate, "reject"), {"comment": "x" * 1001})

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_without_finish_right(self, make_user):
        user = make_user(permissions=("intake.view_candidate", "intake.take_candidate"))
        candidate = CandidateFactory.create(status=CandidateStatus.READY)

        with pytest.raises(workflow.NotAllowedError, match="принимать и отклонять"):
            workflow.reject(candidate, user)

    def test_without_take_right_cannot_reparse(self, make_user):
        user = make_user(permissions=("intake.view_candidate",))
        candidate = CandidateFactory.create(status=CandidateStatus.READY)

        with pytest.raises(workflow.NotAllowedError, match="работать с кандидатами"):
            workflow.reparse(candidate, user)

    def test_stale_card_is_conflict(self, anna, mocker):
        candidate = CandidateFactory.create(status=CandidateStatus.READY)
        mocker.patch.object(Candidate, "refresh_from_db")
        Candidate.objects.filter(pk=candidate.pk).update(status=CandidateStatus.ERROR)

        with pytest.raises(workflow.WrongStatusError, match="обновите карточку"):
            workflow.reject(candidate, anna)
