import logging

import pytest
from django.utils import timezone
from rest_framework import status

from apps.audit.models import JournalAction, JournalEntry
from apps.core.models import ServiceSettings
from apps.intake import tasks, workflow
from apps.intake.issues import IssueCode, error
from apps.intake.models import (
    Candidate,
    CandidateStatus,
    DuplicateDecision,
    Proposal,
    ProposalField,
    ProposalSource,
)
from apps.users.roles import Role
from tests.factories import (
    AlbumFactory,
    ArtistFactory,
    CandidateFactory,
    CandidateTrackFactory,
    ProposalFactory,
    TrackFactory,
)
from tests.intake.test_analysis import DEMO_CUE, cue, flac, mojibake

pytestmark = pytest.mark.django_db

CANDIDATES = "/api/v1/candidates/"


def url(candidate, name):
    return f"{CANDIDATES}{candidate.pk}/{name}/"


@pytest.fixture
def anna(make_user):
    return make_user(Role.INTAKE, username="anna")


@pytest.fixture
def boris(make_user):
    return make_user(Role.INTAKE, username="boris")


@pytest.fixture
def add_to_collection(mocker):
    return mocker.patch.object(tasks.add_to_collection, "delay")


@pytest.fixture
def move_rejected(mocker):
    return mocker.patch.object(tasks.move_rejected, "delay")


@pytest.fixture
def accept(anna, client_for, django_capture_on_commit_callbacks):
    """POST подтверждения; задачи после коммита выполняются сразу."""

    def send(candidate, data=None, user=None):
        client = client_for(user or anna)
        with django_capture_on_commit_callbacks(execute=True):
            return client.post(url(candidate, "accept"), data or {}, format="json")

    return send


def ready(anna, **fields):
    """Кандидат в работе у anna, которого можно подтверждать: всё выбрано."""
    fields.setdefault("quality", "FLAC 16-44")
    if "chosen_artist" not in fields:
        fields["chosen_artist"] = ArtistFactory.create()
    candidate = CandidateFactory.create(
        status=CandidateStatus.IN_PROGRESS, taken_by=anna, taken_at=timezone.now(), **fields
    )
    ProposalFactory.create(
        candidate=candidate, field=ProposalField.ALBUM, proposed_value="Risk", is_selected=True
    )
    track = CandidateTrackFactory.create(candidate=candidate, disc_number=1, track_number=1)
    ProposalFactory.create(
        candidate=candidate,
        track=track,
        field=ProposalField.TRACK_TITLE,
        proposed_value="Insomnia",
        is_selected=True,
    )
    return candidate


class TestAccept:
    def test_accepted(self, anna, accept, add_to_collection):
        candidate = ready(anna)

        response = accept(candidate)

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["status"] == CandidateStatus.ADDING
        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.ADDING
        assert candidate.finished_by == anna
        assert candidate.taken_by == anna
        # «Принят» ставит добавление в коллекцию, а не подтверждение.
        assert candidate.finished_at is None
        entry = JournalEntry.objects.get(action=JournalAction.CANDIDATE_ACCEPT)
        assert entry.user == anna
        assert entry.object_id == candidate.pk
        add_to_collection.assert_called_once_with(candidate.pk)

    def test_selection_saved_in_same_request(self, anna, accept, add_to_collection):
        candidate = ready(anna, chosen_artist=None)

        response = accept(candidate, {"artist": {"name": "Мельница"}})

        assert response.status_code == status.HTTP_200_OK
        candidate.refresh_from_db()
        assert candidate.new_artist_name == "Мельница"
        assert candidate.status == CandidateStatus.ADDING
        assert JournalEntry.objects.filter(action=JournalAction.CANDIDATE_EDIT).count() == 1

    def test_selection_kept_when_not_ready(self, anna, accept, add_to_collection):
        candidate = ready(anna, chosen_artist=None)

        response = accept(candidate, {"fields": [{"field": "album", "value": "Risk (Japan)"}]})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert list(response.json()) == ["artist"]
        # Правки не пропали: в следующий раз человек подтвердит, не вводя их снова.
        own = Proposal.objects.get(candidate=candidate, source=ProposalSource.USER)
        assert own.proposed_value == "Risk (Japan)"
        assert own.is_selected
        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.IN_PROGRESS
        add_to_collection.assert_not_called()

    def test_bad_selection_is_400_from_set(self, anna, accept):
        candidate = ready(anna)

        response = accept(candidate, {"fields": [{"field": "year", "value": "двадцатый"}]})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "fields" in response.json()


class TestNotReady:
    def problems(self, accept, candidate):
        response = accept(candidate)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        return response.json()

    def test_parse_errors(self, anna, accept):
        candidate = ready(
            anna, parse_errors=[error(IssueCode.MIXED_ALBUMS, "Файлы разных альбомов.")]
        )

        assert list(self.problems(accept, candidate)) == ["parse_errors"]

    def test_no_artist(self, anna, accept):
        candidate = ready(anna, chosen_artist=None)

        assert self.problems(accept, candidate) == {
            "artist": ["Выберите исполнителя: существующего из словаря или нового."]
        }

    def test_chosen_artist_trashed(self, anna, accept):
        candidate = ready(anna, chosen_artist=ArtistFactory.create(deleted_at=timezone.now()))

        assert "удалён" in self.problems(accept, candidate)["artist"][0]

    def test_no_album_title(self, anna, accept):
        candidate = ready(anna)
        candidate.proposals.filter(field=ProposalField.ALBUM).update(is_selected=False)

        assert self.problems(accept, candidate)["fields"] == [
            {
                "field": "album",
                "track": None,
                "message": "Выберите название альбома — в файлах его нет.",
            }
        ]

    def test_as_is_title_from_file_is_enough(self, anna, accept, add_to_collection):
        candidate = ready(anna)
        candidate.proposals.filter(field=ProposalField.ALBUM).update(
            is_selected=False, current_value="Risk"
        )

        assert accept(candidate).status_code == status.HTTP_200_OK

    def test_no_track_title(self, anna, accept):
        candidate = ready(anna)
        track = CandidateTrackFactory.create(candidate=candidate, disc_number=2, track_number=3)
        unnumbered = CandidateTrackFactory.create(candidate=candidate, track_number=None)

        fields = self.problems(accept, candidate)["fields"]

        # По порядку треков: сначала диск 1, потом диск 2.
        assert fields == [
            {
                "field": "track_title",
                "track": unnumbered.pk,
                "message": "Трек 1-??: выберите название — в файле его нет.",
            },
            {
                "field": "track_title",
                "track": track.pk,
                "message": "Трек 2-03: выберите название — в файле его нет.",
            },
        ]

    def test_duplicate_decision_required(self, anna, accept):
        candidate = ready(anna, duplicate_album=AlbumFactory.create())

        assert list(self.problems(accept, candidate)) == ["duplicate"]

    def test_similar_album_in_collection_needs_decision(self, anna, accept):
        # Разбор похожего альбома не нашёл, но в коллекции он есть: решение всё равно нужно.
        megadeth = ArtistFactory.create(name="Megadeth")
        AlbumFactory.create(artist=megadeth, title="Risk")
        candidate = ready(anna, chosen_artist=megadeth)
        ProposalFactory.create(
            candidate=candidate,
            field=ProposalField.ARTIST,
            proposed_value="Megadeth",
            is_selected=True,
        )

        assert list(self.problems(accept, candidate)) == ["duplicate"]

    def test_decision_album_gone(self, anna, accept):
        album = AlbumFactory.create(deleted_at=timezone.now())
        candidate = ready(
            anna, duplicate_decision=DuplicateDecision.NEW_EDITION, duplicate_album=album
        )

        assert "больше нет" in self.problems(accept, candidate)["duplicate"][0]

    def test_new_edition_same_as_collection(self, anna, accept):
        album = AlbumFactory.create(edition="", quality="FLAC 16-44")
        candidate = ready(
            anna, duplicate_decision=DuplicateDecision.NEW_EDITION, duplicate_album=album
        )

        assert "том же издании" in self.problems(accept, candidate)["duplicate"][0]

    def test_extend_with_existing_disc(self, anna, accept):
        album = AlbumFactory.create()
        TrackFactory.create(album=album, disc_number=1)
        candidate = ready(anna, duplicate_decision=DuplicateDecision.EXTEND, duplicate_album=album)

        assert "Диски 1" in self.problems(accept, candidate)["duplicate"][0]

    def test_everything_missing_at_once(self, anna, accept):
        candidate = ready(
            anna,
            chosen_artist=None,
            duplicate_album=AlbumFactory.create(),
            parse_errors=[error(IssueCode.NO_AUDIO, "Нет аудио.")],
        )
        candidate.proposals.update(is_selected=False)

        assert set(self.problems(accept, candidate)) == {
            "parse_errors",
            "artist",
            "fields",
            "duplicate",
        }


class TestDuplicateDecisions:
    def test_new_edition(self, anna, accept, add_to_collection):
        album = AlbumFactory.create(edition="EU", quality="FLAC 16-44")
        candidate = ready(
            anna, duplicate_decision=DuplicateDecision.NEW_EDITION, duplicate_album=album
        )

        assert accept(candidate).json()["status"] == CandidateStatus.ADDING

    def test_extend(self, anna, accept, add_to_collection):
        album = AlbumFactory.create()
        TrackFactory.create(album=album, disc_number=2)
        candidate = ready(anna, duplicate_decision=DuplicateDecision.EXTEND, duplicate_album=album)

        assert accept(candidate).json()["status"] == CandidateStatus.ADDING

    def test_replace_needs_deletion_right(self, anna, accept, add_to_collection):
        candidate = ready(
            anna,
            duplicate_decision=DuplicateDecision.REPLACE,
            duplicate_album=AlbumFactory.create(),
        )

        response = accept(candidate)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "Удаление" in response.json()["detail"]
        add_to_collection.assert_not_called()

    def test_replace_with_deletion_right(self, make_user, accept, add_to_collection):
        vera = make_user(Role.INTAKE, Role.DELETION)
        candidate = ready(
            vera,
            duplicate_decision=DuplicateDecision.REPLACE,
            duplicate_album=AlbumFactory.create(),
        )

        assert accept(candidate, user=vera).json()["status"] == CandidateStatus.ADDING

    def test_reject_decision_rejects_candidate(
        self, anna, accept, add_to_collection, move_rejected
    ):
        album = AlbumFactory.create(title="Risk")
        candidate = ready(
            anna,
            chosen_artist=None,
            duplicate_decision=DuplicateDecision.REJECT,
            duplicate_album=album,
        )

        response = accept(candidate)

        # Отклоняет, даже если для подтверждения чего-то не хватало: выбор уже не нужен.
        assert response.status_code == status.HTTP_200_OK
        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.REJECTED
        assert candidate.finished_by == anna
        assert candidate.resolution_comment == f"Такой альбом уже есть в коллекции: «{album}»."
        move_rejected.assert_called_once_with(candidate.pk)
        add_to_collection.assert_not_called()

    def test_reject_decision_without_album(self, anna, accept, move_rejected):
        candidate = ready(anna, duplicate_decision=DuplicateDecision.REJECT)

        accept(candidate)

        candidate.refresh_from_db()
        assert candidate.resolution_comment == "Такой альбом уже есть в коллекции."


class TestAccess:
    def test_not_in_work(self, anna, accept):
        candidate = ready(anna)
        Candidate.objects.filter(pk=candidate.pk).update(
            status=CandidateStatus.READY, taken_by=None
        )

        assert accept(candidate).status_code == status.HTTP_409_CONFLICT

    def test_foreign_candidate(self, anna, boris, accept):
        candidate = ready(anna)

        response = accept(candidate, {"artist": {"name": "Мельница"}}, user=boris)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        # Чужому кандидату набор не сохраняется.
        candidate.refresh_from_db()
        assert candidate.new_artist_name == ""

    def test_listener(self, anna, make_user, accept):
        candidate = ready(anna)

        response = accept(candidate, user=make_user(Role.LISTENER))

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_take_right_alone_is_not_enough(self, anna, make_user):
        taker = make_user(permissions=("intake.take_candidate",))
        candidate = ready(taker)

        with pytest.raises(workflow.NotAllowedError):
            workflow.accept(candidate, taker)

    def test_changed_between_check_and_move(self, anna, mocker):
        candidate = ready(anna)
        mocker.patch.object(workflow, "_move", return_value=False)

        with pytest.raises(workflow.WrongStatusError):
            workflow.accept(candidate, anna)


class TestAddToCollection:
    def test_task_leaves_candidate_waiting(self, anna, caplog):
        candidate = ready(anna)
        Candidate.objects.filter(pk=candidate.pk).update(status=CandidateStatus.ADDING)

        with caplog.at_level(logging.WARNING):
            tasks.add_to_collection(candidate.pk)

        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.ADDING
        assert "ещё не реализовано" in caplog.text


class TestHistory:
    def test_entries_of_this_candidate_newest_first(
        self, anna, accept, add_to_collection, client_for
    ):
        candidate = ready(anna, chosen_artist=None)
        other = ready(anna)
        workflow.reparse(other, anna)
        accept(candidate, {"artist": {"name": "Мельница"}})

        response = client_for(anna).get(url(candidate, "history"))

        assert response.status_code == status.HTTP_200_OK
        page = response.json()
        actions = [entry["action"] for entry in page["results"]]
        assert actions == [JournalAction.CANDIDATE_ACCEPT, JournalAction.CANDIDATE_EDIT]
        assert page["count"] == 2
        assert {entry["target"]["id"] for entry in page["results"]} == {candidate.pk}

    def test_listener_sees_history(self, anna, make_user, client_for):
        candidate = ready(anna)
        workflow.reparse(candidate, anna)

        response = client_for(make_user(Role.LISTENER)).get(url(candidate, "history"))

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["results"][0]["action"] == JournalAction.CANDIDATE_REPARSE


class TestDemoFlow:
    """Сквозной путь «грязного» альбома: от папки в Incoming до «добавляется»."""

    def test_dirty_album_to_collection_queue(
        self, tmp_path, anna, client_for, django_capture_on_commit_callbacks, add_to_collection
    ):
        service = ServiceSettings.load()
        service.incoming_path = str(tmp_path)
        service.settle_minutes = 0
        service.save()
        beatles = ArtistFactory.create(name="The Beatles")
        flac(
            tmp_path,
            "BEATLES - Помощь!/CDImage.flac",
            seconds=300,
            ARTIST="BEATLES",
            ALBUM=mojibake("Помощь!"),
            DATE="1965",
        )
        cue(tmp_path, "BEATLES - Помощь!/CDImage.cue", DEMO_CUE, "cp1251")

        tasks.scan_incoming()

        candidate = Candidate.objects.get()
        assert candidate.status == CandidateStatus.READY
        client = client_for(anna)
        assert client.post(url(candidate, "take")).status_code == status.HTTP_200_OK
        card = client.get(f"{CANDIDATES}{candidate.pk}/").json()
        titles = [
            p["proposed_value"]
            for track in card["tracks"]
            for p in track["proposals"]
            if p["field"] == "track_title" and p["is_selected"]
        ]
        assert titles == ["Вчера", "Помогите!"]
        response = client.put(
            url(candidate, "selection"), {"artist": {"id": beatles.pk}}, format="json"
        )
        assert response.status_code == status.HTTP_200_OK

        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(url(candidate, "accept"), {}, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["status"] == CandidateStatus.ADDING
        add_to_collection.assert_called_once_with(candidate.pk)
        history = client.get(url(candidate, "history")).json()["results"]
        actions = [entry["action"] for entry in history]
        assert actions[:3] == [
            JournalAction.CANDIDATE_ACCEPT,
            JournalAction.CANDIDATE_EDIT,
            JournalAction.CANDIDATE_TAKE,
        ]
        assert actions[-1] == JournalAction.CANDIDATE_PARSED
