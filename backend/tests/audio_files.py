"""Аудиофайлы для тестов: создаются на лету, в репозитории лежит только код.

FLAC, DSF, DFF, APE и WAV собираются вручную из заголовков — звук для чтения тегов
и длительности не нужен. Остальные форматы вручную не собрать: их по секунде
тишины делает ffmpeg (фикстура `encoded` в `tests/audio/conftest.py`), без
ffmpeg такие тесты пропускаются.
"""

import struct
import wave
from pathlib import Path
from typing import Any

import mutagen
from mutagen.apev2 import APEv2
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, COMM, ID3, PRIV, RVA2, TXXX, UFID, USLT, Encoding, Frames


def make_flac(
    path: Path,
    tags: dict[str, Any] | None = None,
    *,
    seconds: float = 1.0,
    sample_rate: int = 44_100,
    bits: int = 16,
    channels: int = 2,
    picture: bool | bytes = False,
    samples: int | None = None,
) -> Path:
    """FLAC из одного блока STREAMINFO: длительность есть, звука нет.

    Длина задаётся секундами или, если нужно точное число сэмплов, параметром `samples`.
    Обложка — `picture=True` (заглушка) или байты настоящей картинки.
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
            data = picture if isinstance(picture, bytes) else b"\xff\xd8\xff"
            cover.type, cover.mime, cover.data = 3, "image/jpeg", data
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


def make_ape(
    path: Path,
    tags: dict[str, Any] | None = None,
    *,
    seconds: float = 0.1,
    sample_rate: int = 44_100,
) -> Path:
    """Monkey's Audio из одного заголовка: ffmpeg APE не кодирует, а mutagen хватает и его."""
    blocks = int(sample_rate * seconds)
    header = b"MAC " + struct.pack("<H", 3990) + bytes(50)
    header += struct.pack("<IIIHHI", 73_728, blocks, 1, 16, 2, sample_rate)
    path.write_bytes(header)
    return write_tags(path, tags)


def add_apev2(path: Path, tags: dict[str, Any]) -> Path:
    """Дописывает в конец файла тег APEv2, как это делают плееры у MP3."""
    ape = APEv2()
    for key, value in tags.items():
        ape[key] = value
    ape.save(path)
    return path


def add_id3v1(path: Path, title: str = "Старое имя") -> Path:
    """Дописывает в конец файла ID3v1 с заголовком в cp1251 — такой и бывает в дампах."""
    tag = b"TAG" + title.encode("cp1251").ljust(30, b"\0") + bytes(94) + b"\xff"
    with path.open("ab") as out:
        out.write(tag)
    return path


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
    texts = value if isinstance(value, list) else [value]
    if key.startswith("TXXX:"):
        return TXXX(encoding=encoding, desc=key.removeprefix("TXXX:"), text=texts)
    if key == "COMM":
        return COMM(encoding=encoding, lang="eng", desc="", text=texts)
    if key == "APIC":
        return APIC(encoding=encoding, mime="image/jpeg", type=3, desc="", data=value)
    if key == "USLT":
        return USLT(encoding=encoding, lang="eng", desc="", text=value)
    if key.startswith("RVA2:"):
        gain, peak = value
        return RVA2(desc=key.removeprefix("RVA2:"), channel=1, gain=gain, peak=peak)
    if key == "PRIV":
        owner, data = value
        return PRIV(owner=owner, data=data)
    if key == "UFID":
        owner, data = value
        return UFID(owner=owner, data=data)
    return Frames[key](encoding=encoding, text=texts)
