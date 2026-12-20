import errno
import re
from datetime import datetime
from pathlib import Path

import pytest
from django.utils import timezone

from apps.audit.models import JournalAction, JournalEntry
from apps.core.models import ServiceSettings
from apps.intake import scanner, trash
from apps.intake.models import Candidate, CandidateStatus
from apps.intake.tasks import move_rejected
from tests.factories import AlbumFactory, CandidateFactory
from tests.intake.test_incoming import touch

pytestmark = pytest.mark.django_db

STAMP = re.compile(r"\(\d{4}-\d{2}-\d{2} \d{2}-\d{2}-\d{2}\)")


@pytest.fixture
def incoming(tmp_path):
    service = ServiceSettings.load()
    service.incoming_path = str(tmp_path / "incoming")
    service.trash_path = str(tmp_path / "trash")
    service.settle_minutes = 0
    service.save()
    (tmp_path / "incoming").mkdir()
    return tmp_path / "incoming"


@pytest.fixture
def rejected(incoming):
    return incoming.parent / "trash" / trash.REJECTED_FOLDER


def reject(path: str) -> Candidate:
    candidate = CandidateFactory.create(path=path, status=CandidateStatus.REJECTED)
    move_rejected(candidate.pk)
    candidate.refresh_from_db()
    return candidate


def moved_message() -> str:
    return JournalEntry.objects.get(action=JournalAction.FILES_MOVE).message


class TestFolders:
    def test_folder_keeps_its_path(self, incoming, rejected):
        touch(incoming, "Beatles/Help!/01.flac", "Beatles/Help!/cover.jpg")

        candidate = reject("Beatles/Help!")

        assert (rejected / "Beatles/Help!/01.flac").exists()
        assert (rejected / "Beatles/Help!/cover.jpg").exists()
        assert candidate.trash_path == "rejected/Beatles/Help!"
        assert (
            moved_message() == "Перенесено в корзину: «Beatles/Help!» → «rejected/Beatles/Help!»."
        )

    def test_empty_parent_removed(self, incoming):
        touch(incoming, "Beatles/Help!/01.flac", "Beatles/@eaDir/Help!/SYNOINDEX_MEDIA_INFO")

        reject("Beatles/Help!")

        # Кроме служебной папки DSM, в «Beatles» ничего не осталось — её больше нет.
        assert not (incoming / "Beatles").exists()
        assert incoming.exists()

    def test_parent_with_other_album_kept(self, incoming):
        touch(incoming, "Beatles/Help!/01.flac", "Beatles/Abbey Road/01.flac")

        reject("Beatles/Help!")

        assert (incoming / "Beatles/Abbey Road/01.flac").exists()

    def test_sibling_discs_moved_together(self, incoming, rejected):
        touch(incoming, "BN/Past Times CD1/01.flac", "BN/Past Times CD2/01.flac")

        candidate = reject("BN/Past Times CD1")

        assert (rejected / "BN/Past Times CD1/01.flac").exists()
        assert (rejected / "BN/Past Times CD2/01.flac").exists()
        assert not (incoming / "BN").exists()
        assert candidate.trash_path == "rejected/BN/Past Times CD1"

    def test_disc_subfolders_moved_with_album(self, incoming, rejected):
        touch(incoming, "White/CD1/01.flac", "White/CD2/01.flac", "White/Scans/front.jpg")

        reject("White")

        assert (rejected / "White/CD1/01.flac").exists()
        assert (rejected / "White/CD2/01.flac").exists()
        assert (rejected / "White/Scans/front.jpg").exists()

    def test_folder_without_audio_still_moved(self, incoming, rejected):
        touch(incoming, "Help!/cover.jpg")

        candidate = reject("Help!")

        assert (rejected / "Help!/cover.jpg").exists()
        assert candidate.trash_path == "rejected/Help!"


class TestNames:
    def test_taken_name_gets_date(self, incoming, rejected):
        touch(incoming, "Help!/01.flac")
        touch(rejected, "Help!/old.flac")

        candidate = reject("Help!")

        assert (rejected / "Help!/old.flac").exists()
        assert STAMP.search(candidate.trash_path)
        assert (incoming.parent / "trash" / candidate.trash_path / "01.flac").exists()

    def test_same_second_gets_number(self, incoming, rejected, mocker):
        mocker.patch.object(
            trash.timezone,
            "localtime",
            return_value=timezone.make_aware(datetime(2026, 12, 18, 10, 0, 0)),
        )
        touch(incoming, "Help!/01.flac")
        touch(rejected, "Help!/a.flac", "Help! (2026-12-18 10-00-00)/b.flac")

        candidate = reject("Help!")

        assert candidate.trash_path == "rejected/Help! (2026-12-18 10-00-00) 2"


class TestLooseTracks:
    def test_only_tracks_from_root_moved(self, incoming, rejected):
        touch(incoming, "01 - Yesterday.flac", "02 - Help!.wma", "notes.txt", "Help!/01.flac")

        candidate = reject("")

        folder = incoming.parent / "trash" / candidate.trash_path
        assert candidate.trash_path.startswith("rejected/Incoming (")
        assert sorted(p.name for p in folder.iterdir()) == ["01 - Yesterday.flac", "02 - Help!.wma"]
        assert (incoming / "notes.txt").exists()
        assert (incoming / "Help!/01.flac").exists()

    def test_no_tracks_left(self, incoming):
        touch(incoming, "Help!/01.flac")

        candidate = reject("")

        assert candidate.trash_path == ""
        assert "уже нет" in moved_message()


class TestProblems:
    def test_trash_on_other_volume_copied(self, incoming, rejected, mocker):
        touch(incoming, "Help!/01.flac")
        rename = Path.rename

        def cross_device(self, target):
            if self.name == "Help!":
                raise OSError(errno.EXDEV, "Invalid cross-device link")
            return rename(self, target)

        mocker.patch.object(Path, "rename", cross_device)

        candidate = reject("Help!")

        assert (rejected / "Help!/01.flac").exists()
        assert not (incoming / "Help!").exists()
        assert candidate.trash_path == "rejected/Help!"

    def test_folder_already_gone(self, incoming):
        candidate = reject("Help!")

        assert candidate.trash_path == ""
        assert moved_message() == (
            "Папки «Help!» уже нет в Incoming — переносить в корзину нечего."
        )

    def test_no_permission(self, incoming):
        touch(incoming, "Beatles/Help!/01.flac")
        (incoming / "Beatles").chmod(0o555)
        try:
            candidate = reject("Beatles/Help!")
        finally:
            (incoming / "Beatles").chmod(0o755)

        assert candidate.status == CandidateStatus.REJECTED
        assert candidate.trash_path == ""
        assert (incoming / "Beatles/Help!/01.flac").exists()
        entry = JournalEntry.objects.get(action=JournalAction.ERROR)
        assert entry.message.startswith("Не удалось перенести «Beatles/Help!» в корзину")
        assert entry.details == {"path": "Beatles/Help!"}

    def test_open_candidate_not_moved(self, incoming):
        touch(incoming, "Help!/01.flac")
        candidate = CandidateFactory.create(path="Help!", status=CandidateStatus.READY)

        move_rejected(candidate.pk)

        assert (incoming / "Help!/01.flac").exists()
        assert not JournalEntry.objects.exists()


class TestAlbums:
    @pytest.fixture
    def collection(self, tmp_path):
        service = ServiceSettings.load()
        service.collection_path = str(tmp_path / "collection")
        service.trash_path = str(tmp_path / "trash")
        service.save()
        (tmp_path / "collection").mkdir()
        return tmp_path / "collection"

    @pytest.fixture
    def albums(self, collection):
        return collection.parent / "trash" / trash.COLLECTION_FOLDER

    def test_folder_keeps_its_path(self, collection, albums):
        touch(collection, "Beatles/Help!/01.flac", "Beatles/Help!/Scans/front.jpg")
        album = AlbumFactory.create(path="Beatles/Help!")

        moved = trash.move_album_to_trash(album)

        assert moved == "collection/Beatles/Help!"
        assert (albums / "Beatles/Help!/01.flac").exists()
        assert (albums / "Beatles/Help!/Scans/front.jpg").exists()
        assert not (collection / "Beatles/Help!").exists()

    def test_empty_artist_folder_removed_but_not_the_collection(self, collection):
        touch(collection, "Beatles/Help!/01.flac")

        trash.move_album_to_trash(AlbumFactory.create(path="Beatles/Help!"))

        assert list(collection.iterdir()) == []

    def test_artist_folder_with_other_album_kept(self, collection):
        touch(collection, "Beatles/Help!/01.flac", "Beatles/Abbey Road/01.flac")

        trash.move_album_to_trash(AlbumFactory.create(path="Beatles/Help!"))

        assert (collection / "Beatles/Abbey Road/01.flac").exists()

    def test_taken_name_gets_date(self, collection, albums):
        touch(collection, "Beatles/Help!/01.flac")
        touch(albums, "Beatles/Help!/earlier.flac")

        moved = trash.move_album_to_trash(AlbumFactory.create(path="Beatles/Help!"))

        assert moved is not None
        assert STAMP.search(moved)
        assert (albums / "Beatles/Help!/earlier.flac").exists()
        assert (albums.parent / moved / "01.flac").exists()

    def test_missing_folder_gives_nothing(self, collection, albums):
        assert trash.move_album_to_trash(AlbumFactory.create(path="Beatles/Help!")) is None
        assert not albums.exists()


def test_rejected_folder_not_found_again(incoming):
    touch(incoming, "Help!/01.flac", "Abbey Road/01.flac")
    reject("Help!")

    summary = scanner.scan()

    assert summary is not None
    assert summary.new == 1
    assert list(
        Candidate.objects.filter(status=CandidateStatus.NEW).values_list("path", flat=True)
    ) == ["Abbey Road"]
