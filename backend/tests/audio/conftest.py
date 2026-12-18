import shutil
import subprocess

import pytest

from tests.audio_files import write_tags

# Секунда тишины в каждом формате, который вручную не собрать.
FFMPEG_FORMATS = {
    "mp3": ("mp3", 44_100, ["-c:a", "libmp3lame", "-b:a", "128k"]),
    "ogg": ("ogg", 44_100, ["-c:a", "libvorbis", "-q:a", "2"]),
    "opus": ("opus", 48_000, ["-c:a", "libopus", "-b:a", "64k"]),
    "aac": ("m4a", 44_100, ["-c:a", "aac", "-b:a", "128k"]),
    "alac": ("m4a", 44_100, ["-c:a", "alac"]),
    "aiff": ("aiff", 44_100, ["-c:a", "pcm_s16be"]),
    # Тишина из anullsrc восьмибитная, WavPack сохранил бы так и её.
    "wv": ("wv", 44_100, ["-c:a", "wavpack", "-sample_fmt", "s16p"]),
    # Голый поток AAC без контейнера mutagen читает, но мы такой не принимаем.
    "adts": ("aac", 44_100, ["-c:a", "aac", "-f", "adts"]),
}


@pytest.fixture(scope="session")
def ffmpeg_sources(tmp_path_factory):
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("нужен ffmpeg")
    folder = tmp_path_factory.mktemp("ffmpeg")
    sources = {}
    for kind, (extension, rate, args) in FFMPEG_FORMATS.items():
        path = folder / f"{kind}.{extension}"
        silence = ["-f", "lavfi", "-i", f"anullsrc=r={rate}:cl=stereo", "-t", "1"]
        subprocess.run([ffmpeg, "-v", "error", *silence, *args, str(path)], check=True)
        sources[kind] = path
    return sources


@pytest.fixture
def encoded(ffmpeg_sources, tmp_path):
    """Файл нужного формата с тегами: `encoded("mp3", {"TPE1": "Queen"})`."""

    def make(kind, tags=None):
        source = ffmpeg_sources[kind]
        path = tmp_path / f"{kind}{source.suffix}"
        shutil.copy(source, path)
        return write_tags(path, tags)

    return make
