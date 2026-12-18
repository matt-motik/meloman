import pytest
from django.db import DatabaseError

from apps.audit.models import JournalAction, JournalEntry
from apps.core.models import ServiceSettings
from apps.intake import scanner
from apps.intake.issues import IssueCode
from apps.intake.models import Candidate, CandidateStatus
from apps.intake.tasks import scan_incoming
from tests.factories import CandidateFactory, UserFactory
from tests.intake.test_incoming import touch

pytestmark = pytest.mark.django_db


@pytest.fixture
def incoming(tmp_path):
    service = ServiceSettings.load()
    service.incoming_path = str(tmp_path)
    # Файлы в тестах только что созданы: без нуля все папки считались бы недописанными.
    service.settle_minutes = 0
    service.save()
    return tmp_path


def scan_journal() -> JournalEntry:
    return JournalEntry.objects.get(action=JournalAction.SCAN)


class TestNewCandidates:
    def test_folders_become_candidates(self, incoming):
        touch(incoming, "Beatles/1965 - Help!/01.flac", "Beatles/1969 - Abbey Road/01.flac")

        summary = scanner.scan()

        assert summary is not None
        assert summary.new == 2
        candidate = Candidate.objects.get(path="Beatles/1965 - Help!")
        assert candidate.status == CandidateStatus.NEW
        assert candidate.source == "Beatles"
        assert len(candidate.fingerprint) == 64

    def test_folder_with_error_becomes_error_candidate(self, incoming):
        touch(incoming, "01 - Yesterday.flac")

        scanner.scan()

        candidate = Candidate.objects.get(path="")
        assert candidate.status == CandidateStatus.ERROR
        assert candidate.parse_errors[0]["code"] == IssueCode.LOOSE_TRACKS

    def test_warnings_saved_with_candidate(self, incoming):
        touch(incoming, "Help!/01.flac", "Help!/scans.zip")

        scanner.scan()

        candidate = Candidate.objects.get()
        assert candidate.status == CandidateStatus.NEW
        assert [i["code"] for i in candidate.parse_errors] == [IssueCode.ARCHIVE]

    def test_closed_candidate_does_not_block_folder(self, incoming):
        touch(incoming, "Help!/01.flac")
        CandidateFactory.create(path="Help!", status=CandidateStatus.REJECTED)

        scanner.scan()

        assert Candidate.objects.filter(path="Help!").count() == 2


class TestRescan:
    def test_unchanged_folder_skipped(self, incoming):
        touch(incoming, "Help!/01.flac")
        scanner.scan()

        summary = scanner.scan()

        assert summary is not None
        assert (summary.new, summary.unchanged) == (0, 1)
        assert Candidate.objects.count() == 1

    @pytest.mark.parametrize(
        "status", [CandidateStatus.NEW, CandidateStatus.READY, CandidateStatus.ERROR]
    )
    def test_changed_folder_parsed_again(self, incoming, status):
        touch(incoming, "Help!/01.flac")
        CandidateFactory.create(
            path="Help!", status=status, fingerprint="old", analysis_attempts=2, parse_errors=[]
        )

        summary = scanner.scan()

        assert summary is not None
        assert summary.changed == 1
        candidate = Candidate.objects.get()
        assert candidate.status == CandidateStatus.NEW
        assert candidate.analysis_attempts == 0
        assert candidate.fingerprint != "old"

    def test_changed_folder_of_candidate_in_work_only_warned(self, incoming):
        touch(incoming, "Help!/01.flac")
        CandidateFactory.create(
            path="Help!",
            status=CandidateStatus.IN_PROGRESS,
            taken_by=UserFactory.create(),
            fingerprint="old",
        )

        first = scanner.scan()
        second = scanner.scan()

        candidate = Candidate.objects.get()
        assert candidate.status == CandidateStatus.IN_PROGRESS
        assert candidate.fingerprint == "old"
        assert [i["code"] for i in candidate.parse_errors] == [IssueCode.FOLDER_CHANGED]
        assert first is not None and second is not None
        assert (first.changed, second.changed) == (1, 0)

    def test_candidate_being_added_left_alone(self, incoming):
        # Пока альбом добавляется, его файлы уходят из Incoming — это не «изменение».
        touch(incoming, "Help!/01.flac")
        CandidateFactory.create(
            path="Help!",
            status=CandidateStatus.ADDING,
            taken_by=UserFactory.create(),
            fingerprint="old",
            parse_errors=[],
        )

        summary = scanner.scan()

        candidate = Candidate.objects.get()
        assert (candidate.status, candidate.fingerprint) == (CandidateStatus.ADDING, "old")
        assert candidate.parse_errors == []
        assert summary is not None
        assert summary.unchanged == 1


class TestVanished:
    def test_candidate_being_added_not_rejected(self, incoming):
        CandidateFactory.create(
            path="Help!", status=CandidateStatus.ADDING, taken_by=UserFactory.create()
        )

        summary = scanner.scan()

        assert summary is not None
        assert summary.vanished == 0
        assert Candidate.objects.get().status == CandidateStatus.ADDING

    def test_candidate_of_removed_folder_rejected(self, incoming):
        CandidateFactory.create(path="Help!", status=CandidateStatus.READY)

        summary = scanner.scan()

        assert summary is not None
        assert summary.vanished == 1
        candidate = Candidate.objects.get()
        assert candidate.status == CandidateStatus.REJECTED
        assert candidate.finished_at is not None
        assert candidate.finished_by is None
        assert candidate.resolution_comment == "Папка удалена из Incoming."
        assert JournalEntry.objects.filter(action=JournalAction.CANDIDATE_REJECT).count() == 1

    def test_disc_folder_merged_into_album(self, incoming):
        touch(incoming, "Past Times CD1/01.flac", "Past Times CD2/01.flac")
        CandidateFactory.create(path="Past Times CD2", status=CandidateStatus.READY)

        scanner.scan()

        old = Candidate.objects.get(path="Past Times CD2")
        assert old.status == CandidateStatus.REJECTED
        assert "«Past Times CD1»" in old.resolution_comment
        assert Candidate.objects.get(path="Past Times CD1").status == CandidateStatus.NEW

    def test_folder_still_writing_is_not_vanished(self, incoming):
        touch(incoming, "Help!/01.flac", "Help!/02.flac.part")
        CandidateFactory.create(path="Help!", status=CandidateStatus.READY)

        scanner.scan()

        assert Candidate.objects.get().status == CandidateStatus.READY

    def test_unreadable_folder_is_not_vanished(self, incoming):
        touch(incoming, "Locked/Help!/01.flac")
        CandidateFactory.create(path="Locked/Help!", status=CandidateStatus.READY)
        (incoming / "Locked").chmod(0)
        try:
            summary = scanner.scan()
        finally:
            (incoming / "Locked").chmod(0o755)

        assert summary is not None
        assert summary.errors == [{"path": "Locked", "message": summary.errors[0]["message"]}]
        assert Candidate.objects.get().status == CandidateStatus.READY


class TestWriting:
    def test_recent_folder_waits(self, incoming):
        service = ServiceSettings.load()
        service.settle_minutes = 5
        service.save()
        touch(incoming, "Help!/01.flac")

        summary = scanner.scan()

        assert summary is not None
        assert summary.writing == 1
        assert not Candidate.objects.exists()

    def test_partial_download_waits(self, incoming):
        touch(incoming, "Help!/01.flac", "Help!/02.flac.!qB")

        summary = scanner.scan()

        assert summary is not None
        assert summary.writing == 1


class TestJournalAndErrors:
    def test_one_journal_entry_with_totals(self, incoming):
        touch(incoming, "Help!/01.flac", "Abbey Road/01.flac")
        user = UserFactory.create()

        scanner.scan(user)

        entry = scan_journal()
        assert entry.user == user
        assert entry.details["new"] == 2
        assert entry.message.startswith("Сканирование Incoming: новых 2")

    def test_missing_incoming(self, tmp_path):
        service = ServiceSettings.load()
        service.incoming_path = str(tmp_path / "not-mounted")
        service.save()
        CandidateFactory.create(path="Help!", status=CandidateStatus.READY)

        assert scanner.scan() is None

        assert JournalEntry.objects.get().action == JournalAction.ERROR
        assert Candidate.objects.get().status == CandidateStatus.READY

    def test_error_on_one_folder_does_not_stop_scan(self, incoming, mocker):
        touch(incoming, "Abbey Road/01.flac", "Help!/01.flac")
        sync = scanner._sync

        def failing(album, *args):
            if album.path == "Abbey Road":
                raise DatabaseError("нет связи с базой")
            return sync(album, *args)

        mocker.patch.object(scanner, "_sync", failing)

        summary = scanner.scan()

        assert summary is not None
        assert summary.new == 1
        assert summary.errors == [{"path": "Abbey Road", "message": "нет связи с базой"}]
        assert Candidate.objects.get().path == "Help!"

    def test_task_passes_user(self, incoming):
        touch(incoming, "Help!/01.flac")
        user = UserFactory.create()

        scan_incoming(user_id=user.pk)

        assert scan_journal().user == user
