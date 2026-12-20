import errno
import os
import shutil
import unicodedata
from collections import namedtuple
from pathlib import Path

import pytest

from apps.core import files
from apps.core.files import (
    NotEnoughSpaceError,
    check_free_space,
    free_name,
    is_service_name,
    move,
    remove_empty_parents,
    replace_unsafe,
    safe_name,
    tree_size,
)

GIB = 1024**3
DiskUsage = namedtuple("DiskUsage", "total used free")


def touch(root: Path, *paths: str, content: bytes = b"x") -> None:
    for path in paths:
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content)


@pytest.fixture
def other_volume(mocker):
    """Переименование не удаётся, как будто назначение на другом томе."""
    return mocker.patch.object(Path, "rename", side_effect=OSError(errno.EXDEV, "cross-device"))


class TestMove:
    def test_file_renamed(self, tmp_path):
        touch(tmp_path, "a.flac", content=b"audio")

        move(tmp_path / "a.flac", tmp_path / "b.flac")

        assert not (tmp_path / "a.flac").exists()
        assert (tmp_path / "b.flac").read_bytes() == b"audio"

    def test_directory_renamed(self, tmp_path):
        touch(tmp_path, "Help!/01.flac", "Help!/Scans/front.jpg")

        move(tmp_path / "Help!", tmp_path / "Moved")

        assert not (tmp_path / "Help!").exists()
        assert (tmp_path / "Moved/01.flac").exists()
        assert (tmp_path / "Moved/Scans/front.jpg").exists()

    def test_file_copied_to_other_volume(self, tmp_path, other_volume):
        touch(tmp_path, "a.flac", content=b"audio")

        move(tmp_path / "a.flac", tmp_path / "b.flac")

        assert (tmp_path / "b.flac").read_bytes() == b"audio"
        assert not (tmp_path / "a.flac").exists()

    def test_directory_copied_to_other_volume(self, tmp_path, other_volume):
        touch(tmp_path, "Help!/01.flac", "Help!/Scans/front.jpg", content=b"audio")

        move(tmp_path / "Help!", tmp_path / "Moved")

        assert (tmp_path / "Moved/01.flac").read_bytes() == b"audio"
        assert (tmp_path / "Moved/Scans/front.jpg").read_bytes() == b"audio"
        assert not (tmp_path / "Help!").exists()

    def test_copy_keeps_modification_time(self, tmp_path, other_volume):
        touch(tmp_path, "a.flac")
        os.utime(tmp_path / "a.flac", ns=(10**18, 10**18))

        move(tmp_path / "a.flac", tmp_path / "b.flac")

        assert (tmp_path / "b.flac").stat().st_mtime_ns == 10**18

    def test_other_error_not_copied(self, tmp_path, mocker):
        touch(tmp_path, "Help!/01.flac")
        mocker.patch.object(Path, "rename", side_effect=PermissionError(errno.EACCES, "denied"))
        copytree = mocker.patch.object(shutil, "copytree")
        copy2 = mocker.patch.object(shutil, "copy2")

        with pytest.raises(PermissionError):
            move(tmp_path / "Help!", tmp_path / "Moved")

        copytree.assert_not_called()
        copy2.assert_not_called()
        assert (tmp_path / "Help!/01.flac").exists()
        assert not (tmp_path / "Moved").exists()

    def test_directory_copy_mismatch_removes_partial(self, tmp_path, other_volume, mocker):
        touch(tmp_path, "Help!/01.flac", "Help!/02.flac")
        real_copytree = shutil.copytree

        def lossy_copytree(source, destination):
            # Копия «закончилась», но одного файла в ней нет.
            real_copytree(source, destination, ignore=shutil.ignore_patterns("02.flac"))

        mocker.patch.object(shutil, "copytree", side_effect=lossy_copytree)

        with pytest.raises(OSError, match="не совпадает с оригиналом"):
            move(tmp_path / "Help!", tmp_path / "Moved")

        assert not (tmp_path / "Moved").exists()
        assert (tmp_path / "Help!/01.flac").exists()
        assert (tmp_path / "Help!/02.flac").exists()

    def test_file_copy_mismatch_removes_partial(self, tmp_path, other_volume, mocker):
        touch(tmp_path, "a.flac", content=b"audio")

        def truncated_copy(source, destination):
            Path(destination).write_bytes(Path(source).read_bytes()[:2])

        mocker.patch.object(shutil, "copy2", side_effect=truncated_copy)

        with pytest.raises(OSError, match="байт 2 из 5") as error:
            move(tmp_path / "a.flac", tmp_path / "b.flac")

        assert "Оригинал оставлен на месте" in str(error.value)
        assert not (tmp_path / "b.flac").exists()
        assert (tmp_path / "a.flac").read_bytes() == b"audio"

    def test_copy_interrupted_removes_partial(self, tmp_path, other_volume, mocker):
        touch(tmp_path, "Help!/01.flac")

        def disk_full(source, destination):
            touch(Path(destination), "01.flac")
            raise OSError(errno.ENOSPC, "No space left on device")

        mocker.patch.object(shutil, "copytree", side_effect=disk_full)

        with pytest.raises(OSError, match="No space left") as error:
            move(tmp_path / "Help!", tmp_path / "Moved")

        assert error.value.errno == errno.ENOSPC
        assert not (tmp_path / "Moved").exists()
        assert (tmp_path / "Help!/01.flac").exists()

    def test_copy_failed_before_start_leaves_nothing(self, tmp_path, other_volume, mocker):
        touch(tmp_path, "a.flac")
        mocker.patch.object(shutil, "copy2", side_effect=PermissionError(errno.EACCES, "denied"))

        with pytest.raises(PermissionError):
            move(tmp_path / "a.flac", tmp_path / "b.flac")

        assert not (tmp_path / "b.flac").exists()
        assert (tmp_path / "a.flac").exists()

    def test_taken_destination_not_touched(self, tmp_path, other_volume):
        touch(tmp_path, "Help!/01.flac")
        touch(tmp_path, "Moved/old.flac")

        with pytest.raises(FileExistsError):
            move(tmp_path / "Help!", tmp_path / "Moved")

        assert (tmp_path / "Moved/old.flac").exists()
        assert (tmp_path / "Help!/01.flac").exists()

    def test_taken_file_not_overwritten_on_same_volume(self, tmp_path):
        touch(tmp_path, "a.flac", content=b"new")
        touch(tmp_path, "b.flac", content=b"old")

        with pytest.raises(FileExistsError):
            move(tmp_path / "a.flac", tmp_path / "b.flac")

        assert (tmp_path / "a.flac").read_bytes() == b"new"
        assert (tmp_path / "b.flac").read_bytes() == b"old"

    def test_empty_folder_not_replaced_on_same_volume(self, tmp_path):
        touch(tmp_path, "Help!/01.flac")
        (tmp_path / "Moved").mkdir()

        with pytest.raises(FileExistsError):
            move(tmp_path / "Help!", tmp_path / "Moved")

        assert (tmp_path / "Help!/01.flac").exists()
        assert not any((tmp_path / "Moved").iterdir())


class TestFreeName:
    STAMP = "2026-12-18 10-00-00"

    def test_free_name_unchanged(self, tmp_path):
        assert free_name(tmp_path / "Help!", self.STAMP) == tmp_path / "Help!"

    def test_taken_name_gets_stamp(self, tmp_path):
        touch(tmp_path, "Help!/01.flac")

        assert free_name(tmp_path / "Help!", self.STAMP) == tmp_path / f"Help! ({self.STAMP})"

    def test_taken_twice_gets_number(self, tmp_path):
        touch(tmp_path, "Help!/a.flac", f"Help! ({self.STAMP})/b.flac")

        assert free_name(tmp_path / "Help!", self.STAMP) == tmp_path / f"Help! ({self.STAMP}) 2"

    def test_number_grows_until_free(self, tmp_path):
        touch(
            tmp_path,
            "Help!/a.flac",
            f"Help! ({self.STAMP})/b.flac",
            f"Help! ({self.STAMP}) 2/c.flac",
        )

        assert free_name(tmp_path / "Help!", self.STAMP) == tmp_path / f"Help! ({self.STAMP}) 3"

    def test_stamp_not_added_twice(self, tmp_path):
        touch(tmp_path, f"Incoming ({self.STAMP})/a.flac")

        result = free_name(tmp_path / f"Incoming ({self.STAMP})", self.STAMP)

        assert result == tmp_path / f"Incoming ({self.STAMP}) 2"


class TestRemoveEmptyParents:
    def test_empty_chain_removed(self, tmp_path):
        root = tmp_path / "incoming"
        (root / "Beatles/1965").mkdir(parents=True)

        remove_empty_parents(root / "Beatles/1965/Help!", root)

        assert root.exists()
        assert not (root / "Beatles").exists()

    def test_root_itself_kept(self, tmp_path):
        root = tmp_path / "incoming"
        root.mkdir()

        remove_empty_parents(root / "Help!", root)

        assert root.exists()

    def test_stops_at_folder_with_other_content(self, tmp_path):
        root = tmp_path / "incoming"
        touch(root, "Beatles/Abbey Road/01.flac")
        (root / "Beatles/1965").mkdir()

        remove_empty_parents(root / "Beatles/1965/Help!", root)

        assert not (root / "Beatles/1965").exists()
        assert (root / "Beatles/Abbey Road/01.flac").exists()

    @pytest.mark.parametrize("service", ["@eaDir/Help!/INFO", ".DS_Store", "Thumbs.db"])
    def test_service_entries_count_as_empty(self, tmp_path, service):
        root = tmp_path / "incoming"
        touch(root, f"Beatles/{service}")

        remove_empty_parents(root / "Beatles/Help!", root)

        assert root.exists()
        assert not (root / "Beatles").exists()

    def test_path_outside_root_not_touched(self, tmp_path):
        root = tmp_path / "incoming"
        root.mkdir()
        (tmp_path / "elsewhere").mkdir()

        remove_empty_parents(tmp_path / "elsewhere/Help!", root)

        assert (tmp_path / "elsewhere").exists()


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("@eaDir", True),
        ("@EADIR", True),
        ("#recycle", True),
        ("Thumbs.db", True),
        ("desktop.ini", True),
        (".DS_Store", True),
        ("01 - Yesterday.flac", False),
        ("Help!", False),
    ],
)
def test_is_service_name(name, expected):
    assert is_service_name(name) is expected


class TestReplaceUnsafe:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("AC/DC", "AC_DC"),
            ("a\\b:c", "a_b_c"),
            # Края не трогаются: это лишь часть будущего имени.
            ("Vol. ", "Vol. "),
            ("...", "..."),
            ("", ""),
        ],
    )
    def test_replacements(self, text, expected):
        assert replace_unsafe(text) == expected

    def test_normalized_to_nfc(self):
        assert replace_unsafe(unicodedata.normalize("NFD", "Café")) == "Café"


class TestSafeName:
    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("Abbey Road", "Abbey Road"),
            ("01 - Здравствуй, мир.flac", "01 - Здравствуй, мир.flac"),
            ("AC/DC", "AC_DC"),
            ("Chopin: Complete Edition", "Chopin_ Complete Edition"),
            ("Track?", "Track_"),
            ('a\\b*c"d<e>f|g', "a_b_c_d_e_f_g"),
            ("a\tb\x00c\x7fd\x85e", "a_b_c_d_e"),
            ("Wait...", "Wait"),
            ("Help! ", "Help!"),
            (".hidden", "hidden"),
            ("  Name  ", "Name"),
            (" . Name . ", "Name"),
            ("Dr. Dre", "Dr. Dre"),
            ("", "_"),
            ("   ", "_"),
            ("..", "_"),
            ("...", "_"),
        ],
    )
    def test_replacements(self, name, expected):
        assert safe_name(name) == expected

    @pytest.mark.parametrize("name", ["Café Müller", "Чайковский — Щелкунчик"])
    def test_normalized_to_nfc(self, name):
        decomposed = unicodedata.normalize("NFD", name)
        assert decomposed != name

        assert safe_name(decomposed) == name

    def test_long_title_cut_keeping_extension(self):
        title = "ж" * 200

        result = safe_name(f"{title}.flac")

        assert result.endswith(".flac")
        assert len(result.encode()) == 255
        assert title.startswith(result.removesuffix(".flac"))

    def test_cut_does_not_leave_space_before_extension(self):
        # Байт 250 приходится на пробел между словами: пробел перед `.flac` не остаётся.
        result = safe_name(f"{'Я ' * 100}.flac")

        assert len(result.encode()) <= 255
        assert result.endswith("Я.flac")

    def test_long_name_without_extension_cut(self):
        result = safe_name("Симфония " * 60)

        assert len(result.encode()) <= 255
        assert result.endswith("Симфония")

    def test_dot_inside_title_is_not_an_extension(self):
        result = safe_name("Dr. " + "я" * 200)

        assert len(result.encode()) <= 255
        assert result.startswith("Dr. яяя")

    def test_cut_never_splits_a_character(self):
        assert safe_name("ёёёёёё", max_bytes=5) == "ёё"

    def test_dots_left_by_the_cut_are_stripped(self):
        assert safe_name("abc.def.flac", max_bytes=9) == "abc.flac"

    def test_custom_limit(self):
        assert safe_name("abcdef.flac", max_bytes=8) == "abc.flac"

    def test_name_within_limit_unchanged(self):
        assert safe_name("abcdef.flac", max_bytes=11) == "abcdef.flac"


class TestTreeSize:
    def test_file(self, tmp_path):
        touch(tmp_path, "a.flac", content=b"12345")

        assert tree_size(tmp_path / "a.flac") == 5

    def test_directory_with_subfolders(self, tmp_path):
        touch(tmp_path, "Help!/01.flac", content=b"12345")
        touch(tmp_path, "Help!/Scans/front.jpg", content=b"123")
        touch(tmp_path, "Other/01.flac", content=b"1234567")

        assert tree_size(tmp_path / "Help!") == 8

    def test_empty_directory(self, tmp_path):
        (tmp_path / "Help!").mkdir()

        assert tree_size(tmp_path / "Help!") == 0


class TestCheckFreeSpace:
    @pytest.fixture
    def disk(self, mocker):
        def set_free(free):
            return mocker.patch.object(
                files.shutil, "disk_usage", return_value=DiskUsage(100 * GIB, 0, free)
            )

        return set_free

    def test_enough_space(self, tmp_path, disk):
        disk(12 * GIB)

        check_free_space(tmp_path, 10 * GIB)

    def test_exact_reserve_is_enough(self, tmp_path, disk):
        disk(11 * GIB)

        check_free_space(tmp_path, 10 * GIB)

    def test_reserve_is_required(self, tmp_path, disk):
        disk(10 * GIB)

        with pytest.raises(NotEnoughSpaceError):
            check_free_space(tmp_path, 10 * GIB)

    def test_message_shows_needed_and_free(self, tmp_path, disk):
        disk(10 * GIB + GIB // 2)

        with pytest.raises(NotEnoughSpaceError) as error:
            check_free_space(tmp_path, 10 * GIB)

        assert (
            str(error.value) == "Не хватает места: нужно 11,0 ГБ с запасом 10 %, свободно 10,5 ГБ."
        )

    def test_error_is_oserror(self):
        assert issubclass(NotEnoughSpaceError, OSError)

    def test_nothing_needed(self, tmp_path, disk):
        disk(0)

        check_free_space(tmp_path, 0)

    def test_missing_path_checked_by_nearest_parent(self, tmp_path, disk):
        usage = disk(GIB)

        check_free_space(tmp_path / "Beatles/Help!", 0)

        usage.assert_called_once_with(tmp_path)

    def test_real_disk(self, tmp_path):
        check_free_space(tmp_path / "new", 1)

        with pytest.raises(NotEnoughSpaceError):
            check_free_space(tmp_path, 1 << 70)
