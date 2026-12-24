"""Запись тегов в аудиофайл: свои поля пишутся заново, из старых остаётся белый список.

В скачанных альбомах теги грязные: «Ripped by», ссылки, комментарии, кракозябры
в самодельных полях, чужие обложки. Медиасервер показывает всё это человеку, поэтому
старые теги не правятся, а сбрасываются: остаётся только то, что нельзя получить заново
(громкость, идентификаторы MusicBrainz трека и записи, ISRC, текст песни, композитор,
данные для бесшовного воспроизведения AAC). Всё остальное пишется из значений,
которые выбрал человек. Текстовые теги из белого списка заодно избавляются
от кракозябр: кодировка определяется один раз по всем тегам файла. Обложка в файле
тоже одна: старые картинки уходят, а вместо них пишется выбранная — или никакой.

Названия тегов в каждом семействе форматов сведены в `TAG_NAMES` и совпадают с теми,
что читает `apps.audio.tags`: записанное читается обратно под тем же ключом.
"""

import base64
import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import mutagen
from mutagen.aiff import AIFF
from mutagen.apev2 import BINARY, TEXT, APEValue
from mutagen.apev2 import delete as delete_ape
from mutagen.dsdiff import DSDIFF
from mutagen.dsf import DSF
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, TXXX, Encoding, Frame, Frames
from mutagen.monkeysaudio import MonkeysAudio
from mutagen.mp3 import MP3
from mutagen.mp4 import AtomDataType, MP4Cover, MP4FreeForm
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from mutagen.wave import WAVE
from mutagen.wavpack import WavPack
from PIL import Image

from apps.audio.encoding import detect_mojibake, fix
from apps.audio.tags import FRONT_COVER, MP4_FREEFORM, AudioReadError, open_audio, raw_tags


class TagWriteError(Exception):
    """Теги записать не удалось; сообщение — для человека."""


@dataclass(frozen=True)
class Names:
    """Как один тег называется в каждом семействе форматов; пусто — там такого тега нет.

    Attributes:
        vorbis: Vorbis comments: FLAC, Ogg Vorbis, Opus.
        id3: ID3v2.4: кадр («TPE1»), «TXXX:описание» или «UFID:владелец».
        mp4: Атом MP4: «©ART» или свободный «----:com.apple.iTunes:имя».
        apev2: APEv2: Monkey's Audio, WavPack.
    """

    vorbis: str
    id3: str
    mp4: str
    apev2: str


def _custom(vorbis: str, picard: str | None = None) -> Names:
    """Тег без своего места в формате: TXXX в ID3 и свободный атом iTunes в MP4.

    Args:
        vorbis: Имя в Vorbis comments и APEv2.
        picard: Имя в ID3 и MP4, если оно пишется иначе (у MusicBrainz Picard).
    """
    picard = picard or vorbis
    return Names(vorbis, f"TXXX:{picard}", MP4_FREEFORM + picard, vorbis)


# Ключи — те, под какими `read_audio` отдаёт теги (у тех, что он не читает, — просто имя).
# Общее число треков и дисков отдельным тегом есть только у Vorbis; в ID3, MP4 и APEv2
# оно лежит в теге номера.
TAG_NAMES: dict[str, Names] = {
    # Свои поля: пишутся всегда.
    "artist": Names("ARTIST", "TPE1", "©ART", "Artist"),
    "albumartist": Names("ALBUMARTIST", "TPE2", "aART", "Album Artist"),
    "albumartistsort": Names("ALBUMARTISTSORT", "TSO2", "soaa", "ALBUMARTISTSORT"),
    "album": Names("ALBUM", "TALB", "©alb", "Album"),
    "title": Names("TITLE", "TIT2", "©nam", "Title"),
    "tracknumber": Names("TRACKNUMBER", "TRCK", "trkn", "Track"),
    "tracktotal": Names("TRACKTOTAL", "", "", ""),
    "discnumber": Names("DISCNUMBER", "TPOS", "disk", "Disc"),
    "disctotal": Names("DISCTOTAL", "", "", ""),
    "genre": Names("GENRE", "TCON", "©gen", "Genre"),
    "date": Names("DATE", "TDRC", "©day", "Year"),
    "originaldate": Names("ORIGINALDATE", "TDOR", MP4_FREEFORM + "ORIGINALDATE", "ORIGINALDATE"),
    "releasedate": Names("RELEASEDATE", "TDRL", MP4_FREEFORM + "RELEASEDATE", "RELEASEDATE"),
    "releasecountry": _custom("RELEASECOUNTRY", "MusicBrainz Album Release Country"),
    "label": Names("LABEL", "TPUB", MP4_FREEFORM + "LABEL", "LABEL"),
    "catalognumber": _custom("CATALOGNUMBER"),
    "musicbrainz_albumid": _custom("MUSICBRAINZ_ALBUMID", "MusicBrainz Album Id"),
    # Остаются от старых тегов. R128 — громкость в Opus, RVA2 — в ID3; iTunSMPB — задержка
    # и хвост кодека AAC, без них между треками альбома слышны паузы.
    "replaygain_track_gain": _custom("REPLAYGAIN_TRACK_GAIN"),
    "replaygain_track_peak": _custom("REPLAYGAIN_TRACK_PEAK"),
    "replaygain_album_gain": _custom("REPLAYGAIN_ALBUM_GAIN"),
    "replaygain_album_peak": _custom("REPLAYGAIN_ALBUM_PEAK"),
    "replaygain_reference_loudness": _custom("REPLAYGAIN_REFERENCE_LOUDNESS"),
    "musicbrainz_releasetrackid": _custom(
        "MUSICBRAINZ_RELEASETRACKID", "MusicBrainz Release Track Id"
    ),
    # Id записи в ID3 хранится не в TXXX, а в UFID.
    "musicbrainz_trackid": Names(
        "MUSICBRAINZ_TRACKID",
        "UFID:http://musicbrainz.org",
        MP4_FREEFORM + "MusicBrainz Track Id",
        "MUSICBRAINZ_TRACKID",
    ),
    "isrc": Names("ISRC", "TSRC", MP4_FREEFORM + "ISRC", "ISRC"),
    "lyrics": Names("LYRICS", "USLT", "©lyr", "Lyrics"),
    "composer": Names("COMPOSER", "TCOM", "©wrt", "Composer"),
    "r128_track_gain": Names("R128_TRACK_GAIN", "", "", ""),
    "r128_album_gain": Names("R128_ALBUM_GAIN", "", "", ""),
    "rva2": Names("", "RVA2", "", ""),
    "itunsmpb": Names("", "", MP4_FREEFORM + "iTunSMPB", ""),
}

# Белый список: что переживает перезапись тегов. Ключи из `TAG_NAMES`.
KEPT = (
    "replaygain_track_gain",
    "replaygain_track_peak",
    "replaygain_album_gain",
    "replaygain_album_peak",
    "replaygain_reference_loudness",
    "musicbrainz_releasetrackid",
    "musicbrainz_trackid",
    "isrc",
    "lyrics",
    "composer",
    "r128_track_gain",
    "r128_album_gain",
    "rva2",
    "itunsmpb",
)


# Имена из белого списка в нижнем регистре: в Vorbis и APEv2 регистр ключа не важен,
# а плееры пишут ReplayGain и по-своему («replaygain_track_gain»).
def _kept_names(container: str) -> frozenset[str]:
    return frozenset(name.lower() for key in KEPT if (name := getattr(TAG_NAMES[key], container)))


_KEPT_VORBIS = _kept_names("vorbis")
_KEPT_ID3 = _kept_names("id3")
_KEPT_MP4 = _kept_names("mp4")
_KEPT_APEV2 = _kept_names("apev2")

_LINE_BREAK = re.compile(r"(\r\n|\r|\n)")
_NUMBERS = (("tracknumber", "tracktotal"), ("discnumber", "disctotal"))


@dataclass(frozen=True)
class TagValues:
    """Свои теги трека. Пустая строка или None — тега в файле быть не должно.

    Attributes:
        artist: Исполнитель трека.
        album_artist: Исполнитель альбома.
        album_artist_sort: Имя исполнителя альбома для сортировки.
        album: Название альбома.
        title: Название трека.
        track_number: Номер трека на диске.
        track_total: Число треков на диске; без номера трека не пишется.
        disc_number: Номер диска.
        disc_total: Число дисков; без номера диска не пишется.
        genre: Жанр.
        year: Год первого издания: идёт в DATE и ORIGINALDATE.
        release_year: Год этого издания.
        country: Страна издания.
        label: Лейбл.
        catalog_number: Каталожный номер.
        musicbrainz_album_id: Id релиза в MusicBrainz.
        picture: JPEG, который пишется лицевой обложкой; None — картинок в файле нет.
    """

    artist: str
    album_artist: str
    album_artist_sort: str
    album: str
    title: str
    track_number: int | None
    track_total: int | None
    disc_number: int | None
    disc_total: int | None
    genre: str
    year: int | None
    release_year: int | None
    country: str
    label: str
    catalog_number: str
    musicbrainz_album_id: str
    picture: bytes | None = None


def write_tags(path: Path, values: TagValues) -> None:
    """Записывает свои теги в файл и сбрасывает остальные, кроме белого списка.

    Формат определяется по содержимому файла, а не по расширению. Из MP3 заодно
    уходят ID3v1 и APEv2: в них кракозябры встречаются чаще всего. Встроенные
    обложки тоже удаляются, а если у значений есть `picture`, вместо них пишется она.
    Если теги файла записаны в неверной кодировке, оставляемый текст (композитор,
    текст песни) исправляется, а в ID3 пишется в UTF-8.

    Args:
        path: Файл; меняется на месте.
        values: Какие теги записать.

    Raises:
        TagWriteError: Файл нельзя прочитать как аудио или записать в него теги.
    """
    try:
        audio = open_audio(path)
    except AudioReadError as e:
        raise TagWriteError(str(e)) from e
    fields = _fields(values)
    try:
        encoding = _detect_encoding(audio)
        if isinstance(audio, (FLAC, OggVorbis, OggOpus)):
            _write_vorbis(audio, fields, encoding, values.picture)
        elif isinstance(audio, (MP3, WAVE, AIFF, DSF, DSDIFF)):
            _write_id3(audio, fields, encoding, values.picture)
        elif isinstance(audio, (MonkeysAudio, WavPack)):
            _write_apev2(audio, fields, encoding, values.picture)
        else:
            _write_mp4(audio, fields, encoding, values.picture)
    except (mutagen.MutagenError, OSError) as e:
        raise TagWriteError(f"Не удалось записать теги в «{path.name}»: {e}") from e


def _fields(values: TagValues) -> dict[str, str]:
    """Непустые значения по ключам `TAG_NAMES`; общее число — только вместе с номером."""
    fields = {
        "artist": values.artist,
        "albumartist": values.album_artist,
        "albumartistsort": values.album_artist_sort,
        "album": values.album,
        "title": values.title,
        "tracknumber": _number(values.track_number),
        "tracktotal": _number(values.track_total) if values.track_number else "",
        "discnumber": _number(values.disc_number),
        "disctotal": _number(values.disc_total) if values.disc_number else "",
        "genre": values.genre,
        "date": _number(values.year),
        "originaldate": _number(values.year),
        "releasedate": _number(values.release_year),
        "releasecountry": values.country,
        "label": values.label,
        "catalognumber": values.catalog_number,
        "musicbrainz_albumid": values.musicbrainz_album_id,
    }
    return {key: text.strip() for key, text in fields.items() if text.strip()}


def _number(value: int | None) -> str:
    return str(value) if value else ""


def _detect_encoding(audio: Any) -> str | None:
    """Кодировка, в которой на самом деле записаны теги файла; None — с ними всё в порядке.

    Определяется по всем текстовым тегам до очистки: названия, исполнителя и альбома
    хватает, чтобы узнать кодировку и для композитора. Текст песни режется на строки:
    каждая строка проверяется отдельно.
    """
    pairs, _ = raw_tags(audio)
    return detect_mojibake([line for _, text in pairs for line in text.splitlines()])


def _repair(text: str, encoding: str | None) -> str:
    """Исправляет кодировку текста. Многострочный текст правится построчно.

    `fix` не принимает символ возврата каретки, который есть в текстах песен с Windows,
    поэтому он, как и другие переводы строки, остаётся на месте и в правку не попадает.
    """
    if encoding is None:
        return text
    parts = _LINE_BREAK.split(text)
    parts[::2] = [fix(line, encoding) for line in parts[::2]]
    return "".join(parts)


def _tags_of(audio: mutagen.FileType) -> Any:
    if audio.tags is None:
        audio.add_tags()
    return audio.tags


def _write_vorbis(
    audio: FLAC | OggVorbis | OggOpus,
    fields: dict[str, str],
    encoding: str | None,
    picture: bytes | None,
) -> None:
    tags = _tags_of(audio)
    # Ключи Vorbis mutagen отдаёт в нижнем регистре, а значения списком.
    kept = {
        key: [_repair(text, encoding) for text in values]
        for key, values in tags.items()
        if key in _KEPT_VORBIS
    }
    tags.clear()
    for key, values in kept.items():
        tags[key.upper()] = values
    for key, text in fields.items():
        tags[TAG_NAMES[key].vorbis] = text
    if isinstance(audio, FLAC):
        # В FLAC обложки лежат отдельными блоками, а не в комментариях.
        audio.clear_pictures()
        if picture:
            audio.add_picture(_flac_picture(picture))
    elif picture:
        # В Ogg и Opus блок обложки FLAC кладут в комментарий, закодировав в base64.
        tags["METADATA_BLOCK_PICTURE"] = [
            base64.b64encode(_flac_picture(picture).write()).decode("ascii")
        ]
    audio.save()


def _write_id3(
    audio: MP3 | WAVE | AIFF | DSF | DSDIFF,
    fields: dict[str, str],
    encoding: str | None,
    picture: bytes | None,
) -> None:
    tags = _tags_of(audio)
    kept = [
        _as_utf8(frame, encoding)
        for frame in tags.values()
        if _id3_name(frame).lower() in _KEPT_ID3
    ]
    tags.clear()
    # Неизвестные mutagen кадры при сохранении вернулись бы в файл, поэтому удаляются.
    tags.unknown_frames.clear()
    for frame in kept:
        tags.add(frame)
    for key, text in _joined_totals(fields).items():
        tags.add(_id3_frame(TAG_NAMES[key].id3, text))
    if picture:
        tags.add(APIC(encoding=Encoding.UTF8, mime="image/jpeg", type=FRONT_COVER, data=picture))
    if isinstance(audio, MP3):
        # APEv2 хранится в конце файла отдельно от ID3, при сохранении mutagen его не изменяет.
        delete_ape(audio.filename)
        audio.save(v1=0, v2_version=4)
    else:
        audio.save(v2_version=4)


def _write_mp4(
    audio: mutagen.FileType, fields: dict[str, str], encoding: str | None, picture: bytes | None
) -> None:
    tags = _tags_of(audio)
    # Свободные атомы (идентификаторы, громкость, iTunSMPB) — байты, их переписывать не нужно.
    kept = {
        key: [_repair(v, encoding) if isinstance(v, str) else v for v in values]
        for key, values in tags.items()
        if key.lower() in _KEPT_MP4
    }
    tags.clear()
    tags.update(kept)
    fields = dict(fields)
    for number_key, total_key in _NUMBERS:
        if number_key in fields:
            number, total = fields.pop(number_key), fields.pop(total_key, "0")
            tags[TAG_NAMES[number_key].mp4] = [(int(number), int(total))]
    for key, text in fields.items():
        atom = TAG_NAMES[key].mp4
        if atom.startswith(MP4_FREEFORM):
            tags[atom] = [MP4FreeForm(text.encode("utf-8"), AtomDataType.UTF8)]
        else:
            tags[atom] = [text]
    if picture:
        tags["covr"] = [MP4Cover(picture, imageformat=MP4Cover.FORMAT_JPEG)]
    audio.save()


def _write_apev2(
    audio: MonkeysAudio | WavPack,
    fields: dict[str, str],
    encoding: str | None,
    picture: bytes | None,
) -> None:
    tags = _tags_of(audio)
    kept = {
        key: _repair_ape(value, encoding)
        for key, value in tags.items()
        if key.lower() in _KEPT_APEV2
    }
    tags.clear()
    tags.update(kept)
    for key, text in _joined_totals(fields).items():
        tags[TAG_NAMES[key].apev2] = text
    if picture:
        # Значение — имя файла, нулевой байт и сама картинка.
        tags["Cover Art (Front)"] = APEValue(b"cover.jpg\x00" + picture, BINARY)
    audio.save()


def _repair_ape(value: Any, encoding: str | None) -> Any:
    if value.kind != TEXT:
        return value
    # Несколько значений APEv2 хранит через нулевой байт.
    return APEValue("\x00".join(_repair(text, encoding) for text in value), TEXT)


def _flac_picture(jpeg: bytes) -> Picture:
    """Блок картинки FLAC; в Ogg и Opus он тот же."""
    with Image.open(io.BytesIO(jpeg)) as image:
        width, height = image.size
    picture = Picture()
    picture.type = FRONT_COVER
    picture.mime = "image/jpeg"
    picture.width, picture.height, picture.depth = width, height, 24
    picture.data = jpeg
    return picture


def _as_utf8(frame: Any, encoding: str | None) -> Any:
    """Переписывает кадр в UTF-8, исправив кодировку текста.

    Текстовые кадры ID3 — те, что начинаются с «T», и текст песни. UFID и RVA2 остаются как есть.
    """
    if frame.FrameID == "USLT":
        frame.text = _repair(frame.text, encoding)
    elif frame.FrameID.startswith("T"):
        frame.text = [_repair(text, encoding) for text in frame.text]
    else:
        return frame
    frame.encoding = Encoding.UTF8
    return frame


def _joined_totals(fields: dict[str, str]) -> dict[str, str]:
    """ID3 и APEv2 держат общее число в теге номера: «3/12»."""
    joined = dict(fields)
    for number_key, total_key in _NUMBERS:
        if total := joined.pop(total_key, ""):
            joined[number_key] += f"/{total}"
    return joined


def _id3_name(frame: Any) -> str:
    """Имя кадра в записи `TAG_NAMES`: «TCOM», «TXXX:описание», «UFID:владелец»."""
    if frame.FrameID == "TXXX":
        return f"TXXX:{frame.desc}"
    if frame.FrameID == "UFID":
        return f"UFID:{frame.owner}"
    return str(frame.FrameID)


def _id3_frame(name: str, text: str) -> Frame:
    if name.startswith("TXXX:"):
        return TXXX(encoding=Encoding.UTF8, desc=name.removeprefix("TXXX:"), text=[text])
    return Frames[name](encoding=Encoding.UTF8, text=[text])
