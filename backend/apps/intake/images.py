"""Образы с CUE при добавлении альбома: какой трек кандидата — какой кусок образа.

Про образ кандидат помнит только миллисекунды, а резать нужно по кадрам CUE,
поэтому CUE читается заново — тем же выбором, что и при разборе. Результат
сверяется с кандидатом: оригиналы после добавления удаляются, и если CUE
успели подменить, лучше остановиться, чем нарезать по чужим границам.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from apps.audio.cue import CueError, TrackSpan, choose_cue, track_spans
from apps.audio.tags import AudioReadError, read_audio
from apps.intake.models import CandidateTrack


class ImageError(Exception):
    """CUE образа пропал или не сходится с кандидатом; сообщение — для человека."""


@dataclass(frozen=True)
class ImagePart:
    """Кусок образа, из которого получается трек кандидата.

    Attributes:
        image: Файл образа.
        start_frame: Начало трека, кадры CUE от начала файла.
        end_frame: Конец трека, кадры CUE; None — до конца файла.
    """

    image: Path
    start_frame: int
    end_frame: int | None


def image_cuts(root: Path, tracks: Sequence[CandidateTrack]) -> dict[int, ImagePart]:
    """Находит для треков образов их границы в CUE.

    Образ — это файл, на который ссылаются несколько треков кандидата. Альбом
    «файл на трек» с CUE образом не считается, и его треков в ответе нет.

    Args:
        root: Папка Incoming: от неё отсчитываются пути треков.
        tracks: Все треки кандидата.

    Returns:
        ID трека кандидата → кусок образа, для каждого трека, который лежит в образе.

    Raises:
        ImageError: Папку или CUE не прочитать, CUE подходящего нет или треки в нём
            не те, по которым собран кандидат.
    """
    counts = Counter(track.path for track in tracks)
    folders: dict[str, list[CandidateTrack]] = defaultdict(list)
    for track in tracks:
        folders[str(PurePosixPath(track.path).parent)].append(track)

    parts: dict[int, ImagePart] = {}
    for folder, folder_tracks in folders.items():
        images: dict[str, list[CandidateTrack]] = defaultdict(list)
        for track in folder_tracks:
            if counts[track.path] > 1:
                images[PurePosixPath(track.path).name].append(track)
        if not images:
            continue
        names = sorted({PurePosixPath(track.path).name for track in folder_tracks})
        spans, notes = _folder_spans(root / folder, folder, names)
        for name, image_tracks in images.items():
            parts.update(_image_parts(root / folder / name, image_tracks, spans, notes))
    return parts


def _folder_spans(
    path: Path, folder: str, names: list[str]
) -> tuple[dict[tuple[str, int], TrackSpan], list[str]]:
    """Треки всех образов папки: (файл, номер в CUE) → границы. И замечания к CUE."""
    try:
        entries = sorted(path.iterdir())
    except OSError as e:
        raise ImageError(f"Не удалось прочитать папку «{folder}»: {e.strerror}.") from e
    # Те же `.cue` и `.cue~`, что видит разбор: от этого зависит, какой CUE выбран.
    cue_paths = [
        entry
        for entry in entries
        if entry.name.lower().endswith((".cue", ".cue~")) and entry.is_file()
    ]
    choice = choose_cue(cue_paths, names)
    spans: dict[tuple[str, int], TrackSpan] = {}
    for cue in choice.chosen:
        durations = {name: _duration_ms(path / name) for name in set(cue.match.files.values())}
        try:
            found = track_spans(cue.sheet, cue.match, durations)
        except CueError as e:
            raise ImageError(f"CUE «{cue.name}» в «{folder}»: {e}") from e
        spans.update({(span.audio, span.number): span for span in found})
    return spans, [*choice.warnings, *choice.errors]


def _duration_ms(path: Path) -> int:
    try:
        return read_audio(path).duration_ms
    except AudioReadError as e:
        raise ImageError(str(e)) from e


def _image_parts(
    image: Path,
    tracks: list[CandidateTrack],
    spans: dict[tuple[str, int], TrackSpan],
    notes: list[str],
) -> dict[int, ImagePart]:
    name = image.name
    in_cue: dict[int | None, TrackSpan] = {
        number: span for (audio, number), span in spans.items() if audio == name
    }
    if not in_cue:
        problem = f"Для образа «{name}» не нашёлся CUE: его удалили, переименовали или испортили."
        raise ImageError(" ".join([problem, *notes]))
    wanted = {track.track_number for track in tracks}
    if in_cue.keys() != wanted:
        raise ImageError(
            f"CUE образа «{name}» изменился после разбора: в нём треки {_listed(in_cue)}, "
            f"а кандидат собран из {_listed(wanted)}."
        )

    parts: dict[int, ImagePart] = {}
    for track in tracks:
        span = in_cue[track.track_number]
        if (span.start_ms, span.end_ms) != (track.cue_start_ms, track.cue_end_ms):
            raise ImageError(
                f"Границы трека {track.track_number} образа «{name}» в CUE изменились "
                "после разбора."
            )
        parts[track.pk] = ImagePart(image, span.start_frame, span.end_frame)
    return parts


def _listed(numbers: Iterable[int | None]) -> str:
    return ", ".join(str(number) for number in sorted(numbers, key=lambda number: number or 0))
