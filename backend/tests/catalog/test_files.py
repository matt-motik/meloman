import errno
from pathlib import Path

import pytest
from django.db import IntegrityError
from django.utils import timezone

from apps.catalog.files import album_layout, layout_problems, relayout_album
from apps.catalog.layout import LayoutError
from apps.catalog.models import Album, Track
from apps.core.models import ServiceSettings
from tests.factories import AlbumFactory, ArtistFactory, TrackFactory

pytestmark = pytest.mark.django_db

HELP = "The Beatles/1965 - Help!"


@pytest.fixture
def collection(tmp_path):
    service = ServiceSettings.load()
    service.collection_path = str(tmp_path)
    service.save()
    return tmp_path


@pytest.fixture
def album():
    return AlbumFactory.create(
        artist=ArtistFactory.create(name="The Beatles"), title="Help!", year=1965
    )


def add_tracks(album, *titles, disc=1):
    """Треки по порядку номеров; путь — как его строит фабрика."""
    return [
        TrackFactory.create(album=album, disc_number=disc, track_number=number, title=title)
        for number, title in enumerate(titles, start=1)
    ]


def touch(root, *paths):
    """Файлы с содержимым — их же путём: так видно, куда каждый переехал."""
    for path in paths:
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(path)


def add_two_disc_folders(album):
    """Диск 1 из одного трека и диск 2 из двух — каждый в своей подпапке."""
    return [
        TrackFactory.create(
            album=album,
            disc_number=disc,
            track_number=number,
            title=title,
            path=f"{album.path}/CD{disc}/{number:02} - {title}.flac",
        )
        for disc, number, title in ((1, 1, "A"), (2, 1, "B"), (2, 2, "C"))
    ]


def put_files(collection, album):
    touch(collection, *(track.path for track in album.tracks.all()))


def tree(root):
    return sorted(
        f"{path.relative_to(root).as_posix()}{'/' if path.is_dir() else ''}"
        for path in root.rglob("*")
    )


def set_template(template):
    service = ServiceSettings.load()
    service.folder_template = template
    service.save()


def fail_rename_on(mocker, number):
    """`Path.rename` падает на вызове с этим номером, остальные идут как обычно."""
    real = Path.rename
    calls = []

    def rename(self, target):
        calls.append(self)
        if len(calls) == number:
            raise OSError(errno.EACCES, "Permission denied", str(self))
        return real(self, target)

    mocker.patch.object(Path, "rename", rename)


class TestAlbumLayout:
    def test_default_template(self, album):
        add_tracks(album, "Help!", "The Night Before")

        layout = album_layout(album)

        assert str(layout.album_folder) == HELP
        assert [str(path) for path in layout.files] == [
            f"{HELP}/01 - Help!.flac",
            f"{HELP}/02 - The Night Before.flac",
        ]

    def test_edition_and_quality_go_into_the_folder_name(self, album):
        add_tracks(album, "Help!")
        album.edition = "Remaster 2009"
        album.quality = "FLAC 16-44"

        assert str(album_layout(album).album_folder) == (
            "The Beatles/1965 - Help! (Remaster 2009) [FLAC 16-44]"
        )

    def test_tracks_are_in_order_of_disc_and_number(self, album):
        TrackFactory.create(album=album, disc_number=2, track_number=1, title="C")
        TrackFactory.create(album=album, disc_number=1, track_number=2, title="B")
        TrackFactory.create(album=album, disc_number=1, track_number=1, title="A")

        files = [path.name for path in album_layout(album).files]

        assert files == ["01 - A.flac", "02 - B.flac", "01 - C.flac"]

    def test_extension_comes_from_the_track_file(self, album):
        track = TrackFactory.create(album=album, track_number=1, title="Help!")
        track.path = f"{album.path}/whatever.m4a"
        track.save()

        assert album_layout(album).files[0].name == "01 - Help!.m4a"

    def test_discs_go_to_folders_only_when_there_are_several(self, album):
        add_tracks(album, "A")
        assert album_layout(album).files[0].parent.name == "1965 - Help!"

        add_tracks(album, "B", disc=2)

        assert [str(path.relative_to(HELP)) for path in album_layout(album).files] == [
            "CD1/01 - A.flac",
            "CD2/01 - B.flac",
        ]

    def test_unsaved_album_values(self, album):
        add_tracks(album, "Help!")
        album.title = "Help"
        album.artist = ArtistFactory.create(name="Beatles")

        assert str(album_layout(album).album_folder) == "Beatles/1965 - Help"

    def test_given_tracks_replace_the_stored_ones(self, album):
        first, second = add_tracks(album, "A", "B")
        second.disc_number = 2
        second.track_number = 7

        layout = album_layout(album, [first, second])

        assert [str(path.relative_to(HELP)) for path in layout.files] == [
            "CD1/01 - A.flac",
            "CD2/07 - B.flac",
        ]

    def test_template_error_is_raised(self, album):
        set_template("{genre}/{album}/{track:02} - {title}")
        add_tracks(album, "Help!")

        with pytest.raises(LayoutError, match="genre"):
            album_layout(album)


class TestLayoutProblems:
    def test_free_folder(self, album, collection):
        add_tracks(album, "Help!")
        album.title = "Help"

        assert layout_problems(album) == []

    def test_unchanged_folder_is_not_occupied_by_the_album_itself(self, album, collection):
        add_tracks(album, "Help!")
        put_files(collection, album)

        assert layout_problems(album) == []

    def test_folder_exists_on_disk(self, album, collection):
        add_tracks(album, "Help!")
        touch(collection, "The Beatles/1965 - Help/stranger.txt")
        album.title = "Help"

        assert layout_problems(album) == ["Папка «The Beatles/1965 - Help» уже занята."]

    def test_folder_belongs_to_another_album(self, album, collection):
        add_tracks(album, "Help!")
        AlbumFactory.create(path="The Beatles/1965 - Help")
        album.title = "Help"

        assert layout_problems(album) == ["Папка «The Beatles/1965 - Help» уже занята."]

    def test_folder_of_a_trashed_album_is_free(self, album, collection):
        add_tracks(album, "Help!")
        AlbumFactory.create(path="The Beatles/1965 - Help", deleted_at=timezone.now())
        album.title = "Help"

        assert layout_problems(album) == []

    def test_template_error(self, album, collection):
        set_template("{genre}/{album}/{track:02} - {title}")
        add_tracks(album, "Help!")

        [problem] = layout_problems(album)

        assert "genre" in problem

    def test_given_tracks(self, album, collection):
        # Два трека с одним названием ложатся в один файл, если в шаблоне нет номера.
        set_template("{artist}/{album}/{title}")
        first, second = add_tracks(album, "A", "B")
        second.title = "a"

        [problem] = layout_problems(album, [first, second])

        assert "один файл" in problem


class TestRelayout:
    def test_folder_and_files_are_renamed(self, album, collection):
        add_tracks(album, "Help!", "Ticket")
        put_files(collection, album)
        touch(collection, f"{HELP}/cover.jpg", f"{HELP}/Scans/back.jpg")
        album.title = "Help"
        album.save()
        Track.objects.filter(track_number=2).update(title="Ticket to Ride")

        assert relayout_album(album) is True

        new = "The Beatles/1965 - Help"
        assert tree(collection) == [
            "The Beatles/",
            f"{new}/",
            f"{new}/01 - Help!.flac",
            f"{new}/02 - Ticket to Ride.flac",
            f"{new}/Scans/",
            f"{new}/Scans/back.jpg",
            f"{new}/cover.jpg",
        ]
        # Сканы и обложка уехали вместе с папкой, а файл трека — со своим содержимым.
        assert (collection / new / "Scans/back.jpg").read_text() == f"{HELP}/Scans/back.jpg"
        moved = collection / new / "02 - Ticket to Ride.flac"
        assert moved.read_text() == f"{HELP}/02 - Ticket.flac"
        assert album.path == new
        album.refresh_from_db()
        assert album.path == new
        assert [track.path for track in album.tracks.order_by("track_number")] == [
            f"{new}/01 - Help!.flac",
            f"{new}/02 - Ticket to Ride.flac",
        ]

    def test_artist_folder_goes_away_when_it_is_empty(self, album, collection):
        add_tracks(album, "Help!")
        put_files(collection, album)
        album.artist = ArtistFactory.create(name="Beatles")
        album.save()

        relayout_album(album)

        assert not (collection / "The Beatles").exists()
        assert (collection / "Beatles/1965 - Help!/01 - Help!.flac").is_file()

    def test_artist_folder_stays_while_it_has_other_albums(self, album, collection):
        add_tracks(album, "Help!")
        put_files(collection, album)
        touch(collection, "The Beatles/1966 - Revolver/01 - Taxman.flac")
        album.artist = ArtistFactory.create(name="Beatles")
        album.save()

        relayout_album(album)

        assert (collection / "The Beatles/1966 - Revolver/01 - Taxman.flac").is_file()

    def test_only_files_are_renamed_when_the_folder_stays(self, album, collection):
        add_tracks(album, "Help!")
        put_files(collection, album)
        Track.objects.update(title="Help")

        assert relayout_album(album) is True

        assert tree(collection) == ["The Beatles/", f"{HELP}/", f"{HELP}/01 - Help.flac"]
        assert album.path == HELP

    def test_nothing_changes_when_everything_is_in_place(self, album, collection):
        add_tracks(album, "Help!", "Ticket")
        put_files(collection, album)
        before = tree(collection)

        assert relayout_album(album) is False

        assert tree(collection) == before

    def test_disc_folders_appear(self, album, collection):
        _, second = add_tracks(album, "A", "B")
        put_files(collection, album)
        Track.objects.filter(pk=second.pk).update(disc_number=2, track_number=1)

        relayout_album(album)

        assert tree(collection) == [
            "The Beatles/",
            f"{HELP}/",
            f"{HELP}/CD1/",
            f"{HELP}/CD1/01 - A.flac",
            f"{HELP}/CD2/",
            f"{HELP}/CD2/01 - B.flac",
        ]
        assert (collection / HELP / "CD2/01 - B.flac").read_text() == f"{HELP}/02 - B.flac"

    def test_disc_folders_disappear(self, album, collection):
        _, second, third = add_two_disc_folders(album)
        put_files(collection, album)
        Track.objects.filter(pk=second.pk).update(disc_number=1, track_number=2)
        Track.objects.filter(pk=third.pk).update(disc_number=1, track_number=3)

        relayout_album(album)

        assert tree(collection) == [
            "The Beatles/",
            f"{HELP}/",
            f"{HELP}/01 - A.flac",
            f"{HELP}/02 - B.flac",
            f"{HELP}/03 - C.flac",
        ]

    def test_two_tracks_swap_numbers(self, album, collection):
        first, second = add_tracks(album, "A", "B")
        put_files(collection, album)
        # Место занято, пока один из двух не уйдёт на свободный номер.
        Track.objects.filter(pk=first.pk).update(track_number=99)
        Track.objects.filter(pk=second.pk).update(track_number=1)
        Track.objects.filter(pk=first.pk).update(track_number=2)

        relayout_album(album)

        assert tree(collection) == [
            "The Beatles/",
            f"{HELP}/",
            f"{HELP}/01 - B.flac",
            f"{HELP}/02 - A.flac",
        ]
        assert (collection / HELP / "02 - A.flac").read_text() == f"{HELP}/01 - A.flac"
        assert (collection / HELP / "01 - B.flac").read_text() == f"{HELP}/02 - B.flac"
        first.refresh_from_db()
        assert first.path == f"{HELP}/02 - A.flac"

    def test_a_failure_in_the_middle_puts_everything_back(self, album, collection, mocker):
        add_tracks(album, "A", "B")
        put_files(collection, album)
        touch(collection, f"{HELP}/cover.jpg")
        before = tree(collection)
        paths = [track.path for track in album.tracks.order_by("track_number")]
        album.title = "Help"
        album.save()
        Track.objects.filter(track_number=1).update(title="First")
        Track.objects.filter(track_number=2).update(title="Second")
        # Переименований пять: папка, два файла во временные имена и два в итоговые.
        fail_rename_on(mocker, 4)

        with pytest.raises(OSError, match="Permission denied"):
            relayout_album(album)

        assert tree(collection) == before
        assert album.path == HELP
        album.refresh_from_db()
        assert album.path == HELP
        assert [track.path for track in album.tracks.order_by("track_number")] == paths

    def test_removed_folders_come_back_when_the_database_fails(self, album, collection, mocker):
        # К моменту сбоя опустевшие подпапки дисков и папка исполнителя уже удалены.
        _, second, third = add_two_disc_folders(album)
        put_files(collection, album)
        Track.objects.filter(pk=second.pk).update(disc_number=1, track_number=2)
        Track.objects.filter(pk=third.pk).update(disc_number=1, track_number=3)
        album.artist = ArtistFactory.create(name="Beatles")
        album.save()
        before = tree(collection)
        mocker.patch.object(Album, "save", side_effect=IntegrityError("занято"))

        with pytest.raises(IntegrityError):
            relayout_album(album)

        assert tree(collection) == before
        second.refresh_from_db()
        assert second.path == f"{HELP}/CD2/01 - B.flac"

    def test_template_error_leaves_files_alone(self, album, collection):
        add_tracks(album, "Help!")
        put_files(collection, album)
        before = tree(collection)
        set_template("{genre}/{album}/{track:02} - {title}")

        with pytest.raises(LayoutError):
            relayout_album(album)

        assert tree(collection) == before
