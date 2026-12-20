import base64

import pytest
from mutagen.apev2 import BINARY, APEValue
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, ID3
from mutagen.mp4 import MP4Cover, MP4FreeForm

from apps.audio.tags import AudioReadError, normalize, read_audio, read_picture, split_number
from apps.catalog.models import AudioFormat, quality_label
from tests.audio_files import make_ape, make_dff, make_dsf, make_flac, make_wav


def quality(audio) -> str:
    return quality_label(audio.format, audio.sample_rate, audio.bit_depth, audio.bitrate)


class TestHandMadeFormats:
    def test_flac(self, tmp_path):
        path = make_flac(
            tmp_path / "01.flac",
            {"ARTIST": "Queen", "Album Artist": "Queen", "TITLE": "One Vision"},
            seconds=2.5,
            sample_rate=96_000,
            bits=24,
        )

        audio = read_audio(path)

        assert audio.format == AudioFormat.FLAC
        assert quality(audio) == "FLAC 24-96"
        assert audio.duration_ms == 2500
        assert audio.channels == 2
        assert audio.bitrate is None
        assert audio.file_size == path.stat().st_size
        assert audio.tags["albumartist"] == ["Queen"]
        assert audio.first("title") == "One Vision"
        assert audio.first("genre") == ""

    def test_flac_without_tags(self, tmp_path):
        audio = read_audio(make_flac(tmp_path / "01.flac"))

        assert audio.tags == {}
        assert not audio.has_picture

    def test_flac_picture_block(self, tmp_path):
        assert read_audio(make_flac(tmp_path / "01.flac", picture=True)).has_picture

    def test_picture_in_vorbis_comment_not_a_tag(self, tmp_path):
        audio = read_audio(make_flac(tmp_path / "01.flac", {"COVERART": "/9j/4AAQ"}))

        assert audio.has_picture
        assert audio.tags == {}

    def test_embedded_cuesheet(self, tmp_path):
        cue = 'FILE "a.flac" WAVE\n  TRACK 01 AUDIO\n    INDEX 01 00:00:00'

        audio = read_audio(make_flac(tmp_path / "a.flac", {"CUESHEET": cue}))

        assert audio.cue == cue
        assert "cuesheet" not in audio.tags

    def test_dsf(self, tmp_path):
        path = make_dsf(
            tmp_path / "01.dsf",
            {"TPE1": "Queen", "TPE2": "Queen", "TRCK": "3/9", "TPOS": "1/1"},
            seconds=3,
            sample_rate=5_644_800,
        )

        audio = read_audio(path)

        assert audio.format == AudioFormat.DSF
        assert quality(audio) == "DSD128"
        assert audio.bit_depth is None
        assert audio.duration_ms == 3000
        assert audio.tags["tracknumber"] == ["3"]
        assert audio.tags["tracktotal"] == ["9"]
        assert audio.tags["disctotal"] == ["1"]

    def test_dff(self, tmp_path):
        audio = read_audio(make_dff(tmp_path / "01.dff", {"TIT2": "Tubular Bells"}))

        assert audio.format == AudioFormat.DFF
        assert quality(audio) == "DSD64"
        assert audio.first("title") == "Tubular Bells"

    def test_wav(self, tmp_path):
        audio = read_audio(make_wav(tmp_path / "01.wav", {"TALB": "Help!"}, bits=24))

        assert audio.format == AudioFormat.WAV
        assert quality(audio) == "WAV 24-44"
        assert audio.first("album") == "Help!"


class TestID3:
    def test_frames_to_common_keys(self, tmp_path):
        path = make_dsf(
            tmp_path / "01.dsf",
            {
                "TIT2": "Insomnia",
                "TALB": "Risk",
                "TDRC": "2004",
                "TDOR": "1999",
                "TDRL": "2004-06-01",
                "TPUB": "Capitol",
                "TXXX:CATALOGNUMBER": "7243 5 79878 20",
                "TXXX:MusicBrainz Album Release Country": "XE",
                "TXXX:MusicBrainz Album Id": "0b1f0c42-5a2a-4c4b-9e3b-1d2f9c0d1e2f",
                "TXXX:MusicBrainz Release Track Id": "5b2c1a4e-0000-4000-8000-000000000002",
                "TSO2": "Chemical Brothers, The",
                "COMM": "Remastered",
                "TSSE": "LAME",
            },
        )

        tags = read_audio(path).tags

        assert tags["date"] == ["2004"]
        assert tags["originaldate"] == ["1999"]
        assert tags["releasedate"] == ["2004-06-01"]
        assert tags["label"] == ["Capitol"]
        assert tags["catalognumber"] == ["7243 5 79878 20"]
        assert tags["releasecountry"] == ["XE"]
        assert tags["musicbrainz_albumid"] == ["0b1f0c42-5a2a-4c4b-9e3b-1d2f9c0d1e2f"]
        assert tags["musicbrainz_releasetrackid"] == ["5b2c1a4e-0000-4000-8000-000000000002"]
        assert tags["albumartistsort"] == ["Chemical Brothers, The"]
        assert tags["comment"] == ["Remastered"]
        assert "tsse" not in tags

    def test_genre_by_old_number(self, tmp_path):
        audio = read_audio(make_dsf(tmp_path / "01.dsf", {"TCON": "(17)"}))

        assert audio.tags["genre"] == ["Rock"]

    def test_picture_and_musicbrainz_recording(self, tmp_path):
        path = make_dsf(
            tmp_path / "01.dsf",
            {
                "APIC": b"\xff\xd8\xff",
                "UFID": ("http://musicbrainz.org", b"5b2c1a4e-0000-4000-8000-000000000001"),
            },
        )

        audio = read_audio(path)

        assert audio.has_picture
        assert audio.tags["musicbrainz_trackid"] == ["5b2c1a4e-0000-4000-8000-000000000001"]

    def test_foreign_ufid_ignored(self, tmp_path):
        path = make_dsf(tmp_path / "01.dsf", {"UFID": ("http://example.org", b"42")})

        assert read_audio(path).tags == {}


class TestFfmpegFormats:
    @pytest.mark.parametrize(
        ("kind", "audio_format", "expected_quality"),
        [
            ("mp3", AudioFormat.MP3, "MP3 128"),
            ("ogg", AudioFormat.VORBIS, "OGG"),
            ("opus", AudioFormat.OPUS, "Opus"),
            ("aac", AudioFormat.AAC, "AAC"),
            ("alac", AudioFormat.ALAC, "ALAC 16-44"),
            ("aiff", AudioFormat.AIFF, "AIFF 16-44"),
            ("wv", AudioFormat.WAVPACK, "WV 16-44"),
        ],
    )
    def test_format_and_quality(self, encoded, kind, audio_format, expected_quality):
        audio = read_audio(encoded(kind))

        assert audio.format == audio_format
        assert quality(audio).startswith(expected_quality)
        assert 900 <= audio.duration_ms <= 1100

    def test_opus_is_always_48_khz(self, encoded):
        assert read_audio(encoded("opus")).sample_rate == 48_000

    def test_vorbis_comments_in_ogg(self, encoded):
        audio = read_audio(encoded("ogg", {"album artist": "Saxon", "organization": "SPV"}))

        assert audio.tags["albumartist"] == ["Saxon"]
        assert audio.tags["label"] == ["SPV"]

    def test_mp4_atoms(self, encoded):
        path = encoded(
            "aac",
            {
                "©ART": ["Kameron Marlowe"],
                "aART": ["Kameron Marlowe"],
                "soaa": ["Marlowe, Kameron"],
                "©day": ["2025"],
                "trkn": [(3, 10)],
                "disk": [(1, 0)],
                "----:com.apple.iTunes:LABEL": [MP4FreeForm(b"Columbia Nashville")],
                "----:com.apple.iTunes:MusicBrainz Track Id": [MP4FreeForm(b"5b2c1a4e-1")],
                "----:com.apple.iTunes:MusicBrainz Release Track Id": [MP4FreeForm(b"5b2c1a4e-2")],
                "covr": [MP4Cover(b"\xff\xd8\xff")],
                "©too": ["Lavf"],
            },
        )

        audio = read_audio(path)

        assert audio.tags["artist"] == ["Kameron Marlowe"]
        assert audio.tags["albumartist"] == ["Kameron Marlowe"]
        assert audio.tags["albumartistsort"] == ["Marlowe, Kameron"]
        assert audio.tags["musicbrainz_trackid"] == ["5b2c1a4e-1"]
        assert audio.tags["musicbrainz_releasetrackid"] == ["5b2c1a4e-2"]
        assert audio.tags["tracknumber"] == ["3"]
        assert audio.tags["tracktotal"] == ["10"]
        assert audio.tags["discnumber"] == ["1"]
        assert "disctotal" not in audio.tags
        assert audio.tags["label"] == ["Columbia Nashville"]
        assert audio.has_picture
        assert "©too" not in audio.tags

    def test_ape_tags(self, encoded):
        # У APE и WavPack одни и те же теги APEv2; WavPack ffmpeg умеет записывать.
        path = encoded(
            "wv",
            {
                "Album artist": "Мельница",
                "Year": "2018",
                "Track": "1/10",
                "Artist": "Хелависа\x00Мельница",
                "Cover Art (Front)": APEValue(b"cover.jpg\x00\xff\xd8", BINARY),
                "Notes": APEValue(b"\x00\x01", BINARY),
            },
        )

        audio = read_audio(path)

        assert audio.tags["albumartist"] == ["Мельница"]
        assert audio.tags["date"] == ["2018"]
        assert audio.tags["tracknumber"] == ["1"]
        assert audio.tags["tracktotal"] == ["10"]
        assert audio.tags["artist"] == ["Хелависа", "Мельница"]
        assert audio.has_picture
        assert "notes" not in audio.tags

    def test_unsupported_container(self, encoded):
        with pytest.raises(AudioReadError, match="не аудио поддерживаемого формата"):
            read_audio(encoded("adts"))


class TestReadErrors:
    def test_not_audio(self, tmp_path):
        path = tmp_path / "notes.txt"
        path.write_text("не музыка")

        with pytest.raises(AudioReadError, match=r"«notes\.txt» — не аудио"):
            read_audio(path)

    def test_text_with_audio_extension(self, tmp_path):
        path = tmp_path / "notes.flac"
        path.write_text("не музыка")

        with pytest.raises(AudioReadError, match=r"«notes\.flac»"):
            read_audio(path)

    def test_broken_file(self, tmp_path):
        path = tmp_path / "broken.flac"
        path.write_bytes(b"fLaC\x00\x00")

        with pytest.raises(AudioReadError, match=r"Не удалось прочитать файл «broken\.flac»"):
            read_audio(path)

    def test_missing_file(self, tmp_path):
        with pytest.raises(AudioReadError):
            read_audio(tmp_path / "gone.flac")


class TestNormalize:
    def test_synonyms_and_case(self):
        tags = normalize(
            [
                ("ALBUM ARTIST", "Queen"),
                ("TotalTracks", "9"),
                ("labelno", "TOCP-65272"),
                ("Publisher", "Toshiba EMI"),
                ("YEAR", "1999"),
            ]
        )

        assert tags == {
            "albumartist": ["Queen"],
            "tracktotal": ["9"],
            "catalognumber": ["TOCP-65272"],
            "label": ["Toshiba EMI"],
            "date": ["1999"],
        }

    def test_empty_and_repeated_values_dropped(self):
        assert normalize([("artist", " Queen "), ("artist", "Queen"), ("genre", " ")]) == {
            "artist": ["Queen"]
        }

    def test_number_with_total(self):
        tags = normalize([("tracknumber", "03/12"), ("discnumber", "2/2")])

        assert tags == {
            "tracknumber": ["3"],
            "tracktotal": ["12"],
            "discnumber": ["2"],
            "disctotal": ["2"],
        }

    def test_separate_total_wins(self):
        tags = normalize([("tracktotal", "13"), ("tracknumber", "3/12")])

        assert tags["tracktotal"] == ["13"]

    def test_vinyl_side_number_kept(self):
        assert normalize([("tracknumber", "A1")]) == {"tracknumber": ["A1"]}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("3", (3, None)),
        ("03/12", (3, 12)),
        (" 7 / 9 ", (7, 9)),
        ("A1", (None, None)),
        ("/12", (None, 12)),
        ("", (None, None)),
    ],
)
def test_split_number(value, expected):
    assert split_number(value) == expected


FRONT = b"front picture"
BACK = b"back picture"
OTHER = b"other picture"


def picture_block(kind: int, data: bytes) -> Picture:
    picture = Picture()
    picture.type, picture.mime, picture.data = kind, "image/jpeg", data
    return picture


class TestReadPicture:
    def test_flac_prefers_front_cover(self, tmp_path):
        path = make_flac(tmp_path / "01.flac")
        audio = FLAC(path)
        audio.add_picture(picture_block(4, BACK))
        audio.add_picture(picture_block(3, FRONT))
        audio.save()

        assert read_picture(path) == FRONT

    def test_flac_without_front_takes_first(self, tmp_path):
        path = make_flac(tmp_path / "01.flac")
        audio = FLAC(path)
        audio.add_picture(picture_block(4, BACK))
        audio.add_picture(picture_block(0, OTHER))
        audio.save()

        assert read_picture(path) == BACK

    def test_flac_without_picture(self, tmp_path):
        assert read_picture(make_flac(tmp_path / "01.flac", {"ARTIST": "Queen"})) is None

    def test_vorbis_comment_picture_is_not_read(self, tmp_path):
        # Старая запись COVERART у FLAC — в тегах, а не блоком: её только отмечаем как обложку.
        assert read_picture(make_flac(tmp_path / "01.flac", {"COVERART": "/9j/4AAQ"})) is None

    def test_ogg(self, encoded):
        block = base64.b64encode(picture_block(3, FRONT).write()).decode()

        assert read_picture(encoded("ogg", {"METADATA_BLOCK_PICTURE": block})) == FRONT

    def test_ogg_without_picture(self, encoded):
        assert read_picture(encoded("ogg", {"title": "Song"})) is None

    def test_mp3(self, encoded):
        assert read_picture(encoded("mp3", {"APIC": FRONT})) == FRONT

    def test_mp3_prefers_front_cover(self, encoded):
        path = encoded("mp3", {"TPE1": "Queen"})
        tags = ID3(path)
        tags.add(APIC(type=4, desc="back", mime="image/jpeg", data=BACK))
        tags.add(APIC(type=3, desc="front", mime="image/jpeg", data=FRONT))
        tags.save()

        assert read_picture(path) == FRONT

    def test_m4a(self, encoded):
        assert read_picture(encoded("aac", {"covr": [MP4Cover(FRONT), MP4Cover(OTHER)]})) == FRONT

    def test_apev2(self, encoded):
        cover = APEValue(b"cover.jpg\x00" + FRONT, BINARY)

        assert read_picture(encoded("wv", {"Cover Art (Front)": cover})) == FRONT

    def test_apev2_ignores_other_binary_values(self, encoded):
        back = APEValue(b"back.jpg\x00" + BACK, BINARY)

        assert read_picture(encoded("wv", {"Cover Art (Back)": back})) is None

    def test_file_without_tags(self, tmp_path):
        assert read_picture(make_wav(tmp_path / "01.wav")) is None
        assert read_picture(make_ape(tmp_path / "01.ape")) is None

    def test_not_audio(self, tmp_path):
        path = tmp_path / "notes.txt"
        path.write_text("не музыка")

        with pytest.raises(AudioReadError):
            read_picture(path)
