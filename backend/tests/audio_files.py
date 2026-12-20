"""Аудиофайлы для тестов: создаются на лету, в репозитории лежит только код.

FLAC, DSF, DFF и WAV собираются вручную из заголовков — звук для чтения тегов
и длительности не нужен. Остальные форматы вручную не собрать: их по секунде
тишины делает ffmpeg (фикстура `encoded` в `tests/audio/conftest.py`), без
ffmpeg такие тесты пропускаются.
"""

import struct
import wave
from pathlib import Path
from typing import Any

import mutagen
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, COMM, ID3, TXXX, UFID, Encoding, Frames


def make_flac(
    path: Path,
    tags: dict[str, Any] | None = None,
    *,
    seconds: float = 1.0,
    sample_rate: int = 44_100,
    bits: int = 16,
    channels: int = 2,
    picture: bool = False,
    samples: int | None = None,
) -> Path:
    """FLAC из одного блока STREAMINFO: длительность есть, звука нет.

    Длина задаётся секундами или, если нужно точное число сэмплов, параметром `samples`.
    """
    total = int(sample_rate * seconds) if samples is None else samples
    packed = (sample_rate << 44) | ((channels - 1) << 41) | ((bits - 1) << 36) | total
    info = struct.pack(">HH", 4096, 4096) + bytes(6) + packed.to_bytes(8, "big") + bytes(16)
    path.write_bytes(b"fLaC" + bytes([0x80]) + len(info).to_bytes(3, "big") + info)
    if tags or picture:
        audio = FLAC(path)
        for key, value in (tags or {}).items():
            audio[key] = value
        if picture:
            cover = Picture()
            cover.type, cover.mime, cover.data = 3, "image/jpeg", b"\xff\xd8\xff"
            audio.add_picture(cover)
        audio.save()
    return path


def make_dsf(
    path: Path,
    tags: dict[str, Any] | None = None,
    *,
    seconds: float = 1.0,
    sample_rate: int = 2_822_400,
    encoding: int = Encoding.UTF8,
) -> Path:
    """DSF без звука: чанки DSD и fmt, пустой чанк data."""
    samples = int(sample_rate * seconds)
    fmt = b"fmt " + struct.pack("<QIIIIIIQII", 52, 1, 0, 2, 2, sample_rate, 1, samples, 4096, 0)
    data = b"data" + struct.pack("<Q", 12)
    size = 28 + len(fmt) + len(data)
    path.write_bytes(b"DSD " + struct.pack("<QQQ", 28, size, 0) + fmt + data)
    return write_tags(path, tags, encoding=encoding)


def make_dff(
    path: Path, tags: dict[str, Any] | None = None, *, sample_rate: int = 2_822_400
) -> Path:
    """DFF (DSDIFF) с сотой долей секунды звука — без данных mutagen его не читает."""

    def chunk(name: bytes, body: bytes) -> bytes:
        return name + struct.pack(">Q", len(body)) + body + (b"\0" if len(body) % 2 else b"")

    sound = chunk(b"FS  ", struct.pack(">I", sample_rate))
    sound += chunk(b"CHNL", struct.pack(">H", 2) + b"SLFTSRGT")
    sound += chunk(b"CMPR", b"DSD " + bytes([14]) + b"not compressed\0")
    samples = bytes(sample_rate // 100 // 8 * 2)
    body = b"DSD " + chunk(b"FVER", struct.pack(">I", 0x01050000))
    body += chunk(b"PROP", b"SND " + sound) + chunk(b"DSD ", samples)
    path.write_bytes(b"FRM8" + struct.pack(">Q", len(body)) + body)
    return write_tags(path, tags)


def make_wav(
    path: Path,
    tags: dict[str, Any] | None = None,
    *,
    seconds: float = 0.1,
    sample_rate: int = 44_100,
    bits: int = 16,
) -> Path:
    """WAV с тишиной, теги — в блоке ID3."""
    with wave.open(str(path), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(bits // 8)
        out.setframerate(sample_rate)
        out.writeframes(bytes(int(sample_rate * seconds) * 2 * bits // 8))
    return write_tags(path, tags)


def write_tags(path: Path, tags: dict[str, Any] | None, *, encoding: int = Encoding.UTF8) -> Path:
    """Дописывает теги в «родном» для формата виде.

    Ключи — как их хранит формат: `TPE1` и `TXXX:CATALOGNUMBER` для ID3, `©ART`
    для MP4, `Album artist` для APE, `albumartist` для Vorbis. У ID3 можно задать
    кодировку — так в тестах получаются теги в cp1251 под видом Latin-1.
    """
    if not tags:
        return path
    audio = mutagen.File(path)
    if audio.tags is None:
        audio.add_tags()
    for key, value in tags.items():
        if isinstance(audio.tags, ID3):
            audio.tags.add(_id3_frame(key, value, encoding))
        else:
            audio.tags[key] = value
    audio.save()
    return path


def _id3_frame(key: str, value: Any, encoding: int) -> Any:
    if key.startswith("TXXX:"):
        return TXXX(encoding=encoding, desc=key.removeprefix("TXXX:"), text=[value])
    if key == "COMM":
        return COMM(encoding=encoding, lang="eng", desc="", text=[value])
    if key == "APIC":
        return APIC(encoding=encoding, mime="image/jpeg", type=3, desc="", data=value)
    if key == "UFID":
        owner, data = value
        return UFID(owner=owner, data=data)
    return Frames[key](encoding=encoding, text=[value])
