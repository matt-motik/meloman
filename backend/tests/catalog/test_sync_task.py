import errno
from pathlib import Path

import pytest
from celery.exceptions import Retry
from django.core.cache import cache
from django.utils import timezone

from apps.audio.tags import read_audio, read_picture
from apps.audit.models import JournalAction, JournalEntry
from apps.catalog import tasks
from apps.catalog.models import Album
from apps.core import locks
from apps.core.models import ServiceSettings
from apps.intake.covers import COVER_FILE
from tests.audio_files import make_flac
from tests.factories import AlbumFactory, ArtistFactory, TrackFactory
from tests.images import image_bytes

pytestmark = pytest.mark.django_db

HELP = "The Beatles/1965 - Help!"
# Теги, какими файлы лежат в коллекции до правки: часть устарела, часть лишняя.
OLD_TAGS = {"TITLE": "Старое", "ARTIST": "Старый", "COMMENT": "ripped by someone"}


@pytest.fixture
def collection(tmp_path):
    service = ServiceSettings.load()
    service.collection_path = str(tmp_path)
    service.save()
    return tmp_path


@pytest.fixture
def lms(mocker):
    return mocker.patch.object(tasks, "request_lms_rescan")


@pytest.fixture
def album(collection):
    """Альбом из двух треков с настоящими FLAC на диске."""
    album = AlbumFactory.create(
        artist=ArtistFactory.create(name="The Beatles", sort_name="Beatles, The"),
        title="Help!",
        year=1965,
        genre="Rock",
    )
    for number, title in enumerate(("Help!", "Ticket to Ride"), start=1):
        track = TrackFactory.create(album=album, track_number=number, title=title)
        file = collection / track.path
        file.parent.mkdir(parents=True, exist_ok=True)
        make_flac(file, OLD_TAGS)
    return album


def tags_of(collection, path):
    return read_audio(collection / path).tags


def entries(action):
    return list(JournalEntry.objects.filter(action=action))


def put_cover(collection, album, content):
    file = collection / album.path / COVER_FILE
    file.write_bytes(content)


class TestSync:
    def test_folder_files_and_tags_follow_the_records(self, album, collection, lms):
        album.title = "Help"
        album.genre = "Beat"
        album.save()
        album.tracks.filter(track_number=2).update(title="Ticket", artist_display="Beatles & Co")

        tasks.sync_album_files(album.pk)

        folder = "The Beatles/1965 - Help"
        album.refresh_from_db()
        assert album.path == folder
        assert sorted(path.name for path in (collection / folder).iterdir()) == [
            "01 - Help!.flac",
            "02 - Ticket.flac",
        ]
        assert not (collection / HELP).exists()
        first = tags_of(collection, f"{folder}/01 - Help!.flac")
        second = tags_of(collection, f"{folder}/02 - Ticket.flac")
        assert first == {
            "title": ["Help!"],
            "artist": ["The Beatles"],
            "albumartist": ["The Beatles"],
            "albumartistsort": ["Beatles, The"],
            "album": ["Help"],
            "tracknumber": ["1"],
            "tracktotal": ["2"],
            "discnumber": ["1"],
            "disctotal": ["1"],
            "genre": ["Beat"],
            "date": ["1965"],
            "originaldate": ["1965"],
        }
        assert second["artist"] == ["Beatles & Co"]
        assert second["title"] == ["Ticket"]
        lms.assert_called_once_with()

    def test_journal(self, album, collection, lms):
        album.title = "Help"
        album.save()

        tasks.sync_album_files(album.pk)

        [moved] = entries(JournalAction.FILES_MOVE)
        assert moved.user is None
        assert moved.object_id == album.pk
        assert moved.message == (
            "Папка альбома переименована: «The Beatles/1965 - Help!» → «The Beatles/1965 - Help»."
        )
        assert moved.details == {"from": HELP, "to": "The Beatles/1965 - Help"}
        [written] = entries(JournalAction.TAGS_WRITE)
        assert written.user is None
        assert written.object_id == album.pk
        assert written.message == ("Теги записаны в треки альбома «The Beatles/1965 - Help»: 2.")
        assert not entries(JournalAction.ERROR)

    def test_tags_only_when_names_are_already_right(self, album, collection, lms):
        tasks.sync_album_files(album.pk)

        assert not entries(JournalAction.FILES_MOVE)
        assert len(entries(JournalAction.TAGS_WRITE)) == 1
        assert tags_of(collection, f"{HELP}/01 - Help!.flac")["title"] == ["Help!"]
        lms.assert_called_once_with()

    def test_right_disc_total_is_left_alone(self, album, collection, lms):
        album.disc_total = 1
        album.save()
        saved = Album.objects.get(pk=album.pk).updated_at

        tasks.sync_album_files(album.pk)

        assert Album.objects.get(pk=album.pk).updated_at == saved

    def test_files_renamed_in_the_same_folder(self, album, collection, lms):
        album.tracks.filter(track_number=2).update(title="Ticket")

        tasks.sync_album_files(album.pk)

        [moved] = entries(JournalAction.FILES_MOVE)
        assert moved.message == f"Файлы в папке «{HELP}» переименованы по шаблону."
        assert moved.details == {"from": HELP, "to": HELP}
        assert (collection / HELP / "02 - Ticket.flac").is_file()

    def test_disc_total_is_fixed(self, album, collection, lms):
        # Альбом «дополнили» вторым диском, а в записи и тегах остался один.
        album.tracks.filter(track_number=2).update(disc_number=2, track_number=1)
        album.disc_total = 1
        album.save()

        tasks.sync_album_files(album.pk)

        album.refresh_from_db()
        assert album.disc_total == 2
        for file in ("CD1/01 - Help!.flac", "CD2/01 - Ticket to Ride.flac"):
            tags = tags_of(collection, f"{HELP}/{file}")
            assert (tags["disctotal"], tags["tracktotal"]) == (["2"], ["1"])

    def test_embedded_cover_is_written_again(self, album, collection, lms):
        content = image_bytes(600, 400)
        put_cover(collection, album, content)
        album.cover_embedded = True
        album.title = "Help"
        album.save()

        tasks.sync_album_files(album.pk)

        new_file = collection / "The Beatles/1965 - Help/01 - Help!.flac"
        assert read_picture(new_file) == content

    def test_cover_is_not_embedded_without_the_flag(self, album, collection, lms):
        put_cover(collection, album, image_bytes(600, 400))
        first = collection / album.tracks.get(track_number=1).path
        make_flac(first, OLD_TAGS, picture=True)

        tasks.sync_album_files(album.pk)

        assert read_picture(first) is None

    def test_lock_is_released(self, album, collection, lms):
        tasks.sync_album_files(album.pk)

        assert cache.get(locks.COLLECTION_LOCK_KEY) is None


class TestErrors:
    def test_tags_cannot_be_written(self, album, collection, lms):
        (collection / album.tracks.get(track_number=2).path).unlink()

        tasks.sync_album_files(album.pk)

        [error] = entries(JournalAction.ERROR)
        assert error.user is None
        assert error.object_id == album.pk
        assert error.message.startswith(f"Не удалось обновить файлы альбома «{HELP}»: ")
        assert "02 - Ticket to Ride.flac" in error.message
        assert not entries(JournalAction.TAGS_WRITE)
        lms.assert_not_called()
        assert cache.get(locks.COLLECTION_LOCK_KEY) is None

    def test_moved_folder_stays_in_the_journal_when_tags_fail(self, album, collection, lms):
        (collection / album.tracks.get(track_number=2).path).unlink()
        album.title = "Help"
        album.save()

        tasks.sync_album_files(album.pk)

        assert len(entries(JournalAction.FILES_MOVE)) == 1
        [error] = entries(JournalAction.ERROR)
        assert "The Beatles/1965 - Help»" in error.message
        lms.assert_not_called()

    def test_files_cannot_be_renamed(self, album, collection, lms, mocker):
        before = sorted(path.name for path in (collection / HELP).iterdir())
        album.title = "Help"
        album.save()
        mocker.patch.object(Path, "rename", side_effect=OSError(errno.EACCES, "Permission denied"))

        tasks.sync_album_files(album.pk)

        [error] = entries(JournalAction.ERROR)
        assert error.message == (f"Не удалось обновить файлы альбома «{HELP}»: Permission denied.")
        assert "Permission denied" in error.details["error"]
        assert not entries(JournalAction.FILES_MOVE)
        assert sorted(path.name for path in (collection / HELP).iterdir()) == before
        assert Album.objects.get(pk=album.pk).path == HELP
        lms.assert_not_called()

    def test_template_does_not_fit(self, album, collection, lms):
        service = ServiceSettings.load()
        service.folder_template = "{genre}/{album}/{track:02} - {title}"
        service.save()
        album.genre = ""
        album.save()

        tasks.sync_album_files(album.pk)

        [error] = entries(JournalAction.ERROR)
        assert "жанр" in error.message
        assert (collection / HELP / "01 - Help!.flac").is_file()
        lms.assert_not_called()

    def test_cover_cannot_be_read(self, album, collection, lms):
        put_cover(collection, album, b"not an image")
        album.cover_embedded = True
        album.save()

        tasks.sync_album_files(album.pk)

        [error] = entries(JournalAction.ERROR)
        assert "обложк" in error.message
        assert tags_of(collection, f"{HELP}/01 - Help!.flac")["title"] == ["Старое"]
        lms.assert_not_called()


class TestQueue:
    def test_waits_while_the_collection_is_busy(self, album, collection, lms, mocker):
        album.title = "Help"
        album.save()
        retry = mocker.patch.object(tasks.sync_album_files, "retry", side_effect=Retry())

        with locks.collection_lock() as acquired:
            assert acquired

            with pytest.raises(Retry):
                tasks.sync_album_files(album.pk)

            # Чужая блокировка остаётся на месте.
            assert cache.get(locks.COLLECTION_LOCK_KEY) is not None
        retry.assert_called_once_with(countdown=30, max_retries=None)
        assert (collection / HELP).is_dir()
        assert not JournalEntry.objects.exists()
        lms.assert_not_called()

    def test_trashed_album_is_left_alone(self, album, collection, lms):
        album.deleted_at = timezone.now()
        album.title = "Help"
        album.save()

        tasks.sync_album_files(album.pk)

        assert tags_of(collection, f"{HELP}/01 - Help!.flac")["title"] == ["Старое"]
        assert (collection / HELP).is_dir()
        assert not JournalEntry.objects.exists()
        lms.assert_not_called()

    def test_missing_album(self, lms):
        tasks.sync_album_files(12345)

        assert not JournalEntry.objects.exists()
        lms.assert_not_called()
