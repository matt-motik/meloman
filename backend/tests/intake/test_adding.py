import errno
import hashlib
import io
import logging
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from django.core.cache import cache
from django.db import IntegrityError
from django.utils import timezone
from PIL import Image

from apps.audio.split import SplitError
from apps.audio.tags import read_audio, read_picture
from apps.audio.writer import TagWriteError
from apps.audit.models import JournalAction, JournalEntry
from apps.catalog import tasks as lms_tasks
from apps.catalog.models import Album, Artist, ArtistAlias, Track, TrackArtist
from apps.core import locks
from apps.core.files import NotEnoughSpaceError
from apps.core.models import ServiceSettings
from apps.intake import adding, tasks, workflow
from apps.intake.incoming import find_album
from apps.intake.issues import IssueCode
from apps.intake.models import (
    Candidate,
    CandidateCover,
    CandidateStatus,
    CandidateTrack,
    CoverSource,
    DuplicateDecision,
)
from apps.intake.selection import ArtistChoice, DuplicateChoice, Selection, save_selection
from apps.intake.workflow import accept, take
from apps.integrations.musicbrainz import MusicBrainzError, ReleaseDetails
from apps.users.roles import Role
from tests.factories import (
    AlbumFactory,
    ArtistAliasFactory,
    ArtistFactory,
    CandidateCoverFactory,
    TrackFactory,
)
from tests.images import image_bytes
from tests.intake.test_analysis import DEMO_CUE, cue, flac, run
from tests.retries import expect_retry

pytestmark = pytest.mark.django_db

FFMPEG = shutil.which("ffmpeg")
HELP = "The Beatles/1965 - Help! [FLAC 16-44]"
HELP_RU = "The Beatles/1965 - Помощь! [FLAC 16-44]"
# Образ в шесть секунд: второй трек начинается на третьей.
IMAGE_CUE = DEMO_CUE.replace("02:05:00", "00:03:00")
MBID = "b10bbbfc-cf9e-42e0-be17-e2c3e1d2600d"


@pytest.fixture
def folders(tmp_path):
    """Incoming, коллекция, корзина и бэкапы — во временных папках."""
    service = ServiceSettings.load()
    names = ("incoming", "collection", "trash", "backup")
    for name in names:
        (tmp_path / name).mkdir()
        setattr(service, f"{name}_path", str(tmp_path / name))
    service.settle_minutes = 0
    service.save()
    return SimpleNamespace(**{name: tmp_path / name for name in names})


@pytest.fixture(scope="session")
def image_flac(tmp_path_factory):
    """Образ из шести секунд настоящего звука: у каждой половины свой тон."""
    if FFMPEG is None:
        pytest.skip("нужен ffmpeg")
    path = tmp_path_factory.mktemp("image") / "CDImage.flac"
    sources = []
    for tone in (300, 600):
        sources += ["-f", "lavfi", "-i", f"sine=frequency={tone}:sample_rate=44100:duration=3"]
    graph = "[0][1]concat=n=2:v=0:a=1,aformat=sample_fmts=s16:channel_layouts=stereo"
    subprocess.run(
        [FFMPEG, "-nostdin", "-v", "error", *sources, "-filter_complex", graph, str(path)],
        check=True,
    )
    return path


@pytest.fixture
def anna(make_user):
    return make_user(Role.INTAKE, username="anna")


@pytest.fixture
def real_move():
    return adding.move


def put_image(folders, folder, image):
    """Образ и CUE в cp1251, как они лежат в раздачах."""
    (folders.incoming / folder).mkdir(parents=True)
    shutil.copy(image, folders.incoming / folder / "CDImage.flac")
    cue(folders.incoming, f"{folder}/CDImage.cue", IMAGE_CUE, "cp1251")


def put_tracks(folders, folder, titles=("Help!", "The Night Before"), picture=False, **tags):
    """Альбом «файл на трек»: теги есть, звука нет; `picture` — байты обложки в тегах."""
    for number, title in enumerate(titles, 1):
        tags_of_track = {
            "ARTIST": "The Beatles",
            "ALBUM": "Help!",
            "DATE": "1965",
            "TITLE": title,
            "TRACKNUMBER": str(number),
            **tags,
        }
        file = str(Path(folder, f"{number:02} - {title}.flac"))
        flac(folders.incoming, file, picture=picture, **tags_of_track)


def put_picture(folders, path, width, height, kind="JPEG"):
    """Картинка в Incoming; возвращает её байты."""
    file = folders.incoming / path
    file.parent.mkdir(parents=True, exist_ok=True)
    data = image_bytes(width, height, kind)
    file.write_bytes(data)
    return data


def touch(root, *paths, text="x"):
    for path in paths:
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)


def adding_candidate(anna, path, artist=None, name="", duplicate=None):
    """Кандидат «добавляется», как у человека: разбор, выбор исполнителя, подтверждение."""
    candidate = run(path)
    take(candidate, anna)
    selection = Selection(artist=ArtistChoice(artist=artist, name=name), duplicate=duplicate)
    save_selection(candidate, anna, selection)
    return accept(candidate, anna)


def snapshot(root: Path) -> dict[str, str]:
    """Папки и файлы с контрольными суммами: так видно, что ничего не потеряно и не изменено."""
    return {
        str(path.relative_to(root)): ""
        if path.is_dir()
        else hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
    }


def fingerprint_of(root: Path, path: str) -> str:
    album = find_album(root, path)
    assert album is not None
    return album.fingerprint


def tree(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


def entries(action, **filters):
    return list(JournalEntry.objects.filter(action=action, **filters))


def failure(candidate):
    """Предупреждение «не удалось добавить» из карточки кандидата."""
    candidate.refresh_from_db()
    found = [i for i in candidate.parse_errors if i["code"] == IssueCode.ADDING_FAILED]
    assert len(found) == 1
    assert found[0]["level"] == "warning"
    return found[0]["message"]


def assert_added(candidate):
    candidate.refresh_from_db()
    assert candidate.status == CandidateStatus.ACCEPTED


def assert_rolled_back(folders, candidate, before, fragment):
    """Всё как до добавления, а кандидат вернулся к тому, кто его подтвердил."""
    message = failure(candidate)
    assert fragment in message
    assert candidate.status == CandidateStatus.IN_PROGRESS
    assert candidate.taken_by.username == "anna"
    assert candidate.finished_by is None
    assert candidate.finished_at is None
    assert candidate.backup_path == ""
    assert snapshot(folders.incoming) == before
    assert list(folders.backup.iterdir()) == []
    assert not (folders.collection / adding.STAGING_FOLDER).exists()
    assert candidate.album is None
    assert not Track.objects.exists()
    (entry,) = entries(JournalAction.ERROR, object_id=candidate.pk)
    assert entry.message == message


class TestDemoAlbum:
    def test_image_with_cue_lands_in_collection(self, folders, anna, image_flac):
        beatles = ArtistFactory.create(name="The Beatles")
        put_image(folders, "Rock/BEATLES - Помощь!", image_flac)
        candidate = adding_candidate(anna, "Rock/BEATLES - Помощь!", beatles)

        adding.add_candidate(candidate.pk)

        assert tree(folders.collection) == [
            f"{HELP_RU}/01 - Вчера.flac",
            f"{HELP_RU}/02 - Помогите!.flac",
        ]
        first = read_audio(folders.collection / HELP_RU / "01 - Вчера.flac")
        second = read_audio(folders.collection / HELP_RU / "02 - Помогите!.flac")
        assert (first.duration_ms, second.duration_ms) == (3000, 3000)
        assert first.tags == {
            "albumartist": ["The Beatles"],
            "artist": ["BEATLES"],
            "album": ["Помощь!"],
            "title": ["Вчера"],
            "tracknumber": ["1"],
            "tracktotal": ["2"],
            "discnumber": ["1"],
            "disctotal": ["1"],
            "genre": ["Британский рок"],
            "date": ["1965"],
            "originaldate": ["1965"],
        }
        assert second.first("title") == "Помогите!"

        album = Album.objects.get()
        assert (album.artist, album.title, album.year) == (beatles, "Помощь!", 1965)
        assert (album.genre, album.quality, album.disc_total) == ("Британский рок", "FLAC 16-44", 1)
        assert (album.path, album.has_cover, album.cover_embedded) == (HELP_RU, False, False)
        assert album.added_by == anna
        first_row, second_row = Track.objects.order_by("track_number")
        assert (first_row.title, first_row.disc_number, first_row.track_number) == ("Вчера", 1, 1)
        assert first_row.path == f"{HELP_RU}/01 - Вчера.flac"
        assert (first_row.format, first_row.sample_rate, first_row.bit_depth) == (
            "flac",
            44_100,
            16,
        )
        assert (first_row.duration_ms, first_row.file_size) == (3000, first.file_size)
        assert (first_row.cue_start_ms, first_row.cue_end_ms) == (None, None)
        assert (first_row.artist_display, first_row.genre) == ("BEATLES", "Британский рок")
        assert second_row.path == f"{HELP_RU}/02 - Помогите!.flac"
        assert list(TrackArtist.objects.values_list("track", "artist", "position")) == [
            (first_row.pk, beatles.pk, 0),
            (second_row.pk, beatles.pk, 0),
        ]

        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.ACCEPTED
        assert candidate.album == album
        assert candidate.finished_at is not None
        assert candidate.finished_by == anna
        assert candidate.backup_path == ""

    def test_nothing_left_behind(self, folders, anna, image_flac):
        beatles = ArtistFactory.create(name="The Beatles")
        put_image(folders, "Rock/BEATLES - Помощь!", image_flac)
        candidate = adding_candidate(anna, "Rock/BEATLES - Помощь!", beatles)

        adding.add_candidate(candidate.pk)

        # Папка альбома уехала, а опустевшая «Rock» убрана вместе с ней.
        assert list(folders.incoming.iterdir()) == []
        assert list(folders.backup.iterdir()) == []
        assert [p.name for p in folders.collection.iterdir()] == ["The Beatles"]

    def test_journal(self, folders, anna, image_flac):
        put_image(folders, "BEATLES - Помощь!", image_flac)
        candidate = adding_candidate(
            anna, "BEATLES - Помощь!", ArtistFactory.create(name="The Beatles")
        )

        adding.add_candidate(candidate.pk)

        album = Album.objects.get()
        (entry,) = entries(JournalAction.CREATE)
        assert (entry.object_id, entry.object_repr) == (album.pk, str(album))
        assert entry.user is None
        assert entry.message == f"Альбом добавлен в коллекцию: «{HELP_RU}»."
        assert entry.details == {
            "path": HELP_RU,
            "backup": f"{timezone.localdate():%Y-%m-%d}/{candidate.pk}",
            "image_cut": True,
            "cover": "",
            "cover_embedded": False,
            "duplicate_decision": "",
            "candidate": candidate.pk,
        }


class TestFilesAsTracks:
    def test_files_are_copied_and_retagged(self, folders, anna):
        beatles = ArtistFactory.create(name="The Beatles")
        put_tracks(folders, "Help!", COMMENT="Ripped by someone", REPLAYGAIN_TRACK_GAIN="-6.5 dB")
        candidate = adding_candidate(anna, "Help!", beatles)

        adding.add_candidate(candidate.pk)

        assert tree(folders.collection) == [
            f"{HELP}/01 - Help!.flac",
            f"{HELP}/02 - The Night Before.flac",
        ]
        tags = read_audio(folders.collection / HELP / "02 - The Night Before.flac").tags
        # Чужой комментарий ушёл, громкость осталась, свои теги записаны.
        assert "comment" not in tags
        assert tags["replaygain_track_gain"] == ["-6.5 dB"]
        assert (tags["title"], tags["tracknumber"], tags["albumartist"]) == (
            ["The Night Before"],
            ["2"],
            ["The Beatles"],
        )
        assert not (folders.incoming / "Help!").exists()
        row = Track.objects.get(track_number=2)
        assert (row.duration_ms, row.channels) == (10_000, 2)

    def test_track_artist_from_dictionary_is_credited_second(self, folders, anna):
        beatles = ArtistFactory.create(name="The Beatles")
        lennon = ArtistFactory.create(name="John Lennon")
        put_tracks(folders, "Help!", titles=("Help!", "Imagine", "Mystery"))
        flac(
            folders.incoming,
            "Help!/02 - Imagine.flac",
            ARTIST="John Lennon",
            TITLE="Imagine",
            TRACKNUMBER="2",
        )
        flac(
            folders.incoming,
            "Help!/03 - Mystery.flac",
            ARTIST="Someone Else",
            TITLE="Mystery",
            TRACKNUMBER="3",
        )
        candidate = adding_candidate(anna, "Help!", beatles)

        adding.add_candidate(candidate.pk)

        credits = {
            row.track.title: [(link.artist, link.position) for link in row.track.artist_links.all()]
            for row in TrackArtist.objects.filter(position=0).select_related("track")
        }
        assert credits == {
            "Help!": [(beatles, 0)],
            "Imagine": [(beatles, 0), (lennon, 1)],
            "Mystery": [(beatles, 0)],
        }
        assert Track.objects.get(title="Imagine").artist_display == "John Lennon"
        assert Track.objects.get(title="Mystery").artist_display == "Someone Else"


class TestOtherFiles:
    def test_carried_and_dropped(self, folders, anna):
        put_tracks(folders, "Help!")
        touch(
            folders.incoming,
            "Help!/Scans/front.jpg",
            "Help!/Scans/@eaDir/front.jpg/SYNOPHOTO_THUMB.jpg",
            "Help!/rip.log",
            "Help!/notes.txt",
            # Имя cover.jpg в корне занимает обложка, а без неё такого файла нет.
            "Help!/cover.JPG",
            # Эти файлы после нарезки и записи новых тегов неверны или не нужны.
            "Help!/Help!.cue",
            "Help!/old.cue~",
            "Help!/list.m3u",
            "Help!/list.m3u8",
            "Help!/Help!.sfv",
            "Help!/Help!.md5",
            "Help!/Help!.ffp",
            "Help!/Help!.accurip",
            "Help!/03 - Lost.wma",
            "Help!/Thumbs.db",
            "Help!/.hidden",
        )
        candidate = adding_candidate(anna, "Help!", ArtistFactory.create(name="The Beatles"))

        adding.add_candidate(candidate.pk)

        assert tree(folders.collection) == [
            f"{HELP}/01 - Help!.flac",
            f"{HELP}/02 - The Night Before.flac",
            f"{HELP}/Scans/front.jpg",
            f"{HELP}/notes.txt",
            f"{HELP}/rip.log",
        ]
        assert (folders.collection / HELP / "rip.log").read_text() == "x"

    def test_single_disc_folder_is_folded_into_album(self, folders, anna):
        put_tracks(folders, "Help!/CD1")
        touch(folders.incoming, "Help!/CD1/cd.log", "Help!/front.jpg")
        candidate = adding_candidate(anna, "Help!", ArtistFactory.create(name="The Beatles"))

        adding.add_candidate(candidate.pk)

        assert tree(folders.collection) == [
            f"{HELP}/01 - Help!.flac",
            f"{HELP}/02 - The Night Before.flac",
            f"{HELP}/cd.log",
            f"{HELP}/front.jpg",
        ]

    def test_name_clash_fails_and_rolls_back(self, folders, anna):
        put_tracks(folders, "Help!/CD1")
        # Папка единственного диска сливается с папкой альбома, и два лога ложатся в один файл.
        touch(folders.incoming, "Help!/CD1/rip.log", "Help!/rip.log")
        candidate = adding_candidate(anna, "Help!", ArtistFactory.create(name="The Beatles"))
        before = snapshot(folders.incoming)

        adding.add_candidate(candidate.pk)

        assert_rolled_back(folders, candidate, before, "«Help!/CD1/rip.log» совпал по имени")
        assert tree(folders.collection) == []


def choose_cover(candidate, key):
    """Отмечает вариант обложки так, как это сделал бы человек."""
    chosen = next(cover for cover in candidate.covers.all() if cover.key == key)
    candidate.covers.update(is_selected=False)
    CandidateCover.objects.filter(pk=chosen.pk).update(is_selected=True)


def picture_of(data):
    """Формат и размер картинки по её байтам."""
    with Image.open(io.BytesIO(data)) as image:
        return image.format, image.size


class TestCover:
    ARCHIVE_IMAGE = "https://coverartarchive.org/release/x/1-1200.jpg"
    TRACKS = [f"{HELP}/01 - Help!.flac", f"{HELP}/02 - The Night Before.flac"]

    def add(self, anna, choice=None):
        candidate = adding_candidate(anna, "Help!", ArtistFactory.create(name="The Beatles"))
        if choice:
            choose_cover(candidate, choice)
        adding.add_candidate(candidate.pk)
        return candidate

    def archive_cover(self, candidate):
        CandidateCoverFactory.create(
            candidate=candidate,
            source=CoverSource.COVERARTARCHIVE,
            path="",
            url=self.ARCHIVE_IMAGE,
        )
        choose_cover(candidate, "coverartarchive")

    def test_root_jpeg_becomes_the_cover(self, folders, anna):
        put_tracks(folders, "Help!")
        front = put_picture(folders, "Help!/folder.jpg", 600, 600)

        self.add(anna)

        # Картинка не лежит дважды: она сама стала обложкой.
        assert tree(folders.collection) == [*self.TRACKS, f"{HELP}/cover.jpg"]
        assert (folders.collection / HELP / "cover.jpg").read_bytes() == front
        album = Album.objects.get()
        assert (album.has_cover, album.cover_embedded) == (True, False)
        (entry,) = entries(JournalAction.CREATE, object_id=album.pk)
        assert (entry.details["cover"], entry.details["cover_embedded"]) == ("folder", False)

    def test_root_png_is_converted_and_not_copied(self, folders, anna):
        put_tracks(folders, "Help!")
        put_picture(folders, "Help!/front.png", 600, 500, kind="PNG")

        self.add(anna)

        assert tree(folders.collection) == [*self.TRACKS, f"{HELP}/cover.jpg"]
        cover = (folders.collection / HELP / "cover.jpg").read_bytes()
        assert picture_of(cover) == ("JPEG", (600, 500))

    def test_scans_image_stays_and_cover_is_its_copy(self, folders, anna):
        put_tracks(folders, "Help!")
        back = put_picture(folders, "Help!/Scans/back.jpg", 600, 600)

        self.add(anna, "folder:Help!/Scans/back.jpg")

        assert tree(folders.collection) == [
            *self.TRACKS,
            f"{HELP}/Scans/back.jpg",
            f"{HELP}/cover.jpg",
        ]
        assert (folders.collection / HELP / "cover.jpg").read_bytes() == back
        assert (folders.collection / HELP / "Scans/back.jpg").read_bytes() == back

    def test_other_image_with_the_cover_name_is_not_copied(self, folders, anna):
        put_tracks(folders, "Help!")
        put_picture(folders, "Help!/Cover.JPG", 700, 700)
        back = put_picture(folders, "Help!/Scans/back.jpg", 600, 600)

        self.add(anna, "folder:Help!/Scans/back.jpg")

        assert tree(folders.collection) == [
            *self.TRACKS,
            f"{HELP}/Scans/back.jpg",
            f"{HELP}/cover.jpg",
        ]
        assert (folders.collection / HELP / "cover.jpg").read_bytes() == back

    def test_picture_from_tags(self, folders, anna):
        original = image_bytes(600, 600)
        put_tracks(folders, "Help!", picture=original)

        self.add(anna)

        assert tree(folders.collection) == [*self.TRACKS, f"{HELP}/cover.jpg"]
        assert (folders.collection / HELP / "cover.jpg").read_bytes() == original
        (entry,) = entries(JournalAction.CREATE)
        assert entry.details["cover"] == "embedded"

    def test_archive_image_is_downloaded(self, folders, anna, coverart):
        put_tracks(folders, "Help!")
        original = image_bytes(1200, 1200)
        route = coverart.get(url=self.ARCHIVE_IMAGE).respond(content=original)
        candidate = adding_candidate(anna, "Help!", ArtistFactory.create(name="The Beatles"))
        self.archive_cover(candidate)

        adding.add_candidate(candidate.pk)

        assert route.called
        assert tree(folders.collection) == [*self.TRACKS, f"{HELP}/cover.jpg"]
        assert (folders.collection / HELP / "cover.jpg").read_bytes() == original
        (entry,) = entries(JournalAction.CREATE)
        assert entry.details["cover"] == "coverartarchive"

    def test_unavailable_archive_rolls_back(self, folders, anna, coverart):
        put_tracks(folders, "Help!")
        touch(folders.incoming, "Help!/rip.log")
        coverart.get(url=self.ARCHIVE_IMAGE).respond(503)
        candidate = adding_candidate(anna, "Help!", ArtistFactory.create(name="The Beatles"))
        self.archive_cover(candidate)
        before = snapshot(folders.incoming)

        adding.add_candidate(candidate.pk)

        assert_rolled_back(
            folders,
            candidate,
            before,
            "Cover Art Archive ответил ошибкой 503. Выберите другую обложку или подтвердите позже.",
        )
        assert tree(folders.collection) == []
        assert not Album.objects.exists()

    def test_no_cover_chosen_leaves_images_as_they_are(self, folders, anna):
        put_tracks(folders, "Help!")
        put_picture(folders, "Help!/front.jpg", 600, 600)
        candidate = adding_candidate(anna, "Help!", ArtistFactory.create(name="The Beatles"))
        candidate.covers.update(is_selected=False)

        adding.add_candidate(candidate.pk)

        assert tree(folders.collection) == [*self.TRACKS, f"{HELP}/front.jpg"]
        album = Album.objects.get()
        assert (album.has_cover, album.cover_embedded) == (False, False)
        (entry,) = entries(JournalAction.CREATE)
        assert (entry.details["cover"], entry.details["cover_embedded"]) == ("", False)

    def test_no_cover_chosen_leaves_no_cover_file(self, folders, anna):
        put_tracks(folders, "Help!")
        put_picture(folders, "Help!/Cover.jpg", 600, 600)
        candidate = adding_candidate(anna, "Help!", ArtistFactory.create(name="The Beatles"))
        candidate.covers.update(is_selected=False)

        adding.add_candidate(candidate.pk)

        assert tree(folders.collection) == self.TRACKS
        assert Album.objects.get().has_cover is False

    def test_pictures_are_removed_from_tracks_by_default(self, folders, anna):
        put_tracks(folders, "Help!", picture=image_bytes(300, 300, color=(1, 2, 3)))
        put_picture(folders, "Help!/cover.jpg", 600, 600)

        self.add(anna)

        for track in self.TRACKS:
            assert not read_audio(folders.collection / track).has_picture
        assert Album.objects.get().cover_embedded is False

    def test_cover_is_written_into_every_track(self, folders, anna):
        service = ServiceSettings.load()
        service.embed_cover = True
        service.save()
        put_tracks(folders, "Help!", picture=image_bytes(300, 300, color=(1, 2, 3)))
        big = put_picture(folders, "Help!/cover.jpg", 1500, 1200)

        self.add(anna)

        # Файл обложки остаётся в полном размере, а в треки идёт копия поменьше.
        assert (folders.collection / HELP / "cover.jpg").read_bytes() == big
        for track in self.TRACKS:
            data = read_picture(folders.collection / track)
            assert picture_of(data) == ("JPEG", (1000, 800))
        album = Album.objects.get()
        assert (album.has_cover, album.cover_embedded) == (True, True)
        (entry,) = entries(JournalAction.CREATE)
        assert (entry.details["cover"], entry.details["cover_embedded"]) == ("folder", True)

    def test_nothing_to_write_without_a_cover(self, folders, anna):
        service = ServiceSettings.load()
        service.embed_cover = True
        service.save()
        put_tracks(folders, "Help!", picture=image_bytes(300, 300))
        candidate = adding_candidate(anna, "Help!", ArtistFactory.create(name="The Beatles"))
        candidate.covers.update(is_selected=False)

        adding.add_candidate(candidate.pk)

        for track in self.TRACKS:
            assert not read_audio(folders.collection / track).has_picture
        assert Album.objects.get().cover_embedded is False


class TestDiscs:
    def test_glued_sibling_folders(self, folders, anna):
        put_tracks(folders, "Rock/Past Times CD1", titles=("One", "Two"))
        put_tracks(folders, "Rock/Past Times CD2", titles=("Three",))
        touch(
            folders.incoming,
            "Rock/Past Times CD1/scan.jpg",
            "Rock/Past Times CD2/back.jpg",
            "Rock/Past Times CD2/rip.log",
        )
        candidate = adding_candidate(
            anna, "Rock/Past Times CD1", ArtistFactory.create(name="The Beatles")
        )
        assert candidate.path == "Rock/Past Times CD1"

        adding.add_candidate(candidate.pk)

        folder = "The Beatles/1965 - Help! [FLAC 16-44]"
        assert tree(folders.collection) == [
            f"{folder}/CD1/01 - One.flac",
            f"{folder}/CD1/02 - Two.flac",
            f"{folder}/CD1/scan.jpg",
            f"{folder}/CD2/01 - Three.flac",
            f"{folder}/CD2/back.jpg",
            f"{folder}/CD2/rip.log",
        ]
        tags = read_audio(folders.collection / folder / "CD2/01 - Three.flac").tags
        assert (tags["discnumber"], tags["disctotal"], tags["tracktotal"]) == (["2"], ["2"], ["1"])
        assert Album.objects.get().disc_total == 2
        assert sorted(Track.objects.values_list("disc_number", flat=True)) == [1, 1, 2]
        # Обе папки уехали, пустой «Rock» убран.
        assert list(folders.incoming.iterdir()) == []

    def test_disc_subfolders(self, folders, anna):
        put_tracks(folders, "White/CD1", titles=("One",))
        put_tracks(folders, "White/CD2", titles=("Two",))
        touch(
            folders.incoming,
            "White/CD1/cd1.log",
            "White/CD2/Artwork/back.jpg",
            "White/Scans/front.jpg",
            "White/notes.txt",
        )
        candidate = adding_candidate(anna, "White", ArtistFactory.create(name="The Beatles"))

        adding.add_candidate(candidate.pk)

        folder = "The Beatles/1965 - Help! [FLAC 16-44]"
        assert tree(folders.collection) == [
            f"{folder}/CD1/01 - One.flac",
            f"{folder}/CD1/cd1.log",
            f"{folder}/CD2/01 - Two.flac",
            f"{folder}/CD2/Artwork/back.jpg",
            f"{folder}/Scans/front.jpg",
            f"{folder}/notes.txt",
        ]


def old_album(folders, path=HELP, quality="FLAC 16-44"):
    """Альбом, который уже лежит в коллекции: папка с треком и обложкой и записи в базе."""
    album = AlbumFactory.create(
        artist=ArtistFactory.create(name="The Beatles"), title="Help!", path=path, quality=quality
    )
    touch(folders.collection, f"{path}/01 - Old.flac", f"{path}/cover.jpg")
    TrackFactory.create(album=album, track_number=1, title="Old", path=f"{path}/01 - Old.flac")
    return album


def replacing(folders, anna, old):
    """Кандидат «Help!» с решением «заменить» старый альбом."""
    put_tracks(folders, "Help!")
    duplicate = DuplicateChoice(DuplicateDecision.REPLACE, old)
    return adding_candidate(anna, "Help!", old.artist, duplicate=duplicate)


class TestReplace:
    @pytest.fixture
    def anna(self, make_user):
        """Заменять альбомы может только тот, у кого есть право «Удаление»."""
        return make_user(Role.INTAKE, Role.DELETION, username="anna")

    def test_old_album_goes_to_trash_and_new_takes_its_place(self, folders, anna, mocker):
        old = old_album(folders)
        candidate = replacing(folders, anna, old)
        rescan = mocker.patch.object(adding, "request_lms_rescan")

        adding.add_candidate(candidate.pk)

        assert_added(candidate)
        assert tree(folders.collection) == [
            f"{HELP}/01 - Help!.flac",
            f"{HELP}/02 - The Night Before.flac",
        ]
        assert tree(folders.trash) == [
            f"collection/{HELP}/01 - Old.flac",
            f"collection/{HELP}/cover.jpg",
        ]
        old.refresh_from_db()
        assert old.deleted_at is not None
        assert (old.deleted_by, old.trash_path) == (anna, f"collection/{HELP}")
        # Треки остаются при старом альбоме: его можно будет вернуть из корзины.
        assert list(old.tracks.values_list("path", flat=True)) == [f"{HELP}/01 - Old.flac"]
        new = Album.objects.active().get()
        assert new.pk != old.pk
        assert (new.path, new.disc_total, new.tracks.count()) == (HELP, 1, 2)
        assert candidate.album == new
        (trashed,) = entries(JournalAction.TRASH)
        assert trashed.object_id == old.pk
        assert trashed.message == f"Альбом заменён и перенесён в корзину: «collection/{HELP}»."
        assert trashed.details == {
            "path": HELP,
            "trash_path": f"collection/{HELP}",
            "candidate": candidate.pk,
        }
        (created,) = entries(JournalAction.CREATE)
        assert (created.object_id, created.details["duplicate_decision"]) == (new.pk, "replace")
        rescan.assert_called_once_with()
        assert list(folders.backup.iterdir()) == []
        assert list(folders.incoming.iterdir()) == []

    def test_new_album_may_lie_elsewhere(self, folders, anna):
        other = "The Beatles/1965 - Help! [FLAC 24-96]"
        old = old_album(folders, other, quality="FLAC 24-96")
        candidate = replacing(folders, anna, old)

        adding.add_candidate(candidate.pk)

        assert_added(candidate)
        # От старого издания не осталось даже пустой папки.
        assert tree(folders.collection) == [
            f"{HELP}/01 - Help!.flac",
            f"{HELP}/02 - The Night Before.flac",
        ]
        assert [p.name for p in (folders.collection / "The Beatles").iterdir()] == [
            "1965 - Help! [FLAC 16-44]"
        ]
        assert tree(folders.trash) == [
            f"collection/{other}/01 - Old.flac",
            f"collection/{other}/cover.jpg",
        ]
        old.refresh_from_db()
        assert old.trash_path == f"collection/{other}"
        assert Album.objects.active().get().path == HELP

    def test_taken_name_in_trash_gets_a_timestamp(self, folders, anna):
        old = old_album(folders)
        touch(folders.trash, f"collection/{HELP}/earlier.flac")
        candidate = replacing(folders, anna, old)

        adding.add_candidate(candidate.pk)

        assert_added(candidate)
        old.refresh_from_db()
        assert re.fullmatch(
            rf"collection/{re.escape(HELP)} \(\d{{4}}-\d\d-\d\d \d\d-\d\d-\d\d\)",
            old.trash_path,
        )
        assert tree(folders.trash) == sorted(
            [
                f"collection/{HELP}/earlier.flac",
                f"{old.trash_path}/01 - Old.flac",
                f"{old.trash_path}/cover.jpg",
            ]
        )

    def test_old_folder_already_missing(self, folders, anna):
        old = old_album(folders)
        shutil.rmtree(folders.collection / "The Beatles")
        candidate = replacing(folders, anna, old)

        adding.add_candidate(candidate.pk)

        assert_added(candidate)
        old.refresh_from_db()
        assert old.deleted_at is not None
        assert old.trash_path == ""
        assert tree(folders.trash) == []
        (trashed,) = entries(JournalAction.TRASH)
        assert trashed.message == (
            "Альбом заменён. Его папки в коллекции уже не было, в корзину ничего не попало."
        )
        assert Album.objects.active().get().path == HELP

    def test_failure_brings_the_old_album_back(self, folders, anna, mocker):
        old = old_album(folders)
        candidate = replacing(folders, anna, old)
        incoming_before = snapshot(folders.incoming)
        collection_before = snapshot(folders.collection)
        mocker.patch.object(adding, "finish_adding", side_effect=IntegrityError("duplicate key"))
        rescan = mocker.patch.object(adding, "request_lms_rescan")

        adding.add_candidate(candidate.pk)

        assert "Альбом не записался в базу" in failure(candidate)
        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.IN_PROGRESS
        assert (candidate.finished_by, candidate.album, candidate.backup_path) == (None, None, "")
        # Старая папка снова на месте, новой в коллекции нет, а корзина пуста.
        assert snapshot(folders.collection) == collection_before
        assert list(folders.trash.iterdir()) == []
        assert snapshot(folders.incoming) == incoming_before
        assert list(folders.backup.iterdir()) == []
        old.refresh_from_db()
        assert (old.deleted_at, old.deleted_by, old.trash_path) == (None, None, "")
        assert list(Album.objects.all()) == [old]
        assert not entries(JournalAction.TRASH)
        rescan.assert_not_called()

    def test_old_folder_that_cannot_come_back_is_reported(self, folders, anna, mocker, real_move):
        old = old_album(folders)
        candidate = replacing(folders, anna, old)
        mocker.patch.object(adding, "finish_adding", side_effect=IntegrityError("duplicate key"))

        def stuck(source, destination):
            if source.is_relative_to(folders.trash):
                raise OSError(errno.EBUSY, "Device or resource busy")
            real_move(source, destination)

        mocker.patch.object(adding, "move", side_effect=stuck)

        adding.add_candidate(candidate.pk)

        in_trash = folders.trash / "collection" / HELP
        assert failure(candidate).endswith(
            f"Старые файлы альбома не вернулись на место — проверьте «{in_trash}» "
            "и верните их вручную."
        )
        assert (in_trash / "01 - Old.flac").exists()
        assert tree(folders.collection) == []


class TestExtend:
    @pytest.fixture
    def old(self, folders):
        """Альбом из одного диска: треки лежат прямо в папке альбома, рядом — обложка и лог."""
        album = AlbumFactory.create(
            artist=ArtistFactory.create(name="The Beatles"),
            title="Help!",
            path=HELP,
            quality="FLAC 16-44",
            disc_total=1,
            has_cover=True,
        )
        for number, title in enumerate(("One", "Two"), 1):
            path = f"{HELP}/{number:02} - {title}.flac"
            flac(
                folders.collection,
                path,
                TITLE=title,
                TRACKNUMBER=str(number),
                DISCNUMBER="1",
                DISCTOTAL="1",
            )
            TrackFactory.create(album=album, track_number=number, title=title, path=path)
        touch(folders.collection, f"{HELP}/cover.jpg", f"{HELP}/rip.log")
        return album

    def extending(self, anna, album, path):
        duplicate = DuplicateChoice(DuplicateDecision.EXTEND, album)
        return adding_candidate(anna, path, album.artist, duplicate=duplicate)

    def test_new_disc_comes_and_old_tracks_move_into_cd1(self, folders, anna, old, mocker):
        service = ServiceSettings.load()
        service.embed_cover = True
        service.save()
        put_tracks(
            folders, "Help! CD2", titles=("Three",), picture=image_bytes(300, 300), DISCNUMBER="2"
        )
        touch(folders.incoming, "Help! CD2/rip.log", "Help! CD2/Scans/back.jpg")
        old_files = {
            name: (folders.collection / HELP / name).read_bytes()
            for name in ("01 - One.flac", "02 - Two.flac")
        }
        candidate = self.extending(anna, old, "Help! CD2")
        rescan = mocker.patch.object(adding, "request_lms_rescan")

        adding.add_candidate(candidate.pk)

        assert_added(candidate)
        assert tree(folders.collection) == [
            f"{HELP}/CD1/01 - One.flac",
            f"{HELP}/CD1/02 - Two.flac",
            f"{HELP}/CD2/01 - Three.flac",
            f"{HELP}/CD2/Scans/back.jpg",
            f"{HELP}/CD2/rip.log",
            f"{HELP}/cover.jpg",
            f"{HELP}/rip.log",
        ]
        # Старые треки переехали как есть: их теги не переписывались.
        for name, data in old_files.items():
            assert (folders.collection / HELP / "CD1" / name).read_bytes() == data
        first = read_audio(folders.collection / HELP / "CD1/01 - One.flac")
        assert (first.tags["discnumber"], first.tags["disctotal"]) == (["1"], ["1"])
        new = read_audio(folders.collection / HELP / "CD2/01 - Three.flac")
        assert (new.tags["discnumber"], new.tags["disctotal"], new.tags["tracktotal"]) == (
            ["2"],
            ["2"],
            ["1"],
        )
        # Обложка альбома не тронута, а в новом треке её нет, хоть у кандидата она была.
        assert (folders.collection / HELP / "cover.jpg").read_text() == "x"
        assert not new.has_picture

        old.refresh_from_db()
        assert (old.disc_total, old.path, old.has_cover, old.cover_embedded) == (
            2,
            HELP,
            True,
            False,
        )
        assert list(
            old.tracks.order_by("disc_number", "track_number").values_list("disc_number", "path")
        ) == [
            (1, f"{HELP}/CD1/01 - One.flac"),
            (1, f"{HELP}/CD1/02 - Two.flac"),
            (2, f"{HELP}/CD2/01 - Three.flac"),
        ]
        added = old.tracks.get(disc_number=2)
        assert [(link.artist, link.position) for link in added.artist_links.all()] == [
            (old.artist, 0)
        ]
        assert Album.objects.count() == 1
        assert candidate.album == old
        (entry,) = entries(JournalAction.UPDATE)
        assert (entry.object_id, entry.message) == (old.pk, "Альбом дополнен диском 2.")
        assert entry.details == {
            "path": HELP,
            "discs": [2],
            "disc_total": 2,
            "moved_tracks": 2,
            "backup": f"{timezone.localdate():%Y-%m-%d}/{candidate.pk}",
            "candidate": candidate.pk,
        }
        assert not entries(JournalAction.CREATE)
        rescan.assert_called_once_with()
        assert list(folders.backup.iterdir()) == []
        assert list(folders.incoming.iterdir()) == []

    def test_discs_already_in_subfolders_stay_where_they_are(self, folders, anna):
        album = AlbumFactory.create(
            artist=ArtistFactory.create(name="The Beatles"),
            title="Help!",
            path=HELP,
            quality="FLAC 16-44",
            disc_total=2,
        )
        for disc in (1, 2):
            path = f"{HELP}/CD{disc}/01 - Old.flac"
            flac(folders.collection, path, TITLE="Old", TRACKNUMBER="1", DISCNUMBER=str(disc))
            TrackFactory.create(album=album, disc_number=disc, track_number=1, path=path)
        touch(folders.collection, f"{HELP}/CD1/cd1.log")
        put_tracks(folders, "Help! CD3", titles=("Three",), DISCNUMBER="3")
        candidate = self.extending(anna, album, "Help! CD3")
        before = snapshot(folders.collection)

        adding.add_candidate(candidate.pk)

        assert_added(candidate)
        assert tree(folders.collection) == [
            f"{HELP}/CD1/01 - Old.flac",
            f"{HELP}/CD1/cd1.log",
            f"{HELP}/CD2/01 - Old.flac",
            f"{HELP}/CD3/01 - Three.flac",
        ]
        assert before.items() <= snapshot(folders.collection).items()
        assert sorted(album.tracks.values_list("path", flat=True)) == [
            f"{HELP}/CD1/01 - Old.flac",
            f"{HELP}/CD2/01 - Old.flac",
            f"{HELP}/CD3/01 - Three.flac",
        ]
        album.refresh_from_db()
        assert album.disc_total == 3
        tags = read_audio(folders.collection / HELP / "CD3/01 - Three.flac").tags
        assert (tags["discnumber"], tags["disctotal"]) == (["3"], ["3"])
        (entry,) = entries(JournalAction.UPDATE)
        assert (entry.message, entry.details["moved_tracks"]) == ("Альбом дополнен диском 3.", 0)

    def test_several_discs_and_files_outside_disc_folders(self, folders, anna, old):
        put_tracks(folders, "Box/CD2", titles=("Two",))
        put_tracks(folders, "Box/CD3", titles=("Three",))
        touch(folders.incoming, "Box/Scans/front.jpg", "Box/notes.txt", "Box/CD3/cd3.log")
        candidate = self.extending(anna, old, "Box")

        adding.add_candidate(candidate.pk)

        assert_added(candidate)
        # Всё, что принёс кандидат, лежит в папках его дисков; лишнее — у первого из них.
        assert tree(folders.collection) == [
            f"{HELP}/CD1/01 - One.flac",
            f"{HELP}/CD1/02 - Two.flac",
            f"{HELP}/CD2/01 - Two.flac",
            f"{HELP}/CD2/Scans/front.jpg",
            f"{HELP}/CD2/notes.txt",
            f"{HELP}/CD3/01 - Three.flac",
            f"{HELP}/CD3/cd3.log",
            f"{HELP}/cover.jpg",
            f"{HELP}/rip.log",
        ]
        old.refresh_from_db()
        assert old.disc_total == 3
        (entry,) = entries(JournalAction.UPDATE)
        assert entry.message == "Альбом дополнен дисками 2, 3."

    def test_failure_puts_everything_back(self, folders, anna, old, mocker):
        put_tracks(folders, "Help! CD2", titles=("Three",), DISCNUMBER="2")
        candidate = self.extending(anna, old, "Help! CD2")
        incoming_before = snapshot(folders.incoming)
        collection_before = snapshot(folders.collection)
        mocker.patch.object(adding, "finish_adding", side_effect=IntegrityError("duplicate key"))
        rescan = mocker.patch.object(adding, "request_lms_rescan")

        adding.add_candidate(candidate.pk)

        assert "Альбом не записался в базу" in failure(candidate)
        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.IN_PROGRESS
        assert (candidate.finished_by, candidate.album, candidate.backup_path) == (None, None, "")
        # Нового диска нет, старые треки в корне, пустой CD1 убран.
        assert snapshot(folders.collection) == collection_before
        assert snapshot(folders.incoming) == incoming_before
        assert list(folders.backup.iterdir()) == []
        old.refresh_from_db()
        assert old.disc_total == 1
        assert sorted(old.tracks.values_list("path", flat=True)) == [
            f"{HELP}/01 - One.flac",
            f"{HELP}/02 - Two.flac",
        ]
        assert Track.objects.count() == 2
        assert not entries(JournalAction.UPDATE)
        rescan.assert_not_called()


class TestLooseTracks:
    def test_only_the_tracks_leave_incoming(self, folders, anna):
        put_tracks(folders, "")
        touch(folders.incoming, "notes.txt", "Other/readme.txt")
        candidate = run("")
        Candidate.objects.filter(pk=candidate.pk).update(
            status=CandidateStatus.ADDING,
            taken_by=anna,
            finished_by=anna,
            parse_errors=[],
            chosen_artist=ArtistFactory.create(name="The Beatles"),
        )

        adding.add_candidate(candidate.pk)

        assert tree(folders.collection) == [
            f"{HELP}/01 - Help!.flac",
            f"{HELP}/02 - The Night Before.flac",
        ]
        assert tree(folders.incoming) == ["Other/readme.txt", "notes.txt"]
        assert list(folders.backup.iterdir()) == []
        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.ACCEPTED


class TestArtist:
    def test_new_artist_with_another_spelling_gets_alias(self, folders, anna):
        put_tracks(folders, "Help!", ARTIST="Битлз")
        candidate = adding_candidate(anna, "Help!", name="The Beatles")
        assert candidate.detected_artist == "Битлз"

        adding.add_candidate(candidate.pk)

        assert_added(candidate)
        artist = Artist.objects.get(name="The Beatles")
        assert Album.objects.get().artist == artist
        assert list(artist.aliases.values_list("name", flat=True)) == ["Битлз"]
        (made,) = entries(JournalAction.CREATE, object_repr="The Beatles")
        assert "добавлен в словарь вместе с альбомом" in made.message
        (alias,) = entries(JournalAction.CREATE, object_repr="Битлз")
        assert alias.message == "Псевдоним «Битлз» добавлен исполнителю «The Beatles»."
        # Новый исполнитель записан в теги без имени для сортировки: его пока нет.
        tags = read_audio(folders.collection / HELP / "01 - Help!.flac").tags
        assert tags["albumartist"] == ["The Beatles"]
        assert "albumartistsort" not in tags

    def test_same_key_is_not_an_alias(self, folders, anna):
        put_tracks(folders, "Help!", ARTIST="BEATLES")
        candidate = adding_candidate(anna, "Help!", name="The Beatles")

        adding.add_candidate(candidate.pk)

        assert_added(candidate)
        assert Artist.objects.filter(name="The Beatles").count() == 1
        assert not ArtistAlias.objects.exists()

    def test_spelling_known_to_the_artist_is_not_repeated(self, folders, anna):
        beatles = ArtistFactory.create(name="The Beatles")
        ArtistAliasFactory.create(artist=beatles, name="Битлз")
        put_tracks(folders, "Help!", ARTIST="Битлз")
        candidate = adding_candidate(anna, "Help!", beatles)
        Candidate.objects.filter(pk=candidate.pk).update(detected_artist="Битлз")

        adding.add_candidate(candidate.pk)

        assert_added(candidate)
        assert ArtistAlias.objects.count() == 1

    def test_alias_of_another_artist_is_skipped_with_a_note(self, folders, anna):
        beatles = ArtistFactory.create(name="The Beatles")
        other = ArtistFactory.create(name="Битлс")
        ArtistAliasFactory.create(artist=other, name="Битлз")
        put_tracks(folders, "Help!")
        candidate = adding_candidate(anna, "Help!", beatles)
        Candidate.objects.filter(pk=candidate.pk).update(detected_artist="БИТЛЗ")

        adding.add_candidate(candidate.pk)

        assert_added(candidate)
        assert list(ArtistAlias.objects.values_list("artist", flat=True)) == [other.pk]
        (note,) = entries(JournalAction.ERROR)
        assert note.message == (
            "Псевдоним «БИТЛЗ» не добавлен: так уже записан исполнитель «Битлс». Проверьте словарь."
        )
        assert note.object_repr == "The Beatles"
        # Это не отказ: альбом добавлен.
        assert Album.objects.get().artist == beatles

    def test_no_spelling_no_alias(self, folders, anna):
        beatles = ArtistFactory.create(name="The Beatles")
        put_tracks(folders, "Help!")
        candidate = adding_candidate(anna, "Help!", beatles)
        Candidate.objects.filter(pk=candidate.pk).update(detected_artist="")

        adding.add_candidate(candidate.pk)

        assert_added(candidate)
        assert not ArtistAlias.objects.exists()

    def test_artist_that_appeared_meanwhile_is_reused(self, folders, anna):
        put_tracks(folders, "Help!")
        candidate = adding_candidate(anna, "Help!", name="The Beatles")
        # Другое добавление успело создать того же исполнителя, пока этот альбом ждал.
        winner = ArtistFactory.create(name="the beatles")

        adding.add_candidate(candidate.pk)

        assert_added(candidate)
        assert Artist.objects.count() == 1
        assert Album.objects.get().artist == winner
        (entry,) = entries(JournalAction.CREATE, object_repr=str(Album.objects.get()))
        assert entry.message.endswith(
            "Исполнитель «the beatles» уже появился в словаре — альбом записан ему."
        )
        assert not entries(JournalAction.CREATE, object_repr="the beatles")

    def test_disambiguation_makes_another_artist(self, folders, anna):
        ArtistFactory.create(name="The Beatles")
        put_tracks(folders, "Help!")
        candidate = adding_candidate(anna, "Help!", name="The Beatles")
        Candidate.objects.filter(pk=candidate.pk).update(new_artist_disambiguation="tribute")

        adding.add_candidate(candidate.pk)

        assert_added(candidate)
        assert Album.objects.get().artist.disambiguation == "tribute"
        assert Artist.objects.count() == 2


class TestMusicBrainzArtist:
    @pytest.fixture
    def release(self, mocker):
        """Релиз MusicBrainz, который вернёт клиент."""
        details = ReleaseDetails(id="r", title="Help!", artist="The Beatles", artist_id=MBID)
        return mocker.patch.object(adding, "get_release", return_value=details)

    def add(self, folders, anna, *, release_id="3a6d1b2e-0c6f-4b0a-9d3e-6f3a8f1d2c11", artist=None):
        put_tracks(folders, "Help!")
        candidate = adding_candidate(anna, "Help!", artist, name="" if artist else "The Beatles")
        Candidate.objects.filter(pk=candidate.pk).update(musicbrainz_release_id=release_id)
        adding.add_candidate(candidate.pk)
        return candidate

    def test_id_taken_from_release_of_the_same_artist(self, folders, anna, release):
        self.add(folders, anna)

        release.assert_called_once_with("3a6d1b2e-0c6f-4b0a-9d3e-6f3a8f1d2c11")
        assert Artist.objects.get(name="The Beatles").musicbrainz_id == UUID(MBID)
        (entry,) = entries(JournalAction.CREATE, object_repr="The Beatles")
        assert entry.details["musicbrainz_id"] == MBID
        assert Album.objects.get().musicbrainz_release_id == UUID(
            "3a6d1b2e-0c6f-4b0a-9d3e-6f3a8f1d2c11"
        )

    def test_case_of_the_name_does_not_matter(self, folders, anna, release):
        release.return_value.artist = "THE BEATLES"

        self.add(folders, anna)

        assert Artist.objects.get().musicbrainz_id == UUID(MBID)

    def test_other_artist_in_release_gives_no_id(self, folders, anna, release):
        release.return_value.artist = "Various Artists"

        self.add(folders, anna)

        assert Artist.objects.get().musicbrainz_id is None

    def test_release_without_artist_id_gives_no_id(self, folders, anna, release):
        release.return_value.artist_id = ""

        self.add(folders, anna)

        assert Artist.objects.get().musicbrainz_id is None

    def test_id_of_another_artist_is_not_taken(self, folders, anna, release):
        ArtistFactory.create(name="Beatles, The", musicbrainz_id=MBID)

        self.add(folders, anna)

        assert Artist.objects.get(name="The Beatles").musicbrainz_id is None

    def test_unavailable_musicbrainz_is_not_a_failure(self, folders, anna, release):
        release.side_effect = MusicBrainzError("нет связи")

        candidate = self.add(folders, anna)

        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.ACCEPTED
        assert Artist.objects.get().musicbrainz_id is None

    def test_no_release_no_request(self, folders, anna, release):
        self.add(folders, anna, release_id=None)

        release.assert_not_called()

    def test_existing_artist_is_not_asked_about(self, folders, anna, release):
        self.add(folders, anna, artist=ArtistFactory.create(name="The Beatles"))

        release.assert_not_called()


class TestRollback:
    """Любая неудача возвращает всё как было; пострадать может только само добавление."""

    @pytest.fixture
    def image_album(self, folders, anna, image_flac):
        put_image(folders, "Rock/BEATLES - Помощь!", image_flac)
        touch(folders.incoming, "Rock/BEATLES - Помощь!/scans/front.jpg")
        beatles = ArtistFactory.create(name="The Beatles")
        candidate = adding_candidate(anna, "Rock/BEATLES - Помощь!", beatles)
        return candidate, snapshot(folders.incoming)

    @pytest.fixture
    def files_album(self, folders, anna):
        put_tracks(folders, "Rock/Help!")
        touch(folders.incoming, "Rock/Help!/rip.log")
        candidate = adding_candidate(anna, "Rock/Help!", name="The Beatles")
        return candidate, snapshot(folders.incoming)

    def test_folder_occupied_at_adding_time(self, folders, files_album):
        candidate, before = files_album
        # Пока кандидат ждал, на этом месте появилась чужая папка.
        touch(folders.collection, f"{HELP}/other.flac")

        adding.add_candidate(candidate.pk)

        assert_rolled_back(folders, candidate, before, f"Папка «{HELP}» в коллекции уже есть")
        assert tree(folders.collection) == [f"{HELP}/other.flac"]

    def test_image_cut_fails(self, folders, image_album, mocker):
        candidate, before = image_album
        mocker.patch.object(
            adding,
            "cut_image",
            side_effect=SplitError("Трек «01.flac» нарезан неточно: звук отличается от образа."),
        )

        adding.add_candidate(candidate.pk)

        assert_rolled_back(folders, candidate, before, "нарезан неточно")
        assert tree(folders.collection) == []

    def test_cue_changed_after_analysis(self, folders, image_album):
        candidate, _ = image_album
        cue(
            folders.incoming,
            "Rock/BEATLES - Помощь!/CDImage.cue",
            IMAGE_CUE.replace("00:03:00", "00:04:00"),
            "cp1251",
        )
        Candidate.objects.filter(pk=candidate.pk).update(
            fingerprint=fingerprint_of(folders.incoming, candidate.path)
        )
        before = snapshot(folders.incoming)

        adding.add_candidate(candidate.pk)

        assert_rolled_back(folders, candidate, before, "изменились после разбора")

    def test_tags_fail_to_write_after_copying(self, folders, files_album, mocker):
        candidate, before = files_album
        real = adding.write_tags
        calls = []

        def second_fails(path, values):
            calls.append(path)
            if len(calls) == 2:
                raise TagWriteError("Не удалось записать теги в «02 - The Night Before.flac».")
            real(path, values)

        mocker.patch.object(adding, "write_tags", side_effect=second_fails)

        adding.add_candidate(candidate.pk)

        assert_rolled_back(folders, candidate, before, "Не удалось записать теги в «02 - The Night")
        assert tree(folders.collection) == []

    def test_database_fails_after_placing(self, folders, files_album, mocker):
        candidate, before = files_album
        mocker.patch.object(adding, "finish_adding", side_effect=IntegrityError("duplicate key"))
        placed = []
        real_place = adding._place

        def watch(job, folder):
            real_place(job, folder)
            placed.append(tree(folders.collection))

        mocker.patch.object(adding, "_place", side_effect=watch)

        adding.add_candidate(candidate.pk)

        # Папка успела встать в коллекцию, а потом ушла из неё целиком, вместе с папкой исполнителя.
        assert placed == [
            [f"{HELP}/01 - Help!.flac", f"{HELP}/02 - The Night Before.flac", f"{HELP}/rip.log"]
        ]
        assert_rolled_back(folders, candidate, before, "Альбом не записался в базу")
        assert list(folders.collection.iterdir()) == []
        assert not Artist.objects.exists()
        assert not Track.objects.exists()
        # Папка встала в Incoming так, что кандидата можно подтверждать снова.
        assert fingerprint_of(folders.incoming, candidate.path) == candidate.fingerprint

    def test_not_enough_space(self, folders, files_album, mocker):
        candidate, before = files_album
        mocker.patch.object(
            adding,
            "check_free_space",
            side_effect=NotEnoughSpaceError(
                "Не хватает места: нужно 1,0 ГБ с запасом 10 %, свободно 0,1 ГБ."
            ),
        )

        adding.add_candidate(candidate.pk)

        assert_rolled_back(folders, candidate, before, "Не хватает места")

    def test_folder_changed_after_accept(self, folders, files_album):
        candidate, _ = files_album
        touch(folders.incoming, "Rock/Help!/new.txt")
        before = snapshot(folders.incoming)

        adding.add_candidate(candidate.pk)

        assert_rolled_back(
            folders,
            candidate,
            before,
            "Папка изменилась после подтверждения — разберите кандидата заново.",
        )

    def test_folder_gone_from_incoming(self, folders, files_album):
        candidate, _ = files_album
        shutil.rmtree(folders.incoming / "Rock")

        adding.add_candidate(candidate.pk)

        assert_rolled_back(folders, candidate, {}, "Папки «Rock/Help!» в Incoming больше нет")

    def test_foreign_audio_inside_the_folder(self, folders, files_album):
        candidate, _ = files_album
        # Другой альбом внутри этой папки уехал бы в бэкап и пропал вместе с ним.
        flac(folders.incoming, "Rock/Help!/Bonus/01 - Extra.flac", TITLE="Extra")
        Candidate.objects.filter(pk=candidate.pk).update(
            fingerprint=fingerprint_of(folders.incoming, candidate.path)
        )
        before = snapshot(folders.incoming)

        adding.add_candidate(candidate.pk)

        assert_rolled_back(
            folders, candidate, before, "чужое аудио «Rock/Help!/Bonus/01 - Extra.flac»"
        )

    def test_service_files_are_not_foreign(self, folders, files_album):
        candidate, _ = files_album
        flac(folders.incoming, "Rock/Help!/@eaDir/01.flac")
        flac(folders.incoming, "Rock/Help!/.01 - hidden.flac")

        adding.add_candidate(candidate.pk)

        assert_added(candidate)

    def test_track_without_number(self, folders, files_album):
        candidate, before = files_album
        CandidateTrack.objects.filter(candidate=candidate).update(track_number=None)

        adding.add_candidate(candidate.pk)

        assert_rolled_back(folders, candidate, before, "У трека нет номера")

    @pytest.mark.parametrize("decision", ["replace", "extend"])
    @pytest.mark.parametrize("album_gone", ["in trash", "purged"])
    def test_album_of_the_decision_is_gone(self, folders, files_album, decision, album_gone):
        candidate, before = files_album
        album = None
        if album_gone == "in trash":
            album = AlbumFactory.create(path="Elsewhere", deleted_at=timezone.now())
        Candidate.objects.filter(pk=candidate.pk).update(
            duplicate_decision=decision, duplicate_album=album
        )

        adding.add_candidate(candidate.pk)

        assert_rolled_back(folders, candidate, before, "Альбома, к которому относится решение")

    def test_unexpected_error(self, folders, files_album, mocker, caplog):
        candidate, before = files_album
        mocker.patch.object(adding, "write_tags", side_effect=RuntimeError("boom"))

        with caplog.at_level(logging.ERROR):
            adding.add_candidate(candidate.pk)

        assert_rolled_back(
            folders, candidate, before, "Неожиданная ошибка — подробности в логе сервиса."
        )
        assert "Не удалось добавить кандидата" in caplog.text
        assert "RuntimeError: boom" in caplog.text

    def test_disk_error_names_the_file(self, folders, files_album, mocker):
        candidate, before = files_album
        error = PermissionError(errno.EACCES, "Permission denied", "/music/Help!/01.flac")
        mocker.patch.object(adding.shutil, "copy2", side_effect=error)

        adding.add_candidate(candidate.pk)

        assert_rolled_back(
            folders,
            candidate,
            before,
            "Ошибка при работе с файлами: Permission denied («/music/Help!/01.flac»).",
        )

    def test_time_limit(self, folders, files_album, mocker):
        candidate, before = files_album
        mocker.patch.object(adding, "write_tags", side_effect=SoftTimeLimitExceeded())

        adding.add_candidate(candidate.pk)

        assert_rolled_back(folders, candidate, before, "не уложилось в отведённое время")

    @pytest.fixture
    def two_discs(self, folders, anna):
        put_tracks(folders, "Rock/Past Times CD1", titles=("One",))
        put_tracks(folders, "Rock/Past Times CD2", titles=("Two",))
        candidate = adding_candidate(anna, "Rock/Past Times CD1", name="The Beatles")
        return candidate, snapshot(folders.incoming)

    def interrupt_second_move(self, folders, mocker, real_move, error):
        """Бэкап прервался на второй папке: первая уже переехала."""
        moved = []

        def move(source, destination):
            if destination.is_relative_to(folders.backup):
                moved.append(source)
                if len(moved) == 2:
                    raise error
            real_move(source, destination)

        mocker.patch.object(adding, "move", side_effect=move)

    def test_backup_interrupted_halfway(self, folders, two_discs, mocker, real_move):
        candidate, before = two_discs
        self.interrupt_second_move(folders, mocker, real_move, OSError(errno.EIO, "I/O error"))

        adding.add_candidate(candidate.pk)

        # Первая папка вернулась из бэкапа к той, что осталась на месте.
        assert_rolled_back(folders, candidate, before, "Ошибка при работе с файлами: I/O error")
        assert tree(folders.collection) == []

    def test_candidate_changed_while_adding(self, folders, files_album, mocker):
        candidate, before = files_album
        # Условный переход не находит кандидата в «добавляется»: его кто-то успел изменить.
        mocker.patch.object(workflow, "_move", return_value=False)

        adding.add_candidate(candidate.pk)

        # Чужой статус не изменяется, файлы на местах, причина записана в журнал.
        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.ADDING
        assert candidate.backup_path == ""
        assert snapshot(folders.incoming) == before
        assert tree(folders.collection) == []
        assert not Album.objects.exists()
        (entry,) = entries(JournalAction.ERROR)
        assert entry.message.startswith("Не удалось добавить в коллекцию. С кандидатом уже что-то")

    def test_message_ends_with_a_full_stop(self, folders, files_album, mocker):
        candidate, _ = files_album
        mocker.patch.object(adding, "write_tags", side_effect=TagWriteError("Не вышло"))

        adding.add_candidate(candidate.pk)

        assert failure(candidate) == "Не удалось добавить в коллекцию. Не вышло."

    def test_old_failure_is_replaced_by_the_new_one(self, folders, files_album, mocker):
        candidate, _ = files_album
        mocker.patch.object(adding, "write_tags", side_effect=TagWriteError("Первая."))
        adding.add_candidate(candidate.pk)
        accept_again(candidate)
        mocker.patch.object(adding, "write_tags", side_effect=TagWriteError("Вторая."))

        adding.add_candidate(candidate.pk)

        assert failure(candidate) == "Не удалось добавить в коллекцию. Вторая."
        assert len(entries(JournalAction.ERROR)) == 2


def accept_again(candidate):
    """Человек подтверждает кандидата, вернувшегося после неудачи."""
    candidate.refresh_from_db()
    accept(candidate, candidate.taken_by)


class TestRollbackFails:
    @pytest.fixture
    def broken_cut(self, folders, anna, image_flac, mocker):
        """Образ, который не нарезался, — после того как он уехал в бэкап."""
        put_image(folders, "Rock/BEATLES - Помощь!", image_flac)
        candidate = adding_candidate(
            anna, "Rock/BEATLES - Помощь!", ArtistFactory.create(name="The Beatles")
        )
        mocker.patch.object(adding, "cut_image", side_effect=SplitError("Нарезка не удалась."))
        return candidate

    def test_sources_stay_in_the_backup(self, folders, broken_cut, mocker, real_move):
        candidate = broken_cut

        def no_way_back(source, destination):
            if destination.is_relative_to(folders.incoming):
                raise OSError(errno.EACCES, "Permission denied")
            real_move(source, destination)

        mocker.patch.object(adding, "move", side_effect=no_way_back)

        adding.add_candidate(candidate.pk)

        candidate.refresh_from_db()
        backup = folders.backup / candidate.backup_path
        message = failure(candidate)
        # Исходная причина не потерялась, а к ней добавлено, где искать файлы.
        assert message == (
            "Не удалось добавить в коллекцию. Нарезка не удалась. "
            f"Исходные файлы остались в бэкапе «{backup}» — верните их в Incoming вручную."
        )
        assert candidate.status == CandidateStatus.IN_PROGRESS
        assert candidate.backup_path.endswith(f"/{candidate.pk}")
        assert tree(backup) == [
            "Rock/BEATLES - Помощь!/CDImage.cue",
            "Rock/BEATLES - Помощь!/CDImage.flac",
        ]
        assert tree(folders.incoming) == []
        assert tree(folders.collection) == []

    def test_album_stays_in_the_collection(self, folders, anna, mocker, real_move):
        put_tracks(folders, "Help!")
        candidate = adding_candidate(anna, "Help!", name="The Beatles")
        before = snapshot(folders.incoming)
        mocker.patch.object(adding, "finish_adding", side_effect=IntegrityError("duplicate key"))

        def stuck(source, destination):
            if destination.is_relative_to(folders.collection / adding.STAGING_FOLDER):
                raise OSError(errno.EBUSY, "Device or resource busy")
            real_move(source, destination)

        mocker.patch.object(adding, "move", side_effect=stuck)

        adding.add_candidate(candidate.pk)

        message = failure(candidate)
        assert message.endswith(
            "Недоделанные файлы не удалось убрать — "
            f"удалите папку «{folders.collection / HELP}» вручную."
        )
        assert "Альбом не записался в базу" in message
        # С файлами в Incoming всё в порядке, поэтому бэкап убран.
        assert snapshot(folders.incoming) == before
        assert list(folders.backup.iterdir()) == []
        candidate.refresh_from_db()
        assert candidate.backup_path == ""
        assert (folders.collection / HELP / "01 - Help!.flac").exists()


class TestCrashRecovery:
    @pytest.fixture
    def crashed(self, folders, anna, image_flac, mocker):
        """Воркер завершился посреди сборки: исходные файлы лежат в бэкапе, а Incoming пуст."""
        put_image(folders, "Rock/BEATLES - Помощь!", image_flac)
        beatles = ArtistFactory.create(name="The Beatles")
        candidate = adding_candidate(anna, "Rock/BEATLES - Помощь!", beatles)
        # Воркер аварийно завершился: ни откат, ни очистка не выполняются.
        mocker.patch.object(adding, "_build", side_effect=KeyboardInterrupt)
        with pytest.raises(KeyboardInterrupt):
            adding.add_candidate(candidate.pk)
        mocker.stopall()
        candidate.refresh_from_db()
        return candidate

    def test_state_after_the_crash(self, folders, crashed):
        assert crashed.status == CandidateStatus.ADDING
        assert crashed.backup_path.endswith(f"/{crashed.pk}")
        assert tree(folders.incoming) == []
        assert tree(folders.backup / crashed.backup_path) == [
            "Rock/BEATLES - Помощь!/CDImage.cue",
            "Rock/BEATLES - Помощь!/CDImage.flac",
        ]

    def test_task_finishes_from_the_backup(self, folders, crashed):
        # Недоделанная сборка прошлого запуска мешала бы: в ней лишний файл.
        touch(folders.collection / adding.STAGING_FOLDER / str(crashed.pk), "junk.txt")

        adding.add_candidate(crashed.pk)

        assert_added(crashed)
        assert tree(folders.collection) == [
            f"{HELP_RU}/01 - Вчера.flac",
            f"{HELP_RU}/02 - Помогите!.flac",
        ]
        assert list(folders.backup.iterdir()) == []
        assert list(folders.incoming.iterdir()) == []
        crashed.refresh_from_db()
        assert crashed.backup_path == ""
        assert Album.objects.get().path == HELP_RU

    def test_task_rolls_back_to_incoming_if_it_cannot_finish(self, folders, crashed, mocker):
        mocker.patch.object(adding, "write_tags", side_effect=TagWriteError("Не вышло."))

        adding.add_candidate(crashed.pk)

        crashed.refresh_from_db()
        assert crashed.status == CandidateStatus.IN_PROGRESS
        assert crashed.backup_path == ""
        assert tree(folders.incoming) == [
            "Rock/BEATLES - Помощь!/CDImage.cue",
            "Rock/BEATLES - Помощь!/CDImage.flac",
        ]
        assert list(folders.backup.iterdir()) == []

    def test_crash_during_backup_rolls_back_on_next_run(self, folders, anna, mocker, real_move):
        put_tracks(folders, "Rock/Past Times CD1", titles=("One",))
        put_tracks(folders, "Rock/Past Times CD2", titles=("Two",))
        candidate = adding_candidate(anna, "Rock/Past Times CD1", name="The Beatles")
        before = snapshot(folders.incoming)
        moved = []

        def die_on_second(source, destination):
            moved.append(source)
            if len(moved) == 2:
                raise KeyboardInterrupt
            real_move(source, destination)

        mocker.patch.object(adding, "move", side_effect=die_on_second)
        with pytest.raises(KeyboardInterrupt):
            adding.add_candidate(candidate.pk)
        mocker.stopall()
        assert tree(folders.incoming) == ["Rock/Past Times CD2/01 - Two.flac"]

        # Бэкап неполный, и дособрать альбом нечем: всё возвращается в Incoming.
        adding.add_candidate(candidate.pk)

        assert_rolled_back(folders, candidate, before, "Ошибка при работе с файлами")
        assert tree(folders.collection) == []

    def test_leftover_staging_is_removed_at_start(self, folders, anna):
        put_tracks(folders, "Help!")
        candidate = adding_candidate(anna, "Help!", name="The Beatles")
        junk = folders.collection / adding.STAGING_FOLDER / str(candidate.pk)
        touch(junk, f"{HELP}/old.flac")
        other = folders.collection / adding.STAGING_FOLDER / "999"
        touch(other, "keep.txt")

        adding.add_candidate(candidate.pk)

        assert_added(candidate)
        # Чужая сборка (другого кандидата) не тронута.
        assert tree(folders.collection) == [
            f"{adding.STAGING_FOLDER}/999/keep.txt",
            f"{HELP}/01 - Help!.flac",
            f"{HELP}/02 - The Night Before.flac",
        ]

    def test_crash_before_anything_moved(self, folders, anna):
        put_tracks(folders, "Help!")
        candidate = adding_candidate(anna, "Help!", name="The Beatles")
        # Путь бэкапа записан, а папки ещё нет: воркер завершился до переноса.
        Candidate.objects.filter(pk=candidate.pk).update(backup_path="2020-01-01/777")

        adding.add_candidate(candidate.pk)

        assert_added(candidate)
        assert list(folders.backup.iterdir()) == []

    def test_empty_backup_means_nothing_to_add_from(self, folders, anna):
        put_tracks(folders, "Help!")
        candidate = adding_candidate(anna, "Help!", name="The Beatles")
        shutil.rmtree(folders.incoming / "Help!")
        (folders.backup / "2020-01-01/777").mkdir(parents=True)
        Candidate.objects.filter(pk=candidate.pk).update(backup_path="2020-01-01/777")

        adding.add_candidate(candidate.pk)

        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.IN_PROGRESS
        assert candidate.backup_path == ""
        assert "В бэкапе" in failure(candidate)
        assert list(folders.backup.iterdir()) == []

    def test_candidate_not_in_adding_is_left_alone(self, folders, anna):
        put_tracks(folders, "Help!")
        candidate = run("Help!")
        junk = folders.collection / adding.STAGING_FOLDER / str(candidate.pk)
        touch(junk, "keep.txt")
        before = snapshot(folders.incoming)

        adding.add_candidate(candidate.pk)

        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.READY
        assert snapshot(folders.incoming) == before
        assert (junk / "keep.txt").exists()
        assert not JournalEntry.objects.filter(action=JournalAction.ERROR).exists()

    def test_unknown_candidate_is_ignored(self, folders):
        adding.add_candidate(12345)

        assert not JournalEntry.objects.exists()


class TestLmsRescan:
    @pytest.fixture
    def rescan(self, mocker):
        return mocker.patch.object(adding, "request_lms_rescan")

    @pytest.fixture
    def candidate(self, folders, anna):
        put_tracks(folders, "Help!")
        return adding_candidate(anna, "Help!", name="The Beatles")

    def test_requested_once_the_album_is_added(self, candidate, rescan):
        adding.add_candidate(candidate.pk)

        assert_added(candidate)
        rescan.assert_called_once_with()

    def test_deferred_through_the_task(self, candidate, mocker):
        apply_async = mocker.patch.object(lms_tasks.rescan_lms, "apply_async")

        adding.add_candidate(candidate.pk)

        apply_async.assert_called_once_with(countdown=30)

    def test_not_requested_when_adding_fails(self, candidate, rescan, mocker):
        mocker.patch.object(adding, "write_tags", side_effect=TagWriteError("Не вышло."))

        adding.add_candidate(candidate.pk)

        rescan.assert_not_called()

    def test_not_requested_for_unknown_candidate(self, folders, rescan):
        adding.add_candidate(404)

        rescan.assert_not_called()

    def test_failure_of_the_request_does_not_undo_the_album(
        self, folders, candidate, rescan, caplog
    ):
        rescan.side_effect = ConnectionError("Redis недоступен")

        with caplog.at_level(logging.ERROR):
            adding.add_candidate(candidate.pk)

        assert_added(candidate)
        assert Album.objects.get().path == HELP
        assert (folders.collection / HELP / "01 - Help!.flac").exists()
        # Остальное после добавления тоже сделано: бэкап убран.
        assert list(folders.backup.iterdir()) == []
        assert "Не удалось поставить в очередь обновление LMS" in caplog.text
        assert "Redis недоступен" in caplog.text
        assert not entries(JournalAction.ERROR)


class TestCleanUp:
    @pytest.fixture
    def added(self, folders, anna):
        put_tracks(folders, "Help!")
        return adding_candidate(anna, "Help!", name="The Beatles")

    @pytest.fixture
    def stuck_backup(self, folders, mocker):
        """Бэкап не удаляется: остальное выполняется как обычно."""
        real = shutil.rmtree

        def rmtree(path, *args, **kwargs):
            if Path(path).is_relative_to(folders.backup):
                raise PermissionError(errno.EACCES, "Permission denied", str(path))
            return real(path, *args, **kwargs)

        return mocker.patch.object(adding.shutil, "rmtree", side_effect=rmtree)

    def test_backup_that_cannot_be_deleted_is_reported(self, folders, added, stuck_backup):
        adding.add_candidate(added.pk)

        added.refresh_from_db()
        # Альбом добавлен, а лишний бэкап остался и записан в журнал.
        assert added.status == CandidateStatus.ACCEPTED
        assert Album.objects.exists()
        backup = folders.backup / added.backup_path
        assert (backup / "Help!/01 - Help!.flac").exists()
        (entry,) = entries(JournalAction.ERROR)
        assert entry.object_id == added.pk
        assert entry.message == (
            f"Альбом добавлен, но бэкап «{backup}» удалить не удалось: Permission denied. "
            "Папку можно удалить вручную."
        )
        assert entry.details == {"backup": added.backup_path}

    def test_leftover_backup_does_not_stop_the_rescan(self, added, stuck_backup, mocker):
        rescan = mocker.patch.object(adding, "request_lms_rescan")

        adding.add_candidate(added.pk)

        rescan.assert_called_once_with()

    def test_next_run_removes_the_leftover_backup(self, folders, added, stuck_backup, mocker):
        adding.add_candidate(added.pk)
        mocker.stopall()
        added.refresh_from_db()
        assert added.backup_path

        # Задачу запустили заново, например после падения воркера.
        adding.add_candidate(added.pk)

        added.refresh_from_db()
        assert added.status == CandidateStatus.ACCEPTED
        assert added.backup_path == ""
        assert list(folders.backup.iterdir()) == []
        assert Album.objects.count() == 1

    def test_backup_that_is_already_gone(self, folders, added):
        Candidate.objects.filter(pk=added.pk).update(
            status=CandidateStatus.ACCEPTED, backup_path="2020-01-01/5"
        )

        adding.add_candidate(added.pk)

        added.refresh_from_db()
        assert added.backup_path == ""
        assert not JournalEntry.objects.filter(action=JournalAction.ERROR).exists()

    def test_leftovers_in_incoming_are_not_a_failure(self, folders, added, mocker, caplog):
        real = adding.remove_empty_parents

        def tidy(path, root):
            if root == folders.incoming:
                raise OSError("нет прав")
            real(path, root)

        mocker.patch.object(adding, "remove_empty_parents", side_effect=tidy)

        with caplog.at_level(logging.WARNING):
            adding.add_candidate(added.pk)

        assert_added(added)
        assert "Не удалось убрать остатки после добавления" in caplog.text
        assert not entries(JournalAction.ERROR)


class TestTask:
    def test_runs_and_frees_the_lock(self, folders, anna):
        put_tracks(folders, "Help!")
        candidate = adding_candidate(anna, "Help!", name="The Beatles")

        tasks.add_to_collection(candidate.pk)

        assert_added(candidate)
        assert cache.get(locks.COLLECTION_LOCK_KEY) is None

    def test_waits_while_another_album_is_being_added(self, folders, anna):
        put_tracks(folders, "Help!")
        candidate = adding_candidate(anna, "Help!", name="The Beatles")
        with locks.collection_lock() as acquired:
            assert acquired

            # Сколько бы раз задача уже ни ждала, она встаёт в очередь снова.
            with expect_retry(tasks.add_to_collection, countdown=30):
                tasks.add_to_collection.run(candidate.pk)

            # Занятая блокировка не снимается чужой задачей.
            assert cache.get(locks.COLLECTION_LOCK_KEY) is not None
        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.ADDING
        assert tree(folders.collection) == []
        assert (folders.incoming / "Help!/01 - Help!.flac").exists()

    def test_lock_is_released_after_failure(self, folders, anna, mocker):
        put_tracks(folders, "Help!")
        candidate = adding_candidate(anna, "Help!", name="The Beatles")
        mocker.patch.object(adding, "write_tags", side_effect=TagWriteError("Не вышло."))

        tasks.add_to_collection(candidate.pk)

        assert cache.get(locks.COLLECTION_LOCK_KEY) is None

    def test_lock_outlives_the_time_limit(self):
        assert locks.COLLECTION_LOCK_SECONDS > tasks.ADDING_TIME_LIMIT > tasks.ADDING_SOFT_LIMIT

    def test_task_options(self):
        task = tasks.add_to_collection
        assert (task.acks_late, task.reject_on_worker_lost) == (True, True)
        assert (task.soft_time_limit, task.time_limit) == (30 * 60, 35 * 60)

    def test_scan_lock_still_works(self):
        with tasks.scan_lock() as first, tasks.scan_lock() as second:
            assert (first, second) == (True, False)
        assert not tasks.is_scan_running()
