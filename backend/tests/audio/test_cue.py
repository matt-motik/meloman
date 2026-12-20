import pytest

from apps.audio.cue import (
    CueError,
    CueMatch,
    choose_cue,
    frames_to_ms,
    frames_to_samples,
    match_files,
    parse_cue,
    read_cue,
    to_frames,
    to_ms,
    track_spans,
)

# Так CUE записывает Exact Audio Copy: CRLF, служебные REM, флаги.
EAC = (
    "REM GENRE Classical\r\n"
    "REM DATE 2008\r\n"
    "REM DISCID 700B1C0A\r\n"
    'REM COMMENT "ExactAudioCopy v1.0b1"\r\n'
    'PERFORMER "Claudio Abbado"\r\n'
    'TITLE "Brandenburg Concertos CD1"\r\n'
    'FILE "Brandenburg Concertos CD1.wav" WAVE\r\n'
    "  TRACK 01 AUDIO\r\n"
    '    TITLE "Concerto No.1: I. Allegro"\r\n'
    "    FLAGS DCP\r\n"
    "    INDEX 01 00:00:00\r\n"
    "  TRACK 02 AUDIO\r\n"
    '    TITLE "II. Adagio"\r\n'
    '    PERFORMER "Giuliano Carmignola"\r\n'
    "    INDEX 01 03:47:51\r\n"
    "  TRACK 03 AUDIO\r\n"
    '    TITLE "III. Allegro"\r\n'
    "    INDEX 00 06:45:00\r\n"
    "    INDEX 01 06:49:54\r\n"
)

MULTI_FILE = """
PERFORMER "Queen"
TITLE "A Kind Of Magic"
FILE "01 - One Vision.wav" WAVE
  TRACK 01 AUDIO
    TITLE "One Vision"
    INDEX 01 00:00:00
FILE "02 - A Kind Of Magic.wav" WAVE
  TRACK 02 AUDIO
    TITLE "A Kind Of Magic"
    INDEX 01 00:00:00
"""


def cue_with(*track_lines: str, header: str = 'FILE "a.flac" WAVE') -> str:
    return "\n".join([header, *track_lines])


class TestParse:
    def test_eac_sheet(self):
        sheet = parse_cue(EAC)

        assert (sheet.performer, sheet.title) == ("Claudio Abbado", "Brandenburg Concertos CD1")
        assert (sheet.date, sheet.genre) == ("2008", "Classical")
        assert [f.name for f in sheet.files] == ["Brandenburg Concertos CD1.wav"]
        assert [t.number for t in sheet.tracks] == [1, 2, 3]
        assert sheet.tracks[0].title == "Concerto No.1: I. Allegro"
        assert sheet.tracks[1].performer == "Giuliano Carmignola"

    def test_frames_to_milliseconds(self):
        sheet = parse_cue(EAC)

        assert [t.start_ms for t in sheet.tracks] == [0, 227_680, 409_720]
        assert to_ms(3, 47, 51) == 227_680

    def test_pregap(self):
        track = parse_cue(EAC).tracks[2]

        assert track.pregap_ms == 405_000
        assert track.start_ms == 409_720

    def test_frames(self):
        sheet = parse_cue(
            cue_with(
                "TRACK 01 AUDIO",
                "INDEX 01 00:00:01",
                "TRACK 02 AUDIO",
                "INDEX 00 01:00:00",
                "INDEX 01 01:02:03",
            )
        )

        assert [t.start_frame for t in sheet.tracks] == [1, 4653]
        assert [t.pregap_frame for t in sheet.tracks] == [None, 4500]

    def test_frames_are_the_only_source_of_milliseconds(self):
        sheet = parse_cue(EAC)

        assert [t.start_frame for t in sheet.tracks] == [0, 17_076, 30_729]
        assert [t.start_ms for t in sheet.tracks] == [frames_to_ms(f) for f in (0, 17_076, 30_729)]

    def test_no_index_no_position(self):
        track = parse_cue(cue_with("TRACK 01 AUDIO", 'TITLE "x"')).tracks[0]

        assert (track.start_frame, track.start_ms) == (None, None)
        assert (track.pregap_frame, track.pregap_ms) == (None, None)

    def test_time_in_frames(self):
        assert to_frames(0, 0, 1) == 1
        assert to_frames(1, 2, 3) == 4653
        assert to_frames(3, 47, 51) == 17_076

    def test_ms_of_a_frame(self):
        assert [frames_to_ms(f) for f in (0, 1, 2, 3, 75)] == [0, 13, 27, 40, 1000]

    def test_samples_of_a_frame(self):
        assert frames_to_samples(1, 44_100) == 588
        assert frames_to_samples(75, 44_100) == 44_100
        assert frames_to_samples(1, 96_000) == 1280
        # 1 кадр — не 13 мс = 573 сэмпла: так границу сдвинуло бы округление.
        assert round(13 * 44_100 / 1000) == 573

    def test_samples_of_a_frame_at_odd_rate(self):
        # 32 кГц на 75 нацело не делится: целая часть, и границы соседних треков совпадают.
        assert frames_to_samples(1, 32_000) == 426
        assert frames_to_samples(1001, 32_000) == 427_093

    def test_bom_and_album_fields(self):
        text = "﻿" + cue_with(
            "  TRACK 01 AUDIO",
            "    INDEX 01 00:00:00",
            header='CATALOG 0724359787820\nREM DISCNUMBER 2\nREM GENRE "Heavy Metal"\n'
            'FILE "a.flac" WAVE',
        )

        sheet = parse_cue(text)

        assert (sheet.catalog, sheet.disc_number, sheet.genre) == (
            "0724359787820",
            2,
            "Heavy Metal",
        )

    def test_several_files(self):
        sheet = parse_cue(MULTI_FILE)

        assert [f.name for f in sheet.files] == ["01 - One Vision.wav", "02 - A Kind Of Magic.wav"]
        assert [len(f.tracks) for f in sheet.files] == [1, 1]

    def test_unquoted_file_name_and_values(self):
        sheet = parse_cue(
            'PERFORMER Queen\nTITLE "Half quoted\nFILE album.flac WAVE\n'
            "TRACK 01 AUDIO\nINDEX 01 00:00:00"
        )

        assert sheet.files[0].name == "album.flac"
        assert (sheet.performer, sheet.title) == ("Queen", "Half quoted")

    def test_garbage_and_unknown_lines_ignored(self):
        sheet = parse_cue(
            cue_with(
                "",
                "!!! мусор",
                "REM",
                "REM DISCNUMBER one",
                "  TRACK 01 AUDIO",
                "    ISRC USCA29600123",
                '    REM COMPOSER "Bach"',
                "    CATALOG 123",
                "    INDEX 01 00:00:00",
                "    INDEX 02 00:30:00",
            )
        )

        assert sheet.disc_number is None
        assert sheet.catalog == ""
        assert sheet.tracks[0].start_ms == 0

    def test_data_track_skipped(self):
        sheet = parse_cue(
            cue_with(
                "  TRACK 01 AUDIO",
                "    INDEX 01 00:00:00",
                "  TRACK 02 MODE1/2352",
                "    INDEX 01 40:00:00",
            )
        )

        assert [t.number for t in sheet.tracks] == [1]

    @pytest.mark.parametrize(
        ("text", "message"),
        [
            ("FILE\nTRACK 01 AUDIO", "у FILE нет имени"),
            (cue_with("TRACK one AUDIO"), "не разобран номер трека"),
            ("TRACK 01 AUDIO\nINDEX 01 00:00:00", "TRACK раньше, чем FILE"),
            (cue_with("TRACK 01 AUDIO", "INDEX 01 0:00"), "не разобрано время"),
            (cue_with("INDEX 01 00:00:00"), "INDEX вне трека"),
            (cue_with("TRACK 01 AUDIO", "INDEX 01 00:61:00"), "неверное время"),
            (cue_with("TRACK 01 AUDIO", "INDEX 01 00:00:75"), "неверное время"),
            ('PERFORMER "Queen"', "нет ни одного аудиотрека"),
        ],
    )
    def test_errors(self, text, message):
        with pytest.raises(CueError, match=message):
            parse_cue(text)

    def test_error_has_line_number(self):
        with pytest.raises(CueError, match="Строка 3"):
            parse_cue(cue_with("TRACK 01 AUDIO", "INDEX 01 xx"))


class TestRead:
    def test_cp1251(self, tmp_path):
        path = tmp_path / "CDImage.cue"
        text = cue_with('TRACK 01 AUDIO\nTITLE "Через все времена"\nINDEX 01 00:00:00')
        path.write_bytes(('PERFORMER "АРИЯ"\n' + text).encode("cp1251"))

        sheet, encoding = read_cue(path)

        assert encoding == "cp1251"
        assert sheet.performer == "АРИЯ"
        assert sheet.tracks[0].title == "Через все времена"

    def test_cp866(self, tmp_path):
        path = tmp_path / "album.cue"
        lines = [
            'PERFORMER "Гражданская оборона"',
            'TITLE "Русское поле экспериментов"',
            'FILE "a.flac" WAVE',
            "TRACK 01 AUDIO",
            'TITLE "Новая патриотическая"',
            "INDEX 01 00:00:00",
        ]
        path.write_bytes("\n".join(lines).encode("cp866"))

        sheet, encoding = read_cue(path)

        assert encoding == "cp866"
        assert sheet.performer == "Гражданская оборона"

    def test_missing_file(self, tmp_path):
        with pytest.raises(CueError, match="Не удалось прочитать"):
            read_cue(tmp_path / "nope.cue")


class TestMatch:
    def test_one_file_and_one_audio_match_by_any_name(self):
        match = match_files(parse_cue(EAC), ["CDImage.ape"])

        assert match.files == {"Brandenburg Concertos CD1.wav": "CDImage.ape"}

    def test_by_name_ignoring_case_and_extension(self):
        match = match_files(
            parse_cue(MULTI_FILE), ["01 - ONE VISION.flac", "02 - A Kind Of Magic.wav"]
        )

        assert match.files == {
            "01 - One Vision.wav": "01 - ONE VISION.flac",
            "02 - A Kind Of Magic.wav": "02 - A Kind Of Magic.wav",
        }
        assert match.missing == []

    def test_windows_path_in_file(self):
        sheet = parse_cue(
            cue_with("TRACK 01 AUDIO", "INDEX 01 00:00:00", header=r'FILE "CD1\a.wav" WAVE')
        )

        assert match_files(sheet, ["a.flac", "b.flac"]).files == {r"CD1\a.wav": "a.flac"}

    def test_missing(self):
        match = match_files(parse_cue(MULTI_FILE), ["01 - One Vision.flac", "bonus.flac"])

        assert match.missing == ["02 - A Kind Of Magic.wav"]


def write_cue(folder, name: str, text: str, encoding: str = "utf-8"):
    path = folder / name
    path.write_bytes(text.encode(encoding))
    return path


IMAGE = 'PERFORMER "Queen"\nFILE "album.wav" WAVE\nTRACK 01 AUDIO\nINDEX 01 00:00:00\n'


class TestChoose:
    def test_single_cue(self, tmp_path):
        cue = write_cue(tmp_path, "album.cue", IMAGE)

        choice = choose_cue([cue], ["album.flac"])

        assert [c.name for c in choice.chosen] == ["album.cue"]
        assert choice.chosen[0].match.files == {"album.wav": "album.flac"}
        assert choice.warnings == choice.errors == []

    def test_stale_cue_of_already_split_image(self, tmp_path):
        cue = write_cue(tmp_path, "album.cue~", IMAGE.replace("album.wav", "image.ape"))

        choice = choose_cue([cue], ["01-One Vision.flac", "02-A Kind Of Magic.flac"])

        assert choice.chosen == []
        assert "«image.ape», такого файла в папке нет" in choice.warnings[0]

    def test_broken_cue_skipped(self, tmp_path):
        broken = write_cue(tmp_path, "broken.cue", 'PERFORMER "Queen"')
        good = write_cue(tmp_path, "album.cue", IMAGE)

        choice = choose_cue([broken, good], ["album.flac"])

        assert [c.name for c in choice.chosen] == ["album.cue"]
        assert choice.warnings == [
            "CUE «broken.cue» не используется: В CUE нет ни одного аудиотрека."
        ]

    def test_unicode_copy_wins(self, tmp_path):
        text = IMAGE.replace("Queen", "Ария")
        guessed = write_cue(tmp_path, "a (cp1251).cue", text, "cp1251")
        unicode = write_cue(tmp_path, "b.cue", text)

        choice = choose_cue([guessed, unicode], ["album.flac"])

        assert [c.name for c in choice.chosen] == ["b.cue"]
        assert choice.warnings == ["CUE «a (cp1251).cue» повторяет «b.cue» и не используется."]

    def test_copy_with_lost_characters_loses(self, tmp_path):
        lost = write_cue(tmp_path, "a.cue", IMAGE.replace("Queen", "Ария �"))
        clean = write_cue(tmp_path, "b.cue", IMAGE.replace("Queen", "Ария"))

        choice = choose_cue([lost, clean], ["album.flac"])

        assert [c.name for c in choice.chosen] == ["b.cue"]

    def test_stale_copy_loses_to_fresh(self, tmp_path):
        old = write_cue(tmp_path, "album.cue~", IMAGE)
        new = write_cue(tmp_path, "album.cue", IMAGE)

        choice = choose_cue([old, new], ["album.flac"])

        assert [c.name for c in choice.chosen] == ["album.cue"]
        assert choice.warnings == ["CUE «album.cue~» повторяет «album.cue» и не используется."]

    def test_one_cue_per_disc(self, tmp_path):
        cd1 = write_cue(tmp_path, "CD1.cue", IMAGE.replace("album.wav", "CD1.wav"))
        cd2 = write_cue(tmp_path, "CD2.cue", IMAGE.replace("album.wav", "CD2.wav"))

        choice = choose_cue([cd2, cd1], ["CD1.flac", "CD2.flac"])

        assert [c.name for c in choice.chosen] == ["CD1.cue", "CD2.cue"]

    def test_not_enough_files(self, tmp_path):
        cue = write_cue(tmp_path, "album.cue", MULTI_FILE)

        choice = choose_cue([cue], ["01 - One Vision.flac", "bonus.flac"])

        assert choice.chosen == []
        assert choice.errors == [
            "Для CUE «album.cue» не хватает файлов: «02 - A Kind Of Magic.wav»."
        ]


class TestSpans:
    def test_image(self):
        sheet = parse_cue(EAC)
        match = CueMatch({"Brandenburg Concertos CD1.wav": "image.flac"})

        spans = track_spans(sheet, match, {"image.flac": 600_000})

        assert [(s.start_ms, s.end_ms) for s in spans] == [
            (0, 227_680),
            (227_680, 409_720),
            (409_720, 600_000),
        ]
        assert spans[1].performer == "Giuliano Carmignola"
        assert spans[0].audio == "image.flac"

    def test_image_in_frames(self):
        sheet = parse_cue(EAC)
        match = CueMatch({"Brandenburg Concertos CD1.wav": "image.flac"})

        spans = track_spans(sheet, match, {"image.flac": 600_000})

        assert [(s.start_frame, s.end_frame) for s in spans] == [
            (0, 17_076),
            (17_076, 30_729),
            (30_729, None),
        ]

    def test_pregap_stays_at_the_end_of_previous_track(self):
        sheet = parse_cue(EAC)
        match = CueMatch({"Brandenburg Concertos CD1.wav": "image.flac"})

        spans = track_spans(sheet, match, {"image.flac": 600_000})

        # INDEX 00 третьего трека — кадр 30 375, но второй трек кончается на INDEX 01.
        assert spans[1].end_frame == spans[2].start_frame == 30_729

    def test_end_of_last_track_is_the_file_length(self):
        sheet = parse_cue(cue_with("TRACK 01 AUDIO", "INDEX 01 00:00:01"))

        span = track_spans(sheet, CueMatch({"a.flac": "a.flac"}), {"a.flac": 60_000})[0]

        assert (span.start_frame, span.end_frame) == (1, None)
        assert (span.start_ms, span.end_ms) == (13, 60_000)

    def test_file_per_track(self):
        sheet = parse_cue(MULTI_FILE)
        match = match_files(sheet, ["01 - One Vision.flac", "02 - A Kind Of Magic.flac"])

        spans = track_spans(
            sheet, match, {"01 - One Vision.flac": 310_000, "02 - A Kind Of Magic.flac": 260_000}
        )

        assert [(s.audio, s.end_ms) for s in spans] == [
            ("01 - One Vision.flac", 310_000),
            ("02 - A Kind Of Magic.flac", 260_000),
        ]

    @pytest.mark.parametrize(
        ("lines", "duration", "message"),
        [
            (["TRACK 02 AUDIO", "INDEX 01 00:00:00", "TRACK 01 AUDIO"], 60_000, "не по порядку"),
            (["TRACK 01 AUDIO", 'TITLE "x"'], 60_000, "нет INDEX 01"),
            (["TRACK 01 AUDIO", "INDEX 01 02:00:00"], 60_000, "за пределами файла"),
            (
                ["TRACK 01 AUDIO", "INDEX 01 00:30:00", "TRACK 02 AUDIO", "INDEX 01 00:10:00"],
                60_000,
                "раньше предыдущего",
            ),
        ],
    )
    def test_errors(self, lines, duration, message):
        sheet = parse_cue(cue_with(*lines))

        with pytest.raises(CueError, match=message):
            track_spans(sheet, CueMatch({"a.flac": "a.flac"}), {"a.flac": duration})

    def test_unmatched_file(self):
        sheet = parse_cue(cue_with("TRACK 01 AUDIO", "INDEX 01 00:00:00"))

        with pytest.raises(CueError, match="нет аудиофайла"):
            track_spans(sheet, CueMatch(), {})

    def test_unknown_duration(self):
        sheet = parse_cue(cue_with("TRACK 01 AUDIO", "INDEX 01 00:00:00"))

        with pytest.raises(CueError, match="Неизвестна длительность"):
            track_spans(sheet, CueMatch({"a.flac": "a.flac"}), {})
