import pytest
from mutagen.id3 import Encoding

from apps.audio import encoding
from apps.audio.encoding import decode_bytes, detect_mojibake, fix
from apps.audio.tags import read_audio
from tests.audio_files import make_dsf, make_flac


def broken(text: str, real_encoding: str = "cp1251") -> str:
    """Строка такой, какой её видит программа, читающая байты как Latin-1."""
    return text.encode(real_encoding).decode("latin-1")


ARIA = ["АРИЯ", "Через все времена", "Город", "Блики солнца на воде"]


class TestDetect:
    @pytest.mark.parametrize("real_encoding", ["cp1251", "koi8_r", "cp866"])
    def test_russian_album(self, real_encoding):
        strings = [broken(s, real_encoding) for s in ARIA]

        found = detect_mojibake(strings)

        assert found is not None
        assert found == real_encoding
        assert [fix(s, found) for s in strings] == ARIA

    def test_text_read_twice_as_utf8(self):
        strings = [broken("Гражданская оборона", "utf-8"), broken("Dvořák", "utf-8")]

        found = detect_mojibake(strings)

        assert found == "utf_8"
        assert [fix(s, found) for s in strings] == ["Гражданская оборона", "Dvořák"]

    def test_short_string_fixed_with_rest_of_album(self):
        strings = [broken("Шей"), broken("Люцифераза"), broken("Кракатук"), broken("Поверь")]

        found = detect_mojibake(strings)

        assert found is not None
        assert fix(broken("Шей"), found) == "Шей"

    @pytest.mark.parametrize(
        "strings",
        [
            ["Queen", "A Kind Of Magic"],
            ["Ария", "Через все времена"],
            ["Händel", "Préludes", "Café del Mar"],
            ["Dvořák • Symphony No. 9 – Fricsay"],
            [],
        ],
    )
    def test_nothing_to_fix(self, strings):
        assert detect_mojibake(strings) is None

    def test_western_text_does_not_hide_broken_one(self):
        strings = ["Händel", *(broken(s) for s in ARIA)]

        found = detect_mojibake(strings)

        assert found == "cp1251"
        assert fix("Händel", found) == "Händel"

    def test_encoding_that_fixes_nothing_rejected(self, mocker):
        best = mocker.Mock(encoding="utf_8")
        mocker.patch.object(encoding, "from_bytes").return_value.best.return_value = best

        assert detect_mojibake([broken("Ария")]) is None

    def test_no_guess_at_all(self, mocker):
        mocker.patch.object(encoding, "from_bytes").return_value.best.return_value = None

        assert detect_mojibake([broken("Ария")]) is None


class TestFix:
    def test_correct_text_untouched(self):
        assert fix("Händel", "cp1251") == "Händel"
        assert fix("Ария", "cp1251") == "Ария"

    def test_undecodable_untouched(self):
        assert fix("Ã(", "utf_8") == "Ã("

    def test_control_characters_rejected(self):
        # Управляющие символы после исправления — значит, кодировка не та.
        assert fix("Â\x80", "utf_8") == "Â\x80"
        assert fix("A\x01é", "cp1251") == "A\x01é"


class TestDecodeBytes:
    @pytest.mark.parametrize(
        ("data", "expected_encoding"),
        [
            ('TITLE "Ария"'.encode("utf-8-sig"), "utf-8"),
            ('TITLE "Ария"'.encode("utf-16"), "utf-16"),
            ('TITLE "Ария"'.encode(), "utf-8"),
            (b'TITLE "Help!"', "utf-8"),
        ],
    )
    def test_unicode(self, data, expected_encoding):
        text, found = decode_bytes(data)

        assert found == expected_encoding
        assert "Ария" in text or "Help!" in text

    @pytest.mark.parametrize("real_encoding", ["cp1251", "cp866", "koi8_r"])
    def test_russian_cue(self, real_encoding):
        cue = "\r\n".join(
            ['PERFORMER "Мельница"', 'TITLE "Люцифераза"', "  TRACK 01 AUDIO", '    TITLE "Шей"']
        )

        text, found = decode_bytes(cue.encode(real_encoding))

        assert found == real_encoding
        assert text == cue

    def test_falls_back_to_cp1251(self, mocker):
        mocker.patch.object(encoding, "from_bytes").return_value.best.return_value = None

        assert decode_bytes("Ария".encode("cp1251")) == ("Ария", "cp1251")


class TestBrokenTagsInFiles:
    def test_id3_latin1_with_cp1251_bytes(self, tmp_path):
        path = make_dsf(
            tmp_path / "01.dsf",
            {"TPE1": broken("Хелависа"), "TALB": broken("Люцифераза"), "TIT2": broken("Шей")},
            encoding=Encoding.LATIN1,
        )
        tags = read_audio(path).tags
        strings = [value for values in tags.values() for value in values]

        found = detect_mojibake(strings)

        assert tags["artist"] == ["Õåëàâèñà"]
        assert found == "cp1251"
        assert fix(tags["title"][0], found) == "Шей"

    def test_vorbis_with_broken_strings(self, tmp_path):
        path = make_flac(tmp_path / "CDImage.flac", {"ARTIST": broken("АРИЯ"), "DATE": "2014"})
        tags = read_audio(path).tags

        found = detect_mojibake([tags["artist"][0], tags["date"][0]])

        assert found is not None
        assert fix(tags["artist"][0], found) == "АРИЯ"
