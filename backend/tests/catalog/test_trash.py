import errno
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone

from apps.audit.models import JournalAction, JournalEntry
from apps.catalog import tasks, trash
from apps.catalog.models import Album, Artist, Track, TrackArtist
from apps.core.models import ServiceSettings
from apps.intake.models import Candidate, CandidateStatus
from apps.reports.models import Report
from apps.users.roles import Role
from tests.factories import (
    AlbumFactory,
    ArtistFactory,
    CandidateFactory,
    ReportFactory,
    TrackArtistFactory,
    TrackFactory,
)
from tests.intake.test_incoming import touch

pytestmark = pytest.mark.django_db

HELP = "The Beatles/1965 - Help!"
IN_TRASH = f"collection/{HELP}"
NO_ACCESS = "Отказано в доступе"


@pytest.fixture
def folders(tmp_path):
    """Коллекция и корзина — во временных папках."""
    service = ServiceSettings.load()
    names = ("collection", "trash")
    for name in names:
        (tmp_path / name).mkdir()
        setattr(service, f"{name}_path", str(tmp_path / name))
    service.save()
    return SimpleNamespace(**{name: tmp_path / name for name in names})


@pytest.fixture
def denis(make_user):
    return make_user(Role.DELETION, username="denis")


@pytest.fixture
def sync(mocker):
    return mocker.patch.object(tasks.sync_album_files, "delay")


def make_album(folders, artist=None, title="Help!", *, content=b"x", **fields):
    """Альбом с двумя треками и папкой в коллекции."""
    artist = artist or Artist.objects.get_or_create(name="The Beatles")[0]
    fields.setdefault("quality", "FLAC 16-44")
    album = AlbumFactory.create(artist=artist, title=title, **fields)
    for number in (1, 2):
        TrackFactory.create(album=album, track_number=number, path=f"{album.path}/0{number}.flac")
    touch(folders.collection, f"{album.path}/01.flac", f"{album.path}/02.flac", content=content)
    return album


def trashed(folders, user, **fields):
    """Альбом, уже перенесённый в корзину."""
    album = make_album(folders, **fields)
    trash.trash_album(album, user)
    return album


def entries(action):
    return JournalEntry.objects.filter(action=action)


class TestTrashAlbum:
    def test_folder_moves_to_trash(self, folders, denis):
        album = make_album(folders, path=HELP)

        trash.trash_album(album, denis)

        assert not (folders.collection / HELP).exists()
        # Папка исполнителя опустела и убрана.
        assert not (folders.collection / "The Beatles").exists()
        assert (folders.trash / IN_TRASH / "01.flac").exists()
        assert (folders.trash / IN_TRASH / "02.flac").exists()
        album.refresh_from_db()
        assert album.deleted_at is not None
        assert album.deleted_by == denis
        assert album.trash_path == IN_TRASH
        assert album.path == HELP
        assert album.tracks.count() == 2

    def test_journal(self, folders, denis):
        album = make_album(folders, path=HELP, title="Help!", year=1965)

        trash.trash_album(album, denis)

        entry = entries(JournalAction.TRASH).get()
        assert entry.user == denis
        assert entry.object_id == album.pk
        assert entry.message == "Альбом «The Beatles — Help! (1965)» перенесён в корзину."
        assert entry.details == {"path": HELP, "trash_path": IN_TRASH}

    def test_folder_already_gone(self, folders, denis):
        album = AlbumFactory.create(path=HELP)

        trash.trash_album(album, denis)

        album.refresh_from_db()
        assert album.deleted_at is not None
        assert album.trash_path == ""
        entry = entries(JournalAction.TRASH).get()
        assert entry.message.endswith(" Папки на диске уже не было.")
        assert not any(folders.trash.iterdir())

    def test_failure_leaves_the_album_as_it_was(self, folders, denis, mocker):
        album = make_album(folders, path=HELP)
        mocker.patch.object(
            trash, "move_album_to_trash", side_effect=OSError(errno.EACCES, NO_ACCESS)
        )

        with pytest.raises(OSError, match=NO_ACCESS):
            trash.trash_album(album, denis)

        album.refresh_from_db()
        assert album.deleted_at is None
        assert album.deleted_by is None
        assert album.trash_path == ""
        assert not entries(JournalAction.TRASH).exists()


class TestRestoreAlbum:
    def test_folder_returns_to_the_collection(self, folders, denis, sync):
        album = trashed(folders, denis, path=HELP, content=b"audio")

        trash.restore_album(album, denis)

        assert (folders.collection / HELP / "01.flac").read_bytes() == b"audio"
        assert (folders.collection / HELP / "02.flac").exists()
        # В корзине не остаётся ни папки, ни опустевших папок над ней.
        assert not (folders.trash / "collection").exists()
        album.refresh_from_db()
        assert album.deleted_at is None
        assert album.deleted_by is None
        assert album.trash_path == ""
        assert Album.objects.active().get() == album

    def test_journal(self, folders, denis, sync):
        album = trashed(folders, denis, path=HELP, year=1965)

        trash.restore_album(album, denis)

        entry = entries(JournalAction.RESTORE).get()
        assert entry.user == denis
        assert entry.object_id == album.pk
        assert entry.message == "Альбом «The Beatles — Help! (1965)» восстановлен из корзины."
        assert entry.details == {"path": HELP, "trash_path": IN_TRASH}

    def test_files_are_synced_after_commit(
        self, folders, denis, sync, django_capture_on_commit_callbacks
    ):
        album = trashed(folders, denis, path=HELP)

        with django_capture_on_commit_callbacks(execute=True) as callbacks:
            trash.restore_album(album, denis)

        assert len(callbacks) == 1
        sync.assert_called_once_with(album.pk)

    def test_deleted_artist_comes_back_with_the_album(self, folders, denis, sync):
        artist = ArtistFactory.create(name="The Beatles", deleted_at=timezone.now())
        album = trashed(folders, denis, artist=artist, path=HELP)

        trash.restore_album(album, denis)

        artist.refresh_from_db()
        assert artist.deleted_at is None

    def test_active_artist_stays_as_it_was(self, folders, denis, sync):
        album = trashed(folders, denis, path=HELP)
        updated_at = album.artist.updated_at

        trash.restore_album(album, denis)

        album.artist.refresh_from_db()
        assert album.artist.deleted_at is None
        assert album.artist.updated_at == updated_at

    def test_other_edition_is_not_a_twin(self, folders, denis, sync):
        album = trashed(folders, denis, path=HELP, edition="Mono")
        make_album(folders, album.artist, path="The Beatles/Help! (Stereo)", edition="Stereo")

        trash.restore_album(album, denis)

        assert Album.objects.active().count() == 2

    def assert_refused(self, album, denis, message, sync):
        """Отказ с причиной, и ничего не тронуто: альбом и папка в корзине на месте."""
        before = (album.deleted_at, album.trash_path)

        with pytest.raises(trash.TrashError) as refusal:
            trash.restore_album(album, denis)

        assert str(refusal.value) == message
        album.refresh_from_db()
        assert (album.deleted_at, album.trash_path) == before
        assert album.deleted_at is not None
        assert not entries(JournalAction.RESTORE).exists()
        sync.assert_not_called()

    def test_folder_exists_on_disk(self, folders, denis, sync):
        album = trashed(folders, denis, path=HELP)
        touch(folders.collection, f"{HELP}/other.flac")

        self.assert_refused(album, denis, f"Папка «{HELP}» уже занята.", sync)

        assert (folders.trash / IN_TRASH / "01.flac").exists()
        assert not (folders.collection / HELP / "01.flac").exists()

    def test_path_belongs_to_an_active_album(self, folders, denis, sync):
        album = trashed(folders, denis, path=HELP)
        AlbumFactory.create(path=HELP, title="Other")

        self.assert_refused(album, denis, f"Папка «{HELP}» уже занята.", sync)

        assert (folders.trash / IN_TRASH / "01.flac").exists()

    def test_same_album_exists(self, folders, denis, sync):
        album = trashed(folders, denis, path=HELP, title="Help!", edition="Mono")
        AlbumFactory.create(
            artist=album.artist,
            title="HELP!",
            edition="Mono",
            quality="FLAC 16-44",
            path="The Beatles/Help! (new)",
        )

        self.assert_refused(
            album, denis, "В коллекции уже есть этот альбом с тем же изданием и качеством.", sync
        )

        assert (folders.trash / IN_TRASH / "01.flac").exists()

    def test_no_folder_in_the_trash(self, folders, denis, sync):
        album = trashed(folders, denis, path=HELP)
        (folders.trash / IN_TRASH / "01.flac").unlink()
        (folders.trash / IN_TRASH / "02.flac").unlink()
        (folders.trash / IN_TRASH).rmdir()

        self.assert_refused(
            album, denis, "Папки альбома нет в корзине — восстанавливать нечего.", sync
        )

    def test_album_without_folder_never_takes_the_whole_trash(self, folders, denis, sync):
        album = AlbumFactory.create(path=HELP)
        trash.trash_album(album, denis)
        touch(folders.trash, "collection/Someone/Else/01.flac")

        self.assert_refused(
            album, denis, "Папки альбома нет в корзине — восстанавливать нечего.", sync
        )

        assert (folders.trash / "collection/Someone/Else/01.flac").exists()
        assert not (folders.collection / HELP).exists()

    def test_move_failure_is_a_refusal(self, folders, denis, sync, mocker):
        album = trashed(folders, denis, path=HELP)
        mocker.patch.object(trash, "move", side_effect=OSError(errno.EACCES, NO_ACCESS))

        self.assert_refused(
            album, denis, f"Не удалось вернуть папку из корзины: {NO_ACCESS}.", sync
        )

        assert (folders.trash / IN_TRASH / "01.flac").exists()


class TestContents:
    def test_both_groups_with_sizes_and_order(self, folders, denis):
        old = trashed(folders, denis, path="A/Old", title="Old", year=1970, content=b"12345")
        new = trashed(folders, denis, path="B/New", title="New", content=b"1234567890")
        gone = AlbumFactory.create(path="C/Gone", title="Gone")
        trash.trash_album(gone, denis)
        Album.objects.filter(pk=gone.pk).update(deleted_by=None)
        Album.objects.filter(pk=old.pk).update(deleted_at=timezone.now() - timedelta(1))
        # Не в перечне: активный альбом.
        make_album(folders, path="D/Active", title="Active")

        touch(folders.trash, "rejected/Beatles/Help!/01.flac", content=b"123")
        first = CandidateFactory.create(
            path="Beatles/Help!",
            status=CandidateStatus.REJECTED,
            trash_path="rejected/Beatles/Help!",
            finished_at=timezone.now() - timedelta(1),
            finished_by=denis,
        )
        second = CandidateFactory.create(
            path="Beatles/Revolver",
            status=CandidateStatus.REJECTED,
            trash_path="rejected/Beatles/Revolver",
            finished_at=timezone.now(),
            finished_by=None,
        )
        # Не в перечне: отклонён, но папки в корзине нет, и открытый кандидат.
        CandidateFactory.create(path="Gone", status=CandidateStatus.REJECTED, finished_at=None)
        CandidateFactory.create(path="Open", trash_path="rejected/Open")

        contents = trash.trash_contents()

        assert [item["id"] for item in contents["albums"]] == [gone.pk, new.pk, old.pk]
        assert [item["size"] for item in contents["albums"]] == [0, 20, 10]
        assert contents["albums"][2] == {
            "id": old.pk,
            "artist": "The Beatles",
            "title": "Old",
            "year": 1970,
            "edition": "",
            "quality": "FLAC 16-44",
            "deleted_at": Album.objects.get(pk=old.pk).deleted_at,
            "deleted_by": {"id": denis.pk, "username": "denis"},
            "size": 10,
        }
        assert contents["albums"][0]["deleted_by"] is None
        assert [item["id"] for item in contents["rejected"]] == [second.pk, first.pk]
        assert contents["rejected"][1] == {
            "id": first.pk,
            "path": "Beatles/Help!",
            "finished_at": first.finished_at,
            "finished_by": {"id": denis.pk, "username": "denis"},
            "size": 3,
        }
        assert contents["rejected"][0]["finished_by"] is None
        assert contents["rejected"][0]["size"] == 0

    def test_empty(self, folders):
        assert trash.trash_contents() == {"albums": [], "rejected": []}


def rejected(folders, path="Beatles/Help!", content=b"audio"):
    """Отклонённый кандидат с папкой в корзине."""
    touch(folders.trash, f"rejected/{path}/01.flac", content=content)
    return CandidateFactory.create(
        path=path, status=CandidateStatus.REJECTED, trash_path=f"rejected/{path}"
    )


class TestPurge:
    def test_album_is_gone_with_folder_tracks_and_reports(self, folders, denis):
        album = trashed(folders, denis, path=HELP)
        ReportFactory.create(album=album)
        ReportFactory.create(album=None, track=album.tracks.first())

        assert trash.purge([album.pk], [], denis) == (1, 0)

        assert not Album.objects.filter(pk=album.pk).exists()
        assert not Track.objects.exists()
        assert not Report.objects.exists()
        # Папки нет, и опустевшие папки над ней тоже убраны; сама корзина на месте.
        assert not (folders.trash / "collection").exists()
        assert folders.trash.exists()

    def test_siblings_in_the_trash_are_not_touched(self, folders, denis):
        album = trashed(folders, denis, path=HELP)
        other = trashed(folders, denis, title="Revolver", path="The Beatles/1966 - Revolver")

        trash.purge([album.pk], [], denis)

        assert (folders.trash / "collection/The Beatles/1966 - Revolver/01.flac").exists()
        assert Album.objects.filter(pk=other.pk).exists()

    def test_rejected_candidate_stays_without_folder(self, folders, denis):
        candidate = rejected(folders)

        assert trash.purge([], [candidate.pk], denis) == (0, 1)

        assert not (folders.trash / "rejected").exists()
        candidate.refresh_from_db()
        assert candidate.trash_path == ""
        assert candidate.status == CandidateStatus.REJECTED

    def test_one_journal_entry_with_the_list(self, folders, denis):
        album = trashed(folders, denis, path=HELP, year=1965)
        candidate = rejected(folders)

        trash.purge([album.pk], [candidate.pk], denis)

        entry = entries(JournalAction.PURGE).get()
        assert entry.user == denis
        assert entry.message == "Корзина очищена: альбомов 1, папок кандидатов 1."
        assert entry.details == {
            "albums": ["The Beatles — Help! (1965)"],
            "rejected": ["Beatles/Help!"],
        }

    def test_deleted_artist_without_albums_is_removed_with_credits(self, folders, denis):
        artist = ArtistFactory.create(name="The Beatles", deleted_at=timezone.now())
        album = trashed(folders, denis, artist=artist, path=HELP)
        # «feat.» на чужом треке: связь защищает исполнителя от удаления.
        foreign = TrackFactory.create(album=AlbumFactory.create(path="Other/Album"))
        TrackArtistFactory.create(track=foreign, artist=artist)

        trash.purge([album.pk], [], denis)

        assert not Artist.objects.filter(pk=artist.pk).exists()
        assert not TrackArtist.objects.exists()
        assert Track.objects.filter(pk=foreign.pk).exists()

    def test_deleted_artist_with_other_albums_stays(self, folders, denis):
        artist = ArtistFactory.create(name="The Beatles", deleted_at=timezone.now())
        album = trashed(folders, denis, artist=artist, path=HELP)
        trashed(folders, denis, artist=artist, title="Revolver", path="The Beatles/Revolver")

        trash.purge([album.pk], [], denis)

        assert Artist.objects.filter(pk=artist.pk).exists()
        assert Album.objects.count() == 1

    def test_ordinary_artist_without_albums_stays(self, folders, denis):
        album = trashed(folders, denis, path=HELP)

        trash.purge([album.pk], [], denis)

        assert Artist.objects.filter(pk=album.artist_id).exists()

    def test_unknown_and_not_trashed_ids_are_skipped(self, folders, denis):
        active = make_album(folders, path="A/Active", title="Active")
        open_candidate = CandidateFactory.create(path="Open", trash_path="rejected/Open")
        no_folder = CandidateFactory.create(path="Gone", status=CandidateStatus.REJECTED)
        touch(folders.trash, "rejected/Open/01.flac")

        assert trash.purge([active.pk, 9999], [open_candidate.pk, no_folder.pk, 9999], denis) == (
            0,
            0,
        )

        assert Album.objects.filter(pk=active.pk).exists()
        assert (folders.collection / "A/Active/01.flac").exists()
        assert (folders.trash / "rejected/Open/01.flac").exists()
        assert Candidate.objects.get(pk=open_candidate.pk).trash_path == "rejected/Open"
        assert not entries(JournalAction.PURGE).exists()

    def test_empty_lists_do_nothing(self, folders, denis):
        trashed(folders, denis, path=HELP)

        assert trash.purge([], [], denis) == (0, 0)

        assert Album.objects.trashed().count() == 1
        assert not entries(JournalAction.PURGE).exists()

    def test_album_without_folder_never_takes_the_whole_trash(self, folders, denis):
        album = AlbumFactory.create(path=HELP)
        trash.trash_album(album, denis)
        touch(folders.trash, "collection/Someone/Else/01.flac")

        assert trash.purge([album.pk], [], denis) == (1, 0)

        assert not Album.objects.filter(pk=album.pk).exists()
        assert (folders.trash / "collection/Someone/Else/01.flac").exists()

    def test_failure_keeps_the_records(self, folders, denis, mocker):
        album = trashed(folders, denis, path=HELP)
        mocker.patch.object(trash.shutil, "rmtree", side_effect=OSError(errno.EACCES, NO_ACCESS))

        with pytest.raises(OSError, match=NO_ACCESS):
            trash.purge([album.pk], [], denis)

        assert Album.objects.trashed().filter(pk=album.pk).exists()
        assert not entries(JournalAction.PURGE).exists()
