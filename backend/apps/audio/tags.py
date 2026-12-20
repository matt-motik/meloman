"""Чтение аудиофайлов: технические свойства и теги в едином виде.

У каждого семейства форматов свои теги: Vorbis comments (FLAC, OGG, Opus),
ID3 (MP3, AIFF, DSF, DFF, WAV), атомы MP4 (M4A), APEv2 (APE, WavPack). Здесь они
сводятся к одному словарю с ключами в нижнем регистре — `artist`, `albumartist`,
`date`, `catalognumber`… Разные написания одного тега (`album artist`,
`labelno`, `year`) приводятся к одному ключу, остальные ключи сохраняются как есть.
"""

import base64
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import mutagen
from mutagen.aiff import AIFF
from mutagen.apev2 import APEv2
from mutagen.dsdiff import DSDIFF
from mutagen.dsf import DSF
from mutagen.flac import FLAC, Picture
from mutagen.id3 import ID3
from mutagen.monkeysaudio import MonkeysAudio
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Tags
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from mutagen.wave import WAVE
from mutagen.wavpack import WavPack

from apps.catalog.models import DSD_FORMATS, LOSSY_FORMATS, AudioFormat

FORMATS: dict[type[mutagen.FileType], AudioFormat] = {
    FLAC: AudioFormat.FLAC,
    OggVorbis: AudioFormat.VORBIS,
    OggOpus: AudioFormat.OPUS,
    MP3: AudioFormat.MP3,
    WAVE: AudioFormat.WAV,
    AIFF: AudioFormat.AIFF,
    MonkeysAudio: AudioFormat.APE,
    WavPack: AudioFormat.WAVPACK,
    DSF: AudioFormat.DSF,
    DSDIFF: AudioFormat.DFF,
}

# Разные написания одного тега → единый ключ. Ключи сравниваются в нижнем регистре.
SYNONYMS = {
    "album artist": "albumartist",
    "album_artist": "albumartist",
    "totaltracks": "tracktotal",
    "total tracks": "tracktotal",
    "totaldiscs": "disctotal",
    "total discs": "disctotal",
    "track": "tracknumber",
    "disc": "discnumber",
    "year": "date",
    "release date": "releasedate",
    "originalyear": "originaldate",
    "original year": "originaldate",
    "original date": "originaldate",
    "publisher": "label",
    "organization": "label",
    "labelno": "catalognumber",
    "catalog number": "catalognumber",
    "catalog #": "catalognumber",
    "country": "releasecountry",
    "release country": "releasecountry",
    "musicbrainz album release country": "releasecountry",
    "musicbrainz album id": "musicbrainz_albumid",
    "musicbrainz track id": "musicbrainz_trackid",
    "musicbrainz release track id": "musicbrainz_releasetrackid",
    "musicbrainz release group id": "musicbrainz_releasegroupid",
    "musicbrainz artist id": "musicbrainz_artistid",
    "musicbrainz album artist id": "musicbrainz_albumartistid",
    "description": "comment",
}

ID3_FRAMES = {
    "TIT2": "title",
    "TPE1": "artist",
    "TPE2": "albumartist",
    "TSO2": "albumartistsort",
    "TALB": "album",
    "TDRC": "date",
    "TDOR": "originaldate",
    "TDRL": "releasedate",
    "TRCK": "tracknumber",
    "TPOS": "discnumber",
    "TPUB": "label",
    "TCOM": "composer",
    "TMED": "media",
    "TSRC": "isrc",
    "COMM": "comment",
}

MP4_ATOMS = {
    "©nam": "title",
    "©ART": "artist",
    "aART": "albumartist",
    "soaa": "albumartistsort",
    "©alb": "album",
    "©day": "date",
    "©gen": "genre",
    "©wrt": "composer",
    "©cmt": "comment",
}
MP4_FREEFORM = "----:com.apple.iTunes:"

# Эти теги несут не текст, а данные: обложку и CUE разбирают отдельно.
PICTURE_KEYS = frozenset({"metadata_block_picture", "coverart", "cover art (front)"})
CUE_KEY = "cuesheet"
# Тип картинки в ID3 и FLAC: 3 — лицевая сторона обложки.
FRONT_COVER = 3


class AudioReadError(Exception):
    """Файл не удалось прочитать как аудио."""


@dataclass
class AudioFile:
    """Аудиофайл: технические свойства и теги.

    Attributes:
        format: Формат файла.
        duration_ms: Длительность в миллисекундах.
        sample_rate: Частота дискретизации, Гц.
        bit_depth: Разрядность; None у DSD и форматов со сжатием.
        bitrate: Битрейт, кбит/с, — только у форматов со сжатием.
        channels: Число каналов.
        file_size: Размер файла в байтах.
        tags: Теги: единый ключ → значения.
        has_picture: Внутри есть обложка.
        cue: Встроенный CUE, если есть.
    """

    format: AudioFormat
    duration_ms: int
    sample_rate: int
    bit_depth: int | None
    bitrate: int | None
    channels: int
    file_size: int
    tags: dict[str, list[str]] = field(default_factory=dict)
    has_picture: bool = False
    cue: str = ""

    def first(self, key: str) -> str:
        """Первое значение тега или пустая строка."""
        values = self.tags.get(key)
        return values[0] if values else ""


def read_audio(path: Path) -> AudioFile:
    """Читает аудиофайл.

    Args:
        path: Путь к файлу.

    Returns:
        Свойства и теги файла.

    Raises:
        AudioReadError: Файл повреждён, недоступен или это не поддерживаемый формат.
    """
    audio = open_audio(path)
    audio_format = _format_of(audio)
    info = audio.info
    lossy = audio_format in LOSSY_FORMATS
    raw, has_picture = raw_tags(audio)
    tags = normalize(raw)
    cue = "\n".join(tags.pop(CUE_KEY, []))
    return AudioFile(
        format=audio_format,
        duration_ms=round(info.length * 1000),
        # Opus всегда декодируется в 48 кГц, mutagen частоту для него не отдаёт.
        sample_rate=getattr(info, "sample_rate", 48_000),
        bit_depth=None if lossy or audio_format in DSD_FORMATS else info.bits_per_sample,
        bitrate=round(info.bitrate / 1000) if lossy else None,
        channels=info.channels,
        file_size=path.stat().st_size,
        tags=tags,
        has_picture=has_picture or bool(getattr(audio, "pictures", None)),
        cue=cue,
    )


def read_picture(path: Path) -> bytes | None:
    """Читает обложку из тегов файла: отмеченную как лицевую, а если её нет — первую.

    Args:
        path: Путь к файлу.

    Returns:
        Байты картинки или None, если в файле обложки нет.

    Raises:
        AudioReadError: Файл повреждён, недоступен или это не поддерживаемый формат.
    """
    pictures = _pictures(open_audio(path))
    front = next((data for kind, data in pictures if kind == FRONT_COVER), None)
    return front or (pictures[0][1] if pictures else None)


def open_audio(path: Path) -> Any:
    """Открывает файл и определяет формат по содержимому, а не по расширению.

    Args:
        path: Путь к файлу.

    Returns:
        Открытый файл mutagen: один из классов `FORMATS` или MP4.

    Raises:
        AudioReadError: Файл повреждён, недоступен или это не поддерживаемый формат.
    """
    try:
        audio = mutagen.File(path)
    except (mutagen.MutagenError, OSError) as e:
        raise AudioReadError(f"Не удалось прочитать файл «{path.name}»: {e}") from e
    if audio is None or not _is_supported(audio):
        raise AudioReadError(f"Файл «{path.name}» — не аудио поддерживаемого формата")
    return audio


def normalize(raw: Iterable[tuple[str, str]]) -> dict[str, list[str]]:
    """Сводит пары «ключ, значение» к словарю с едиными ключами.

    Номера вида «3/12» делятся на номер и общее число, если общего числа
    отдельным тегом нет.
    """
    tags: dict[str, list[str]] = {}
    for key, value in raw:
        text = value.strip()
        if not text:
            continue
        name = key.strip().lower()
        name = SYNONYMS.get(name, name)
        values = tags.setdefault(name, [])
        if text not in values:
            values.append(text)
    for number_key, total_key in (("tracknumber", "tracktotal"), ("discnumber", "disctotal")):
        if number_key not in tags:
            continue
        number, total = split_number(tags[number_key][0])
        if number is not None:
            tags[number_key] = [str(number)]
        if total is not None:
            tags.setdefault(total_key, [str(total)])
    return tags


def split_number(value: str) -> tuple[int | None, int | None]:
    """Разбирает номер трека или диска: «3/12» → (3, 12), «03» → (3, None).

    Номера вроде «A1» (сторона винила) числом не считаются.
    """
    number, _, total = value.partition("/")
    return _to_int(number), _to_int(total)


def _to_int(text: str) -> int | None:
    text = text.strip()
    return int(text) if text.isdigit() else None


def _is_supported(audio: mutagen.FileType) -> bool:
    return type(audio) in FORMATS or isinstance(audio, MP4)


def _format_of(audio: mutagen.FileType) -> AudioFormat:
    if isinstance(audio, MP4):
        # В контейнер M4A кладут и ALAC (без потерь), и AAC.
        return AudioFormat.ALAC if getattr(audio.info, "codec", "") == "alac" else AudioFormat.AAC
    return FORMATS[type(audio)]


def raw_tags(audio: mutagen.FileType) -> tuple[list[tuple[str, str]], bool]:
    """Теги файла как пары «ключ, значение» и признак встроенной обложки.

    Args:
        audio: Файл, открытый `open_audio`.

    Returns:
        Пары как в файле, ещё без приведения ключей к единым, и признак обложки.
    """
    tags = audio.tags
    if tags is None:
        return [], False
    if isinstance(tags, ID3):
        return _id3_tags(tags)
    if isinstance(tags, MP4Tags):
        return _mp4_tags(tags)
    if isinstance(tags, APEv2):
        return _ape_tags(tags)
    return _vorbis_tags(tags)


def _vorbis_tags(tags: Any) -> tuple[list[tuple[str, str]], bool]:
    raw: list[tuple[str, str]] = []
    has_picture = False
    for key, value in tags.items():
        if key.lower() in PICTURE_KEYS:
            has_picture = True
            continue
        raw.extend((key, text) for text in value)
    return raw, has_picture


def _id3_tags(tags: ID3) -> tuple[list[tuple[str, str]], bool]:
    raw: list[tuple[str, str]] = []
    has_picture = False
    for frame in tags.values():
        frame_id = frame.FrameID
        if frame_id == "APIC":
            has_picture = True
        elif frame_id == "TCON":
            # Жанр бывает записан номером из старого списка ID3: «(17)» → «Rock».
            raw.extend(("genre", genre) for genre in frame.genres)
        elif frame_id == "TXXX":
            raw.extend((frame.desc, str(text)) for text in frame.text)
        elif frame_id == "UFID" and frame.owner == "http://musicbrainz.org":
            raw.append(("musicbrainz_trackid", frame.data.decode("ascii", "replace")))
        elif frame_id in ID3_FRAMES:
            raw.extend((ID3_FRAMES[frame_id], str(text)) for text in frame.text)
    return raw, has_picture


def _mp4_tags(tags: MP4Tags) -> tuple[list[tuple[str, str]], bool]:
    raw: list[tuple[str, str]] = []
    has_picture = False
    for key, values in tags.items():
        if key == "covr":
            has_picture = True
        elif key in ("trkn", "disk"):
            number_key = "tracknumber" if key == "trkn" else "discnumber"
            total_key = "tracktotal" if key == "trkn" else "disctotal"
            number, total = values[0]
            raw.append((number_key, str(number) if number else ""))
            raw.append((total_key, str(total) if total else ""))
        elif key.startswith(MP4_FREEFORM):
            name = key.removeprefix(MP4_FREEFORM)
            raw.extend((name, bytes(value).decode("utf-8", "replace")) for value in values)
        elif key in MP4_ATOMS:
            raw.extend((MP4_ATOMS[key], str(value)) for value in values)
    return raw, has_picture


def _ape_tags(tags: APEv2) -> tuple[list[tuple[str, str]], bool]:
    raw: list[tuple[str, str]] = []
    has_picture = False
    for key, value in tags.items():
        if key.lower() in PICTURE_KEYS:
            has_picture = True
        elif value.kind == mutagen.apev2.TEXT:
            # Несколько значений APE хранит через нулевой байт.
            raw.extend((key, text) for text in value)
    return raw, has_picture


def _pictures(audio: Any) -> list[tuple[int, bytes]]:
    """Картинки файла по порядку: тип и содержимое.

    У MP4 и APE типа картинки нет — всё, что в них лежит под обложку, считается лицевой.
    """
    if isinstance(audio, FLAC):
        return [(picture.type, picture.data) for picture in audio.pictures]
    tags = audio.tags
    if tags is None:
        return []
    if isinstance(tags, ID3):
        return [(frame.type, frame.data) for frame in tags.getall("APIC")]
    if isinstance(tags, MP4Tags):
        return [(FRONT_COVER, bytes(cover)) for cover in tags.get("covr", [])]
    if isinstance(tags, APEv2):
        # Значение APE — имя файла, нулевой байт и сама картинка.
        return [
            (FRONT_COVER, value.value.partition(b"\0")[2])
            for key, value in tags.items()
            if key.lower() == "cover art (front)"
        ]
    pictures = (Picture(base64.b64decode(text)) for text in tags.get("metadata_block_picture", []))
    return [(picture.type, picture.data) for picture in pictures]
