"""Нарезка образа (один файл + CUE) на FLAC-треки без потерь.

Образ декодируется и режется по сэмплам, а не копируется кусками: копирование
потока режет FLAC по границам кадров кодека, и трек выходит длиннее или короче
заказанного, а в заголовке остаётся длина всего образа. Границы берутся в кадрах
CUE, а не в миллисекундах: округление до миллисекунд сдвигает границу на десятки
сэмплов. Оригинал после добавления альбома удаляется, поэтому каждый трек сверяется
с образом — по частоте, разрядности, числу сэмплов и контрольной сумме звука.
"""

import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from mutagen import MutagenError
from mutagen.flac import FLAC

from apps.audio.cue import frames_to_samples
from apps.audio.tags import AudioReadError, read_audio
from apps.catalog.models import LOSSLESS_FORMATS

# Образ в сотни мегабайт на NAS декодируется долго; обрывать нужно только зависший ffmpeg.
FFMPEG_TIMEOUT = 600
_STDERR_LINES = 5
_MD5 = re.compile(r"MD5=([0-9a-f]{32})")


class SplitError(Exception):
    """Образ нарезать не удалось; сообщение — для человека."""


@dataclass(frozen=True)
class Cut:
    """Один трек, который нужно вырезать из образа.

    Attributes:
        start_frame: Начало трека, кадры CUE от начала образа.
        end_frame: Конец трека, кадры CUE; None — до конца образа.
        destination: Куда записать FLAC; файла там быть не должно.
    """

    start_frame: int
    end_frame: int | None
    destination: Path


def cut_image(image: Path, cuts: Sequence[Cut]) -> None:
    """Режет образ на FLAC-треки той же частоты и разрядности и сверяет каждый с образом.

    Теги и обложки в треки не попадают: их записывают отдельно. Всё или ничего:
    при любой ошибке уже вырезанные треки тоже удаляются, и повторить можно с нуля.

    Args:
        image: Образ в формате без потерь (FLAC, APE, WavPack, WAV, AIFF, ALAC).
        cuts: Треки; их границы не обязаны идти встык (до первого трека может
            быть кусок, не вошедший ни в один).

    Raises:
        SplitError: Образ нельзя прочитать или нарезать без потерь, место назначения
            занято, ffmpeg не запустился, упал или завис либо трек не совпал с образом.
    """
    sample_rate, bit_depth = _image_format(image)
    for cut in cuts:
        if cut.destination.exists():
            raise SplitError(f"Файл «{cut.destination.name}» уже есть — нарезка его не заменяет.")
    made: list[Path] = []
    try:
        for cut in cuts:
            made.append(cut.destination)
            _cut_track(image, cut, sample_rate, bit_depth)
    except BaseException:
        for path in made:
            path.unlink(missing_ok=True)
        raise


def _image_format(image: Path) -> tuple[int, int]:
    """Частота и разрядность образа — то, чему должен равняться каждый трек."""
    try:
        audio = read_audio(image)
    except AudioReadError as e:
        raise SplitError(str(e)) from e
    if audio.format not in LOSSLESS_FORMATS or not audio.bit_depth:
        raise SplitError(
            f"Образ «{image.name}» ({audio.format.label}) нельзя нарезать без перекодирования."
        )
    return audio.sample_rate, audio.bit_depth


def _cut_track(image: Path, cut: Cut, sample_rate: int, bit_depth: int) -> None:
    start = frames_to_samples(cut.start_frame, sample_rate)
    end = None if cut.end_frame is None else frames_to_samples(cut.end_frame, sample_rate)
    if end is not None and end <= start:
        raise SplitError(f"Трек «{cut.destination.name}» пустой: он кончается там, где начался.")
    trim = f"atrim=start_sample={start}" + ("" if end is None else f":end_sample={end}")
    # -bitexact: без него ffmpeg дописывает в FLAC тег ENCODER, а теги пишутся отдельно.
    # -f flac: формат не зависит от расширения, а у временного файла оно может быть любым.
    _ffmpeg(
        *("-i", str(image), "-map", "0:a:0", "-map_metadata", "-1", "-bitexact"),
        *("-af", f"{trim},asetpts=PTS-STARTPTS", "-c:a", "flac", "-f", "flac"),
        str(cut.destination),
    )
    expected = None if end is None else end - start
    _verify(image, trim, cut.destination, sample_rate, bit_depth, expected)


def _verify(
    image: Path, trim: str, track: Path, sample_rate: int, bit_depth: int, expected: int | None
) -> None:
    """Сверяет трек с куском образа.

    Args:
        image: Образ.
        trim: Фильтр `atrim` с границами трека.
        track: Готовый FLAC.
        sample_rate: Частота образа.
        bit_depth: Разрядность образа.
        expected: Сколько в треке должно быть сэмплов; None у последнего — его
            длину проверяет контрольная сумма: она не сойдётся, если хвост потерян.
    """
    try:
        info = FLAC(track).info
    except (MutagenError, OSError) as e:
        raise SplitError(f"Нарезанный трек «{track.name}» не читается: {e}") from e
    problem = None
    if info.sample_rate != sample_rate:
        problem = f"частота {info.sample_rate} Гц вместо {sample_rate} Гц"
    elif info.bits_per_sample != bit_depth:
        problem = f"разрядность {info.bits_per_sample} бит вместо {bit_depth}"
    elif info.total_samples == 0:
        problem = "в треке нет звука"
    elif expected is not None and info.total_samples != expected:
        problem = f"сэмплов {info.total_samples} вместо {expected}"
    elif _md5(track) != _md5(image, trim):
        problem = "звук отличается от образа"
    if problem:
        raise SplitError(f"Трек «{track.name}» нарезан неточно: {problem}.")


def _md5(source: Path, trim: str | None = None) -> str:
    """Контрольная сумма звука в 32-битном PCM.

    Без явного кодека md5-вывод ffmpeg считается по 16-битному звуку, и у 24-битных
    файлов разница в младших битах осталась бы незамеченной.
    """
    filters = ["-af", trim] if trim else []
    output = _ffmpeg(
        "-i", str(source), "-map", "0:a:0", *filters, "-c:a", "pcm_s32le", "-f", "md5", "-"
    )
    match = _MD5.fullmatch(output.strip())
    if match is None:
        raise SplitError("ffmpeg не выдал контрольную сумму звука.")
    return match[1]


def _ffmpeg(*args: str) -> str:
    """Запускает ffmpeg и возвращает его вывод; ошибки — текстом для пользователя."""
    binary = settings.FFMPEG_BINARY
    command = [binary, "-nostdin", "-hide_banner", "-loglevel", "error", *args]
    try:
        # Аргументы списком, оболочки нет; бинарь берётся из настроек, а не из ввода.
        result = subprocess.run(  # noqa: S603
            command,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=FFMPEG_TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired as e:
        raise SplitError(f"ffmpeg не закончил за {FFMPEG_TIMEOUT // 60} мин и остановлен.") from e
    except OSError as e:
        raise SplitError(
            f"Не удалось запустить ffmpeg («{binary}»): {e.strerror}. "
            "Установите ffmpeg или укажите путь к нему в FFMPEG_BINARY."
        ) from e
    if result.returncode != 0:
        tail = "\n".join(result.stderr.strip().splitlines()[-_STDERR_LINES:])
        raise SplitError(f"ffmpeg завершился с кодом {result.returncode}: {tail}")
    return result.stdout
