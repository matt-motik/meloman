"""Перенос папки отклонённого кандидата в корзину.

Отклонённое не удаляется: папка уходит в `Trash/rejected/` под тем же путём,
что был в Incoming, — оттуда её можно вернуть или удалить при очистке корзины.
Внутри одного тома перенос — переименование, файлы не копируются.
"""

import errno
import shutil
from pathlib import Path, PurePosixPath

from django.utils import timezone

from apps.core.models import ServiceSettings
from apps.intake.incoming import (
    AUDIO_EXTENSIONS,
    UNSUPPORTED_AUDIO_EXTENSIONS,
    find_album,
    is_service_name,
)
from apps.intake.models import Candidate

REJECTED_FOLDER = "rejected"


def move_to_trash(candidate: Candidate) -> str | None:
    """Переносит файлы кандидата из Incoming в `Trash/rejected/`.

    У склеенных дисков переносятся все их папки. Если в корзине уже есть папка
    с таким именем, к новой добавляются дата и время. Родительские папки,
    оставшиеся пустыми, удаляются — но не выше Incoming.

    Args:
        candidate: Отклонённый кандидат.

    Returns:
        Куда перенесено — путь относительно корзины; None, если переносить
        нечего: папки уже нет.

    Raises:
        OSError: Перенос не удался — например, нет прав.
    """
    service = ServiceSettings.load()
    incoming = Path(service.incoming_path)
    trash = Path(service.trash_path)
    target = trash / REJECTED_FOLDER
    stamp = timezone.localtime().strftime("%Y-%m-%d %H-%M-%S")

    if not candidate.path:
        moved = _move_loose_tracks(incoming, target, stamp)
    else:
        moved = _move_folders(incoming, target, stamp, _folders_of(incoming, candidate.path))
    return moved.relative_to(trash).as_posix() if moved else None


def _folders_of(incoming: Path, path: str) -> list[str]:
    """Папки кандидата: сама папка и соседние папки склеенных дисков."""
    album = find_album(incoming, path)
    if album is not None:
        folders = album.folders
    elif (incoming / path).is_dir():
        # Аудио из папки уже убрали, а она сама осталась — переносим, что есть.
        folders = [path]
    else:
        return []
    # Подпапки дисков (`Альбом/CD1`) уедут вместе с папкой альбома.
    return [f for f in folders if not any(f.startswith(f"{other}/") for other in folders)]


def _move_folders(incoming: Path, target: Path, stamp: str, folders: list[str]) -> Path | None:
    first = None
    for folder in folders:
        source = incoming / folder
        destination = _free_name(target / folder, stamp)
        destination.parent.mkdir(parents=True, exist_ok=True)
        _move(source, destination)
        _remove_empty_parents(source, incoming)
        first = first or destination
    return first


def _move_loose_tracks(incoming: Path, target: Path, stamp: str) -> Path | None:
    """Треки прямо в Incoming: переносятся только они, а не вся папка."""
    album = find_album(incoming, "")
    if album is None:
        return None
    extensions = AUDIO_EXTENSIONS | UNSUPPORTED_AUDIO_EXTENSIONS
    tracks = [f.path for f in album.files if PurePosixPath(f.path).suffix.lower() in extensions]
    destination = _free_name(target / f"Incoming ({stamp})", stamp)
    destination.mkdir(parents=True)
    for track in tracks:
        _move(incoming / track, destination / track)
    return destination


def _move(source: Path, destination: Path) -> None:
    """Переименование; копирование — только если корзина на другом томе.

    `shutil.move` копирует при любой неудаче переименования — и при «нет прав»
    тоже: файлы уезжают в корзину, а удалить исходную папку он уже не может.
    Получается полуперенос, поэтому копирование разрешено только для другого тома.
    """
    try:
        source.rename(destination)
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
        shutil.move(source, destination)


def _free_name(path: Path, stamp: str) -> Path:
    """Свободное имя в корзине: занято — к имени добавляются дата и время."""
    if not path.exists():
        return path
    stamped = path if path.name.endswith(f"({stamp})") else path.with_name(f"{path.name} ({stamp})")
    # Два отклонения в одну секунду — редкость, но имя всё равно должно быть свободным.
    candidate, number = stamped, 2
    while candidate.exists():
        candidate = stamped.with_name(f"{stamped.name} {number}")
        number += 1
    return candidate


def _remove_empty_parents(path: Path, incoming: Path) -> None:
    """Удаляет папки, где после переноса остались только служебные файлы DSM и скрытые."""
    parent = path.parent
    while parent != incoming and parent.is_relative_to(incoming):
        if any(not is_service_name(entry.name) for entry in parent.iterdir()):
            return
        shutil.rmtree(parent)
        parent = parent.parent
