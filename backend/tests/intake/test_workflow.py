import pytest

from apps.audit.models import JournalAction, JournalEntry
from apps.intake import workflow
from apps.intake.models import Candidate, CandidateStatus, ProposalSource
from apps.users.roles import Role
from tests.factories import ArtistFactory, CandidateFactory, ProposalFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def anna(make_user):
    return make_user(Role.INTAKE, username="anna")


@pytest.fixture
def boris(make_user):
    return make_user(Role.INTAKE, username="boris")


@pytest.fixture
def owner(make_user):
    return make_user(Role.OWNER, username="owner")


def in_work(user, **fields) -> Candidate:
    return CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=user, **fields)


def journal(action: JournalAction) -> JournalEntry:
    return JournalEntry.objects.get(action=action)


class TestTake:
    def test_ready_candidate_taken(self, anna):
        candidate = CandidateFactory.create(status=CandidateStatus.READY)

        workflow.take(candidate, anna)

        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.IN_PROGRESS
        assert candidate.taken_by == anna
        assert candidate.taken_at is not None
        entry = journal(JournalAction.CANDIDATE_TAKE)
        assert (entry.user, entry.object_id) == (anna, candidate.pk)
        assert entry.message == "Взят в работу."

    def test_dictionary_artist_chosen(self, anna):
        artist = ArtistFactory.create(name="The Beatles")
        candidate = CandidateFactory.create(status=CandidateStatus.READY)
        ProposalFactory.create(candidate=candidate, proposed_value="BEATLES", is_selected=True)

        workflow.take(candidate, anna)

        candidate.refresh_from_db()
        assert candidate.chosen_artist == artist
        message = journal(JournalAction.CANDIDATE_TAKE).message
        assert message == "Взят в работу. Исполнитель — «The Beatles» из словаря."

    def test_new_artist_chosen_when_nobody_alike(self, anna):
        ArtistFactory.create(name="Queen")
        candidate = CandidateFactory.create(status=CandidateStatus.READY)
        ProposalFactory.create(candidate=candidate, proposed_value="Keane", is_selected=True)

        workflow.take(candidate, anna)

        candidate.refresh_from_db()
        assert (candidate.chosen_artist, candidate.new_artist_name) == (None, "Keane")
        assert journal(JournalAction.CANDIDATE_TAKE).message.endswith("новый «Keane».")

    def test_artist_from_file_when_nothing_selected(self, anna):
        candidate = CandidateFactory.create(status=CandidateStatus.READY)
        ProposalFactory.create(candidate=candidate, proposed_value="Keane", current_value="KEANE")

        workflow.take(candidate, anna)

        candidate.refresh_from_db()
        assert candidate.new_artist_name == "KEANE"

    @pytest.mark.parametrize(
        ("dictionary", "name"),
        [
            ([("Beatles", "")], "Beatlez"),
            ([("Nirvana", "американская группа"), ("Nirvana", "британская группа")], "Nirvana"),
        ],
        ids=["similar", "namesakes"],
    )
    def test_doubtful_artist_left_to_human(self, anna, dictionary, name):
        for artist, note in dictionary:
            ArtistFactory.create(name=artist, disambiguation=note)
        candidate = CandidateFactory.create(status=CandidateStatus.READY)
        ProposalFactory.create(candidate=candidate, proposed_value=name, is_selected=True)

        workflow.take(candidate, anna)

        candidate.refresh_from_db()
        assert (candidate.chosen_artist, candidate.new_artist_name) == (None, "")
        assert journal(JournalAction.CANDIDATE_TAKE).message == "Взят в работу."

    def test_earlier_choice_kept(self, anna):
        ArtistFactory.create(name="Queen")
        candidate = CandidateFactory.create(
            status=CandidateStatus.READY, new_artist_name="Queen II"
        )
        ProposalFactory.create(candidate=candidate, proposed_value="Queen", is_selected=True)

        workflow.take(candidate, anna)

        candidate.refresh_from_db()
        assert (candidate.chosen_artist, candidate.new_artist_name) == (None, "Queen II")

    @pytest.mark.parametrize(
        "status",
        [
            CandidateStatus.NEW,
            CandidateStatus.ANALYZING,
            CandidateStatus.ERROR,
            CandidateStatus.ACCEPTED,
            CandidateStatus.REJECTED,
        ],
    )
    def test_only_ready_candidate_can_be_taken(self, anna, status):
        candidate = CandidateFactory.create(status=status)

        with pytest.raises(workflow.WrongStatusError, match="готового к проверке"):
            workflow.take(candidate, anna)

        assert not JournalEntry.objects.exists()

    def test_candidate_in_work_names_holder(self, anna, boris):
        candidate = in_work(boris)

        with pytest.raises(workflow.WrongStatusError, match="уже в работе у boris"):
            workflow.take(candidate, anna)

    def test_candidate_being_added_cannot_be_taken(self, anna, boris):
        candidate = CandidateFactory.create(status=CandidateStatus.ADDING, taken_by=boris)

        with pytest.raises(workflow.WrongStatusError):
            workflow.take(candidate, anna)

    def test_second_of_two_simultaneous_takers_loses(self, anna, boris):
        candidate = CandidateFactory.create(status=CandidateStatus.READY)
        # Оба открыли карточку, пока кандидат был свободен.
        seen_by_anna = Candidate.objects.get(pk=candidate.pk)
        seen_by_boris = Candidate.objects.get(pk=candidate.pk)

        workflow.take(seen_by_anna, anna)
        with pytest.raises(workflow.WrongStatusError):
            workflow.take(seen_by_boris, boris)

        candidate.refresh_from_db()
        assert candidate.taken_by == anna

    def test_listener_cannot_take(self, make_user):
        candidate = CandidateFactory.create(status=CandidateStatus.READY)

        with pytest.raises(workflow.NotAllowedError):
            workflow.take(candidate, make_user(Role.LISTENER))

        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.READY


class TestReturn:
    def test_own_candidate_returned(self, anna):
        candidate = in_work(anna)

        workflow.return_to_queue(candidate, anna)

        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.READY
        assert (candidate.taken_by, candidate.taken_at) == (None, None)
        entry = journal(JournalAction.CANDIDATE_RELEASE)
        assert entry.message == "Возвращён в очередь."
        assert entry.details == {}

    def test_comment_goes_to_journal(self, anna):
        workflow.return_to_queue(in_work(anna), anna, "Не тот альбом, вернусь позже")

        assert journal(JournalAction.CANDIDATE_RELEASE).details == {
            "comment": "Не тот альбом, вернусь позже"
        }

    def test_choice_survives_return(self, anna):
        artist = ArtistFactory.create(name="The Beatles")
        candidate = in_work(anna, chosen_artist=artist, new_artist_disambiguation="")
        ProposalFactory.create(
            candidate=candidate, source=ProposalSource.USER, proposed_value="Help!"
        )

        workflow.return_to_queue(candidate, anna)

        candidate.refresh_from_db()
        assert candidate.chosen_artist == artist
        assert candidate.proposals.get().proposed_value == "Help!"

    def test_foreign_candidate_not_returned_without_right(self, anna, boris):
        candidate = in_work(boris)

        with pytest.raises(workflow.NotAllowedError, match="в работе у boris"):
            workflow.return_to_queue(candidate, anna)

        candidate.refresh_from_db()
        assert candidate.taken_by == boris

    def test_owner_returns_foreign_candidate(self, boris, owner):
        candidate = in_work(boris)

        workflow.return_to_queue(candidate, owner, "Висит третий день")

        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.READY
        entry = journal(JournalAction.CANDIDATE_RELEASE)
        assert entry.user == owner
        assert entry.message == "Возвращён в очередь владельцем, был в работе у boris."
        assert entry.details == {"comment": "Висит третий день", "taken_by": "boris"}

    def test_own_candidate_without_right(self, make_user):
        # Роль сняли, пока кандидат был в работе.
        user = make_user(Role.LISTENER)
        candidate = in_work(user)

        with pytest.raises(workflow.NotAllowedError, match="Нет права"):
            workflow.return_to_queue(candidate, user)

    @pytest.mark.parametrize(
        "status", [CandidateStatus.READY, CandidateStatus.ERROR, CandidateStatus.REJECTED]
    )
    def test_only_candidate_in_work_can_be_returned(self, anna, status):
        with pytest.raises(workflow.WrongStatusError):
            workflow.return_to_queue(CandidateFactory.create(status=status), anna)

    def test_candidate_changed_meanwhile(self, anna, mocker):
        candidate = in_work(anna)
        # Между чтением и обновлением кандидата успели перевести дальше.
        mocker.patch.object(Candidate.objects, "filter").return_value.update.return_value = 0

        with pytest.raises(workflow.WrongStatusError, match="обновите карточку"):
            workflow.return_to_queue(candidate, anna)

        assert not JournalEntry.objects.exists()


def test_name_of_deleted_user():
    assert workflow._name(None) == "удалённого пользователя"
