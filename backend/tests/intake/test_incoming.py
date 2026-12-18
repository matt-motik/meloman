import os
from pathlib import Path

import pytest

from apps.intake.incoming import walk
from apps.intake.issues import IssueCode, IssueLevel


def touch(root: Path, *paths: str, content: bytes = b"x") -> None:
    for path in paths:
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content)


def albums_of(root: Path):
    albums, problems = walk(root)
    assert problems == []
    return {album.path: album for album in albums}


def codes(album) -> list[str]:
    return [issue["code"] for issue in album.issues]


class TestStructures:
    def test_album_folder(self, tmp_path):
        touch(tmp_path, "Beatles - Help!/01.flac", "Beatles - Help!/02.flac")

        album = albums_of(tmp_path)["Beatles - Help!"]

        assert album.audio == ["Beatles - Help!/01.flac", "Beatles - Help!/02.flac"]
        assert album.source == "Beatles - Help!"
        assert album.folders == ["Beatles - Help!"]
        assert album.issues == []

    def test_image_with_cue(self, tmp_path):
        touch(tmp_path, "Help!/Help!.flac", "Help!/Help!.cue", "Help!/cover.jpg")

        album = albums_of(tmp_path)["Help!"]

        assert album.audio == ["Help!/Help!.flac"]
        assert len(album.files) == 3

    def test_discography_gives_album_per_folder(self, tmp_path):
        touch(
            tmp_path,
            "Beatles Discography/1965 - Help!/01.flac",
            "Beatles Discography/1969 - Abbey Road/01.flac",
        )

        albums = albums_of(tmp_path)

        assert set(albums) == {
            "Beatles Discography/1965 - Help!",
            "Beatles Discography/1969 - Abbey Road",
        }
        assert {a.source for a in albums.values()} == {"Beatles Discography"}

    def test_deep_container(self, tmp_path):
        touch(tmp_path, "Beatles/Albums/1965 - Help!/01.flac")

        assert list(albums_of(tmp_path)) == ["Beatles/Albums/1965 - Help!"]

    def test_disc_subfolders_are_one_album(self, tmp_path):
        touch(
            tmp_path,
            "White Album/CD1/01.flac",
            "White Album/Disc 2/01.flac",
            "White Album/Диск 3/01.flac",
        )

        album = albums_of(tmp_path)["White Album"]

        assert album.discs == {
            "White Album/CD1": 1,
            "White Album/Disc 2": 2,
            "White Album/Диск 3": 3,
        }
        assert len(album.audio) == 3

    def test_service_subfolder_belongs_to_album(self, tmp_path):
        touch(
            tmp_path,
            "Help!/01.flac",
            "Help!/Scans/front.jpg",
            "Help!/Scans/Booklet/page1.jpg",
            "Help!/Covers/back.png",
        )

        albums = albums_of(tmp_path)

        assert list(albums) == ["Help!"]
        files = [f.path for f in albums["Help!"].files]
        assert "Help!/Scans/Booklet/page1.jpg" in files

    def test_subfolder_with_audio_is_separate_album(self, tmp_path):
        touch(tmp_path, "Help!/01.flac", "Help!/Bonus/01.flac")

        assert set(albums_of(tmp_path)) == {"Help!", "Help!/Bonus"}

    def test_loose_tracks_in_root_are_error(self, tmp_path):
        touch(tmp_path, "01 - Yesterday.flac", "Help!/01.flac")

        albums = albums_of(tmp_path)

        assert albums[""].audio == ["01 - Yesterday.flac"]
        assert albums[""].issues[0]["code"] == IssueCode.LOOSE_TRACKS
        assert albums[""].issues[0]["level"] == IssueLevel.ERROR
        assert albums[""].source == ""

    def test_folder_without_audio_is_not_album(self, tmp_path):
        touch(tmp_path, "Scans/front.jpg")

        assert albums_of(tmp_path) == {}


class TestSiblingDiscs:
    def test_glued_into_one_album(self, tmp_path):
        touch(
            tmp_path,
            "Blackmore's Night/Past Times CD2/01.flac",
            "Blackmore's Night/Past Times CD1/01.flac",
            "Blackmore's Night/Past Times CD1/02.flac",
        )

        albums = albums_of(tmp_path)

        assert list(albums) == ["Blackmore's Night/Past Times CD1"]
        album = albums["Blackmore's Night/Past Times CD1"]
        assert album.folders == [
            "Blackmore's Night/Past Times CD1",
            "Blackmore's Night/Past Times CD2",
        ]
        assert album.discs == {
            "Blackmore's Night/Past Times CD1": 1,
            "Blackmore's Night/Past Times CD2": 2,
        }
        assert len(album.audio) == 3

    @pytest.mark.parametrize("names", [("X cd 1", "X Cd 2"), ("X (Disc 1)", "X (Disc 2)")])
    def test_tail_spelling_variants(self, tmp_path, names):
        touch(tmp_path, *(f"{name}/01.flac" for name in names))

        assert len(albums_of(tmp_path)) == 1

    def test_different_albums_not_glued(self, tmp_path):
        touch(tmp_path, "Help! CD1/01.flac", "Abbey Road CD2/01.flac")

        assert len(albums_of(tmp_path)) == 2

    def test_single_disc_warning(self, tmp_path):
        touch(tmp_path, "Chopin/1991 - Ballades Cd1/01.flac")

        album = albums_of(tmp_path)["Chopin/1991 - Ballades Cd1"]

        assert codes(album) == [IssueCode.SINGLE_DISC]
        assert album.issues[0]["level"] == IssueLevel.WARNING


class TestSkipped:
    def test_service_files_ignored(self, tmp_path):
        touch(
            tmp_path,
            "Help!/01.flac",
            "Help!/@eaDir/01.flac/SYNOINDEX_MEDIA_INFO",
            "Help!/.hidden.flac",
            "Help!/Thumbs.db",
            "@eaDir/x.flac",
            "#recycle/old/01.flac",
        )

        albums = albums_of(tmp_path)

        assert list(albums) == ["Help!"]
        assert [f.path for f in albums["Help!"].files] == ["Help!/01.flac"]

    def test_symlinks_not_followed(self, tmp_path):
        outside = tmp_path / "outside"
        touch(outside, "Secret/01.flac")
        incoming = tmp_path / "incoming"
        incoming.mkdir()
        (incoming / "Link").symlink_to(outside / "Secret")
        (incoming / "link.flac").symlink_to(outside / "Secret/01.flac")

        assert albums_of(incoming) == {}


class TestFiles:
    def test_unsupported_only_is_error(self, tmp_path):
        touch(tmp_path, "Help!/01.wma", "Help!/02.wma")

        album = albums_of(tmp_path)["Help!"]

        assert album.audio == []
        assert album.issues[0]["code"] == IssueCode.UNSUPPORTED_FORMAT
        assert "WMA" in album.issues[0]["message"]

    def test_unsupported_next_to_supported_is_warning(self, tmp_path):
        touch(tmp_path, "Help!/01.flac", "Help!/01.wma")

        album = albums_of(tmp_path)["Help!"]

        assert album.audio == ["Help!/01.flac"]
        assert codes(album) == [IssueCode.UNSUPPORTED_FILES]

    @pytest.mark.parametrize(
        "name", ["01.flac", "01.m4a", "01.mp3", "01.ogg", "01.opus", "01.wav", "01.AIFF"]
    )
    def test_supported_formats(self, tmp_path, name):
        touch(tmp_path, f"Help!/{name}")

        assert albums_of(tmp_path)["Help!"].audio == [f"Help!/{name}"]

    def test_archive_warning(self, tmp_path):
        touch(tmp_path, "Help!/01.flac", "Help!/scans.zip")

        assert codes(albums_of(tmp_path)["Help!"]) == [IssueCode.ARCHIVE]

    def test_partial_download(self, tmp_path):
        touch(tmp_path, "Help!/01.flac", "Help!/02.flac.part")

        assert albums_of(tmp_path)["Help!"].has_partial


class TestFingerprint:
    def test_same_content_same_fingerprint(self, tmp_path):
        touch(tmp_path, "Help!/01.flac", "Help!/02.flac")

        assert albums_of(tmp_path)["Help!"].fingerprint == albums_of(tmp_path)["Help!"].fingerprint

    def test_changes_when_file_changes(self, tmp_path):
        touch(tmp_path, "Help!/01.flac")
        before = albums_of(tmp_path)["Help!"].fingerprint

        touch(tmp_path, "Help!/01.flac", content=b"longer")

        assert albums_of(tmp_path)["Help!"].fingerprint != before

    def test_ignores_service_files(self, tmp_path):
        touch(tmp_path, "Help!/01.flac")
        before = albums_of(tmp_path)["Help!"].fingerprint

        touch(tmp_path, "Help!/@eaDir/01.flac/SYNOINDEX_MEDIA_INFO")

        assert albums_of(tmp_path)["Help!"].fingerprint == before

    def test_changed_at_from_newest_file(self, tmp_path):
        touch(tmp_path, "Help!/01.flac")

        assert albums_of(tmp_path)["Help!"].changed_at > 0


class TestProblems:
    def test_unreadable_folder_reported(self, tmp_path):
        touch(tmp_path, "Locked/Help!/01.flac", "Open/01.flac")
        (tmp_path / "Locked").chmod(0)
        try:
            albums, problems = walk(tmp_path)
        finally:
            (tmp_path / "Locked").chmod(0o755)

        assert [a.path for a in albums] == ["Open"]
        assert [p.path for p in problems] == ["Locked"]

    def test_file_vanished_during_walk_reported(self, tmp_path, mocker):
        # Файл удалили между чтением списка папки и запросом его размера.
        touch(tmp_path, "Help!/01.flac", "Help!/02.flac")
        real_scandir = os.scandir

        def scandir(path):
            entries = list(real_scandir(path))
            for entry in entries:
                if entry.name == "02.flac":
                    Path(entry.path).unlink()
            return entries

        mocker.patch("apps.intake.incoming.os.scandir", scandir)

        albums, problems = walk(tmp_path)

        assert albums[0].audio == ["Help!/01.flac"]
        assert [p.path for p in problems] == ["Help!/02.flac"]

    def test_name_not_in_utf8_reported(self, tmp_path):
        album = tmp_path / "Help!"
        album.mkdir()
        touch(tmp_path, "Help!/01.flac")
        name = os.fsencode(album) + b"/\xcf\xe5\xf1\xed\xff.flac"  # «Песня» в cp1251
        os.close(os.open(name, os.O_CREAT | os.O_WRONLY))

        albums, problems = walk(tmp_path)

        assert [a.audio for a in albums] == [["Help!/01.flac"]]
        assert len(problems) == 1
        assert problems[0].path.startswith("Help!/")
        assert "UTF-8" in problems[0].message
