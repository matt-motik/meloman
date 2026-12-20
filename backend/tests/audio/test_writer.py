import base64
import errno
from dataclasses import replace

import mutagen
import pytest
from mutagen.apev2 import BINARY, APENoHeaderError, APEv2, APEValue
from mutagen.flac import FLAC, Picture
from mutagen.id3 import ID3, Encoding
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm, MP4Tags

from apps.audio.tags import read_audio, read_picture
from apps.audio.writer import TagValues, TagWriteError, write_tags
from tests.audio_files import (
    add_apev2,
    add_id3v1,
    make_ape,
    make_dff,
    make_dsf,
    make_flac,
    make_wav,
)
from tests.audio_files import write_tags as put_tags
from tests.images import image_bytes

VALUES = TagValues(
    artist="Хелависа",
    album_artist="Мельница",
    album_artist_sort="Melnitsa",
    album="Ангел Хранитель",
    title="Сказка",
    track_number=3,
    track_total=12,
    disc_number=1,
    disc_total=2,
    genre="Folk Rock",
    year=2008,
    release_year=2019,
    country="RU",
    label="Мелодия",
    catalog_number="MEL 001",
    musicbrainz_album_id="0b1f0c42-5a2a-4c4b-9e3b-1d2f9c0d1e2f",
)
NOTHING = TagValues(
    artist="",
    album_artist="",
    album_artist_sort="",
    album="",
    title="",
    track_number=None,
    track_total=None,
    disc_number=None,
    disc_total=None,
    genre="",
    year=None,
    release_year=None,
    country="",
    label="",
    catalog_number="",
    musicbrainz_album_id="",
)
# Что `read_audio` должен вернуть после записи VALUES.
WRITTEN = {
    "artist": ["Хелависа"],
    "albumartist": ["Мельница"],
    "albumartistsort": ["Melnitsa"],
    "album": ["Ангел Хранитель"],
    "title": ["Сказка"],
    "tracknumber": ["3"],
    "tracktotal": ["12"],
    "discnumber": ["1"],
    "disctotal": ["2"],
    "genre": ["Folk Rock"],
    "date": ["2008"],
    "originaldate": ["2008"],
    "releasedate": ["2019"],
    "releasecountry": ["RU"],
    "label": ["Мелодия"],
    "catalognumber": ["MEL 001"],
    "musicbrainz_albumid": ["0b1f0c42-5a2a-4c4b-9e3b-1d2f9c0d1e2f"],
}

GAIN = {
    "replaygain_track_gain": "-6.50 dB",
    "replaygain_track_peak": "0.988",
    "replaygain_album_gain": "-7.10 dB",
    "replaygain_album_peak": "1.000",
    "replaygain_reference_loudness": "89.0 dB",
}
RECORDING = "5b2c1a4e-0000-4000-8000-000000000001"
RELEASE_TRACK = "5b2c1a4e-0000-4000-8000-000000000002"
ISRC = "RUA101800001"
COMPOSERS = ["Хелависа", "Иван Кирилов"]
LYRICS = "Жила-была девочка\r\nНа краю села"
MOJIBAKE = "Мельница".encode("cp1251").decode("latin-1")
JPEG = b"\xff\xd8\xff"
COVER = image_bytes(40, 30)
SMPB = b" 00000000 00000840 000001CA 0000000000A6D9AC"


def broken(text, real_encoding="cp1251"):
    """Строка такой, какой её видит программа, читающая байты как Latin-1."""
    return text.encode(real_encoding).decode("latin-1")


def clean(text):
    return text


# Что остаётся от старых тегов, как это видит `read_audio`.
KEPT_TAGS = {
    **{key: [value] for key, value in GAIN.items()},
    "musicbrainz_trackid": [RECORDING],
    "musicbrainz_releasetrackid": [RELEASE_TRACK],
    "isrc": [ISRC],
    "composer": COMPOSERS,
}

VORBIS, ID3_FAMILY, MP4_FAMILY, APEV2 = "vorbis", "id3", "mp4", "apev2"
FAMILY = {
    "flac": VORBIS,
    "ogg": VORBIS,
    "opus": VORBIS,
    "mp3": ID3_FAMILY,
    "wav": ID3_FAMILY,
    "aiff": ID3_FAMILY,
    "dsf": ID3_FAMILY,
    "dff": ID3_FAMILY,
    "aac": MP4_FAMILY,
    "alac": MP4_FAMILY,
    "wv": APEV2,
    "ape": APEV2,
}

HAND_MADE = {
    "flac": lambda path, tags: make_flac(path, tags, picture=True),
    "wav": make_wav,
    "dsf": make_dsf,
    "dff": make_dff,
    "ape": make_ape,
}


def itunes(name):
    return f"----:com.apple.iTunes:{name}"


def freeform(text):
    return MP4FreeForm(text.encode("utf-8"))


def dirty_vorbis(text=clean):
    return {
        **{key.upper(): value for key, value in GAIN.items()},
        "R128_TRACK_GAIN": "-512",
        "R128_ALBUM_GAIN": "256",
        "ARTIST": text("Старый исполнитель"),
        "TITLE": text("Старое название"),
        "ALBUM": text("Старый альбом"),
        "ALBUMARTISTSORT": "Old Sort",
        "COMMENT": "Ripped by EAC",
        "ENCODER": "LAME 3.99",
        "WEBSITE": "http://example.org",
        "TOTALTRACKS": "99",
        "RIPPEDBY": MOJIBAKE,
        "COVERART": "/9j/4AAQ",
        "METADATA_BLOCK_PICTURE": "AAAAAw==",
        "LABEL": "Old Label",
        "RELEASEDATE": "1999-01-01",
        "MUSICBRAINZ_TRACKID": RECORDING,
        "MUSICBRAINZ_RELEASETRACKID": RELEASE_TRACK,
        "ISRC": ISRC,
        "LYRICS": text(LYRICS),
        "COMPOSER": [text(name) for name in COMPOSERS],
    }


def dirty_id3(text=clean):
    return {
        **{f"TXXX:{key.upper()}": value for key, value in GAIN.items()},
        "RVA2:track": (-6.5, 0.5),
        "RVA2:album": (-7.25, 0.75),
        "TPE1": text("Старый исполнитель"),
        "TIT2": text("Старое название"),
        "TALB": text("Старый альбом"),
        "TSO2": "Old Sort",
        "COMM": "Ripped by EAC",
        "TSSE": "LAME 3.99",
        "TXXX:Ripped by": MOJIBAKE,
        "PRIV": ("WM/MediaClassPrimaryID", b"\x01\x02"),
        "APIC": JPEG,
        "TPUB": "Old Label",
        "TDRL": "1999-01-01",
        "UFID": ("http://musicbrainz.org", RECORDING.encode("ascii")),
        "TXXX:MusicBrainz Release Track Id": RELEASE_TRACK,
        "TSRC": ISRC,
        "USLT": text(LYRICS),
        "TCOM": [text(name) for name in COMPOSERS],
    }


def dirty_mp4(text=clean):
    return {
        **{itunes(key): [freeform(value)] for key, value in GAIN.items()},
        "©ART": [text("Старый исполнитель")],
        "©nam": [text("Старое название")],
        "©alb": [text("Старый альбом")],
        "soaa": ["Old Sort"],
        "©cmt": ["Ripped by EAC"],
        "©too": ["Lavf61"],
        "cprt": ["(c) somebody"],
        "trkn": [(9, 99)],
        itunes("Ripped by"): [freeform(MOJIBAKE)],
        itunes("iTunSMPB"): [MP4FreeForm(SMPB)],
        "covr": [MP4Cover(JPEG)],
        itunes("LABEL"): [freeform("Old Label")],
        itunes("RELEASEDATE"): [freeform("1999-01-01")],
        itunes("MusicBrainz Track Id"): [freeform(RECORDING)],
        itunes("MusicBrainz Release Track Id"): [freeform(RELEASE_TRACK)],
        itunes("ISRC"): [freeform(ISRC)],
        "©lyr": [text(LYRICS)],
        "©wrt": [text(name) for name in COMPOSERS],
    }


def dirty_apev2(text=clean):
    return {
        **GAIN,
        "Artist": text("Старый исполнитель"),
        "Title": text("Старое название"),
        "Album": text("Старый альбом"),
        "ALBUMARTISTSORT": "Old Sort",
        "Comment": "Ripped by EAC",
        "Software": "Monkey's Audio 4.0",
        "Ripped by": MOJIBAKE,
        "Cover Art (Front)": APEValue(b"cover.jpg\x00" + JPEG, BINARY),
        "Label": "Old Label",
        "RELEASEDATE": "1999-01-01",
        "MUSICBRAINZ_TRACKID": RECORDING,
        "MUSICBRAINZ_RELEASETRACKID": RELEASE_TRACK,
        "ISRC": ISRC,
        "Lyrics": text(LYRICS),
        "Composer": "\x00".join(text(name) for name in COMPOSERS),
    }


DIRTY = {
    VORBIS: dirty_vorbis,
    ID3_FAMILY: dirty_id3,
    MP4_FAMILY: dirty_mp4,
    APEV2: dirty_apev2,
}


def names(text):
    return {name.strip() for name in text.replace("\n", ",").split(",") if name.strip()}


# Имена тегов так, как они лежат в файле, в нижнем регистре: по ним видно, что осталось
# после записи, а не только то, что понимает `read_audio`.
NATIVE_KEYS = {
    VORBIS: names(
        """
        artist, albumartist, albumartistsort, album, title, genre, date, originaldate
        releasedate, releasecountry, label, catalognumber, musicbrainz_albumid
        tracknumber, tracktotal, discnumber, disctotal
        replaygain_track_gain, replaygain_track_peak, replaygain_album_gain
        replaygain_album_peak, replaygain_reference_loudness
        musicbrainz_trackid, musicbrainz_releasetrackid, isrc, lyrics, composer
        r128_track_gain, r128_album_gain
        """
    ),
    ID3_FAMILY: names(
        """
        tpe1, tpe2, tso2, talb, tit2, trck, tpos, tcon, tdrc, tdor, tdrl, tpub
        txxx:musicbrainz album release country, txxx:catalognumber
        txxx:musicbrainz album id
        txxx:replaygain_track_gain, txxx:replaygain_track_peak, txxx:replaygain_album_gain
        txxx:replaygain_album_peak, txxx:replaygain_reference_loudness
        ufid:http://musicbrainz.org, txxx:musicbrainz release track id
        tsrc, uslt, tcom, rva2:track, rva2:album
        """
    ),
    MP4_FAMILY: names(
        """
        ©art, aart, soaa, ©alb, ©nam, ©gen, ©day, trkn, disk
        ----:com.apple.itunes:originaldate, ----:com.apple.itunes:releasedate
        ----:com.apple.itunes:musicbrainz album release country
        ----:com.apple.itunes:label, ----:com.apple.itunes:catalognumber
        ----:com.apple.itunes:musicbrainz album id
        ----:com.apple.itunes:replaygain_track_gain
        ----:com.apple.itunes:replaygain_track_peak
        ----:com.apple.itunes:replaygain_album_gain
        ----:com.apple.itunes:replaygain_album_peak
        ----:com.apple.itunes:replaygain_reference_loudness
        ----:com.apple.itunes:musicbrainz track id
        ----:com.apple.itunes:musicbrainz release track id
        ----:com.apple.itunes:isrc, ©lyr, ©wrt, ----:com.apple.itunes:itunsmpb
        """
    ),
    APEV2: names(
        """
        artist, album artist, albumartistsort, album, title, genre, year, originaldate
        releasedate, releasecountry, label, catalognumber, musicbrainz_albumid
        track, disc
        replaygain_track_gain, replaygain_track_peak, replaygain_album_gain
        replaygain_album_peak, replaygain_reference_loudness
        musicbrainz_trackid, musicbrainz_releasetrackid, isrc, lyrics, composer
        """
    ),
}


@pytest.fixture
def make(tmp_path, request):
    """Файл нужного формата: `make("mp3", {"TPE1": "Queen"})`."""

    def build(kind, tags=None):
        if kind in HAND_MADE:
            return HAND_MADE[kind](tmp_path / f"track.{kind}", tags)
        return request.getfixturevalue("encoded")(kind, tags)

    return build


@pytest.fixture(params=list(FAMILY))
def kind(request):
    return request.param


def native_keys(path):
    keys = mutagen.File(path).tags.keys()
    # У текста песни в ID3 ключ с языком: «USLT::eng».
    return {key.lower().split("::")[0] for key in keys}


def kept_tags(kind):
    """Белый список, как его видит `read_audio`.

    Текст песни он читает только у Vorbis и APEv2, а громкость RVA2 не читает вовсе.
    """
    tags = dict(KEPT_TAGS)
    family = FAMILY[kind]
    if family in (VORBIS, APEV2):
        tags["lyrics"] = [LYRICS]
    if family == VORBIS:
        tags |= {"r128_track_gain": ["-512"], "r128_album_gain": ["256"]}
    if family == MP4_FAMILY:
        tags["itunsmpb"] = [SMPB.decode().strip()]
    return tags


def stored_lyrics(path):
    tags = mutagen.File(path).tags
    if isinstance(tags, ID3):
        return [frame.text for frame in tags.getall("USLT")]
    if isinstance(tags, MP4Tags):
        return tags["©lyr"]
    return read_audio(path).tags["lyrics"]


class TestWriteTags:
    def test_round_trip(self, kind, make):
        path = make(kind)

        write_tags(path, VALUES)

        assert read_audio(path).tags == WRITTEN

    def test_old_tags(self, kind, make):
        path = make(kind, DIRTY[FAMILY[kind]]())
        before = read_audio(path)
        assert before.has_picture

        write_tags(path, VALUES)

        audio = read_audio(path)
        assert audio.tags == WRITTEN | kept_tags(kind)
        assert native_keys(path) == NATIVE_KEYS[FAMILY[kind]]
        assert not audio.has_picture
        assert (audio.format, audio.duration_ms) == (before.format, before.duration_ms)

    def test_empty_values_remove_tags(self, kind, make):
        path = make(kind, DIRTY[FAMILY[kind]]())

        write_tags(path, replace(VALUES, label="", release_year=None, album_artist_sort=" "))

        removed = {"label", "releasedate", "albumartistsort"}
        written = {key: value for key, value in WRITTEN.items() if key not in removed}
        assert read_audio(path).tags == written | kept_tags(kind)

    def test_nothing_to_write_leaves_kept_only(self, kind, make):
        path = make(kind, DIRTY[FAMILY[kind]]())

        write_tags(path, NOTHING)

        assert read_audio(path).tags == kept_tags(kind)

    def test_totals_come_with_numbers(self, kind, make):
        path = make(kind)

        write_tags(path, replace(NOTHING, track_number=0, track_total=12, disc_total=2))

        assert read_audio(path).tags == {}

    def test_number_without_total(self, kind, make):
        path = make(kind)

        write_tags(path, replace(NOTHING, track_number=5, disc_number=1))

        assert read_audio(path).tags == {"tracknumber": ["5"], "discnumber": ["1"]}

    def test_broken_encoding_fixed_in_kept_text(self, kind, make):
        path = make(kind)
        put_tags(path, DIRTY[FAMILY[kind]](broken), encoding=Encoding.LATIN1)
        assert read_audio(path).tags["composer"] == [broken(name) for name in COMPOSERS]

        write_tags(path, VALUES)

        assert read_audio(path).tags == WRITTEN | kept_tags(kind)
        assert stored_lyrics(path) == [LYRICS]

    def test_text_is_trimmed(self, tmp_path):
        path = make_flac(tmp_path / "01.flac")

        write_tags(path, replace(NOTHING, title=" Сказка\n", album="   "))

        assert read_audio(path).tags == {"title": ["Сказка"]}

    def test_format_by_content_not_extension(self, tmp_path):
        path = make_flac(tmp_path / "01.dat")

        write_tags(path, VALUES)

        assert read_audio(path).tags == WRITTEN


class TestPicture:
    def test_new_cover_replaces_old_pictures(self, kind, make):
        path = make(kind, DIRTY[FAMILY[kind]]())

        write_tags(path, replace(VALUES, picture=COVER))

        audio = read_audio(path)
        assert read_picture(path) == COVER
        assert audio.has_picture
        # Остальные теги пишутся как всегда.
        assert audio.tags == WRITTEN | kept_tags(kind)

    def test_no_picture_in_values_leaves_none(self, kind, make):
        path = make(kind, DIRTY[FAMILY[kind]]())

        write_tags(path, replace(VALUES, picture=None))

        assert read_picture(path) is None

    def test_flac_block_knows_the_size(self, make):
        path = make("flac")

        write_tags(path, replace(VALUES, picture=COVER))

        (block,) = FLAC(path).pictures
        assert (block.type, block.mime, block.width, block.height) == (3, "image/jpeg", 40, 30)

    @pytest.mark.parametrize("kind", ["ogg", "opus"])
    def test_ogg_keeps_a_flac_block_in_base64(self, kind, make):
        path = make(kind)

        write_tags(path, replace(VALUES, picture=COVER))

        (text,) = mutagen.File(path).tags["metadata_block_picture"]
        block = Picture(base64.b64decode(text))
        assert (block.type, block.mime, block.width, block.height) == (3, "image/jpeg", 40, 30)
        assert block.data == COVER

    def test_id3_front_cover(self, make):
        path = make("mp3")

        write_tags(path, replace(VALUES, picture=COVER))

        (frame,) = ID3(path).getall("APIC")
        assert (frame.type, frame.mime, frame.data) == (3, "image/jpeg", COVER)

    def test_mp4_cover_is_jpeg(self, make):
        path = make("aac")

        write_tags(path, replace(VALUES, picture=COVER))

        (cover,) = MP4(path)["covr"]
        assert cover.imageformat == MP4Cover.FORMAT_JPEG

    def test_apev2_front_cover(self, make):
        path = make("ape")

        write_tags(path, replace(VALUES, picture=COVER))

        tags = mutagen.File(path).tags
        assert tags is not None
        assert tags["Cover Art (Front)"].value == b"cover.jpg\x00" + COVER


class TestVorbis:
    def test_kept_keys_are_uppercase(self, tmp_path):
        path = make_flac(tmp_path / "01.flac", {"replaygain_track_gain": "-6.50 dB"})

        write_tags(path, VALUES)

        # Ключи Vorbis без учёта регистра, но в файле их принято писать заглавными.
        assert [
            key for key, _ in mutagen.File(path).tags if key.lower() == "replaygain_track_gain"
        ] == ["REPLAYGAIN_TRACK_GAIN"]

    def test_good_text_next_to_broken_one_untouched(self, tmp_path):
        path = make_flac(
            tmp_path / "01.flac",
            {
                "ARTIST": broken("Старый исполнитель"),
                "TITLE": broken("Старое название"),
                "ALBUM": broken("Старый альбом"),
                "COMPOSER": "Хелависа",
            },
        )

        write_tags(path, NOTHING)

        assert read_audio(path).tags == {"composer": ["Хелависа"]}


class TestID3:
    @pytest.fixture(params=["mp3", "wav", "aiff", "dsf", "dff"])
    def kind(self, request):
        return request.param

    def test_saved_as_v24_in_utf8(self, kind, make):
        path = make(kind, {"TPE1": "Старый"})

        write_tags(path, VALUES)

        tags = mutagen.File(path).tags
        assert tags.version == (2, 4, 0)
        assert [frame.encoding for frame in tags.getall("TIT2")] == [Encoding.UTF8]

    def test_lyrics_survive(self, kind, make):
        path = make(kind, dirty_id3())

        write_tags(path, VALUES)

        assert stored_lyrics(path) == [LYRICS]

    def test_volume_adjustment_survives(self, kind, make):
        def volume():
            frames = mutagen.File(path).tags.getall("RVA2")
            return {frame.desc: (frame.gain, frame.peak) for frame in frames}

        path = make(kind, dirty_id3())
        before = volume()
        assert set(before) == {"track", "album"}

        write_tags(path, VALUES)

        assert volume() == before

    def test_kept_frames_rewritten_in_utf8(self, kind, make):
        def encodings():
            tags = mutagen.File(path).tags
            return {frame.encoding for frame in tags.values() if hasattr(frame, "encoding")}

        path = make(kind)
        put_tags(path, dirty_id3(broken), encoding=Encoding.LATIN1)
        assert encodings() == {Encoding.LATIN1}

        write_tags(path, VALUES)

        assert encodings() == {Encoding.UTF8}

    def test_western_latin1_text_survives(self, kind, make):
        path = make(kind)
        put_tags(
            path, {"TCOM": "Händel", "TPE1": "Händel", "TIT2": "Préludes"}, encoding=Encoding.LATIN1
        )

        write_tags(path, NOTHING)

        assert read_audio(path).tags == {"composer": ["Händel"]}


class TestMp4:
    def test_lyrics_survive(self, make):
        path = make("aac", dirty_mp4())

        write_tags(path, VALUES)

        assert mutagen.File(path).tags["©lyr"] == [LYRICS]

    def test_gapless_data_survives_as_is(self, make):
        path = make("aac", dirty_mp4())

        write_tags(path, VALUES)

        assert [bytes(value) for value in mutagen.File(path).tags[itunes("iTunSMPB")]] == [SMPB]

    def test_number_without_total(self, make):
        path = make("alac", {"trkn": [(9, 99)]})

        write_tags(path, replace(NOTHING, track_number=5))

        assert mutagen.File(path).tags["trkn"] == [(5, 0)]


class TestApeV2:
    def test_binary_value_of_kept_tag_untouched(self, make):
        path = make("ape", {"Lyrics": APEValue(b"\x00\x01", BINARY)})

        write_tags(path, VALUES)

        assert mutagen.File(path).tags["Lyrics"].kind == BINARY


class TestMp3:
    def test_id3v1_and_apev2_removed(self, make):
        path = make("mp3", {"TPE1": "Старый"})
        add_apev2(path, {"Artist": MOJIBAKE})
        add_id3v1(path)
        assert path.read_bytes()[-128:-125] == b"TAG"
        assert APEv2(path)

        write_tags(path, VALUES)

        assert path.read_bytes()[-128:-125] != b"TAG"
        with pytest.raises(APENoHeaderError):
            APEv2(path)
        assert read_audio(path).tags == WRITTEN

    def test_old_v23_tag_rewritten_as_v24(self, make):
        path = make("mp3", {"TPE1": "Старый"})
        MP3(path).save(v2_version=3)
        assert ID3(path).version == (2, 3, 0)

        write_tags(path, VALUES)

        assert ID3(path).version == (2, 4, 0)

    def test_unknown_frames_dropped(self, make):
        path = make("mp3")
        tags = ID3(path)
        tags.unknown_frames.append(b"ZZZZ\x00\x00\x00\x04\x00\x00data")
        tags._unknown_v2_version = 4
        tags.save(path)
        assert b"ZZZZ" in path.read_bytes()

        write_tags(path, VALUES)

        assert b"ZZZZ" not in path.read_bytes()


class TestErrors:
    def test_not_audio(self, tmp_path):
        path = tmp_path / "notes.txt"
        path.write_text("не музыка")

        with pytest.raises(TagWriteError, match=r"«notes\.txt» — не аудио"):
            write_tags(path, VALUES)

    def test_text_with_audio_extension(self, tmp_path):
        path = tmp_path / "notes.flac"
        path.write_text("не музыка")

        with pytest.raises(TagWriteError, match=r"«notes\.flac»"):
            write_tags(path, VALUES)

    def test_missing_file(self, tmp_path):
        with pytest.raises(TagWriteError, match=r"«gone\.flac»"):
            write_tags(tmp_path / "gone.flac", VALUES)

    @pytest.mark.parametrize(
        "error", [OSError(errno.ENOSPC, "No space left on device"), mutagen.MutagenError("boom")]
    )
    def test_save_fails(self, tmp_path, monkeypatch, error):
        path = make_flac(tmp_path / "01.flac")

        def broken(*args, **kwargs):
            raise error

        monkeypatch.setattr(FLAC, "save", broken)

        with pytest.raises(TagWriteError, match=r"Не удалось записать теги в «01\.flac»"):
            write_tags(path, VALUES)
