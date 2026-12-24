"""Перенос папок в корзину: отклонённого кандидата и альбома из коллекции.

Ничего не удаляется: папка кандидата уходит в `Trash/rejected/` под тем же путём,
что был в Incoming, а папка альбома — в `Trash/collection/` под тем же путём, что был
в коллекции. Оттуда её можно вернуть или удалить при очистке корзины.
Внутри одного тома перенос — переименование, файлы не копируются. Если корзина
на другом томе, папка копируется и удаляется из старого места только после проверки копии.
"""

from pathlib import Path, PurePosixPath

from django.utils import timezone

from apps.catalog.models import Album
from apps.core.files import free_name, move, remove_empty_parents
from apps.core.models import ServiceSettings
from apps.intake.incoming import AUDIO_EXTENSIONS, UNSUPPORTED_AUDIO_EXTENSIONS, find_album
from apps.intake.models import Candidate

REJECTED_FOLDER = "rejected"
COLLECTION_FOLDER = "collection"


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


def move_album_to_trash(album: Album) -> str | None:
    """Переносит папку альбома из коллекции в `Trash/collection/`.

    Если в корзине уже есть папка с таким именем, к новой добавляются дата и время.
    Папка исполнителя, оставшаяся пустой, удаляется. Запись об альбоме не меняется.

    Args:
        album: Альбом, чья папка уходит.

    Returns:
        Куда перенесено — путь относительно корзины; None, если папки альбома
        в коллекции уже нет.

    Raises:
        OSError: Перенос не удался — например, нет прав.
    """
    service = ServiceSettings.load()
    collection = Path(service.collection_path)
    trash = Path(service.trash_path)
    source = collection / album.path
    if not source.is_dir():
        return None
    stamp = timezone.localtime().strftime("%Y-%m-%d %H-%M-%S")
    destination = free_name(trash / COLLECTION_FOLDER / album.path, stamp)
    destination.parent.mkdir(parents=True, exist_ok=True)
    move(source, destination)
    remove_empty_parents(source, collection)
    return destination.relative_to(trash).as_posix()


def _folders_of(incoming: Path, path: str) -> list[str]:
    """Папки кандидата: сама папка и соседние папки склеенных дисков."""
    album = find_album(incoming, path)
    if album is not None:
        folders = album.folders
    elif (incoming / path).is_dir():
        # Аудио в папке уже нет, но сама папка осталась: переносится то, что есть.
        folders = [path]
    else:
        return []
    # Подпапки дисков (`Альбом/CD1`) переносятся вместе с папкой альбома.
    return [f for f in folders if not any(f.startswith(f"{other}/") for other in folders)]


def _move_folders(incoming: Path, target: Path, stamp: str, folders: list[str]) -> Path | None:
    first = None
    for folder in folders:
        source = incoming / folder
        destination = free_name(target / folder, stamp)
        destination.parent.mkdir(parents=True, exist_ok=True)
        move(source, destination)
        remove_empty_parents(source, incoming)
        first = first or destination
    return first


def _move_loose_tracks(incoming: Path, target: Path, stamp: str) -> Path | None:
    """Треки прямо в Incoming: переносятся только они, а не вся папка."""
    album = find_album(incoming, "")
    if album is None:
        return None
    extensions = AUDIO_EXTENSIONS | UNSUPPORTED_AUDIO_EXTENSIONS
    tracks = [f.path for f in album.files if PurePosixPath(f.path).suffix.lower() in extensions]
    destination = free_name(target / f"Incoming ({stamp})", stamp)
    destination.mkdir(parents=True)
    for track in tracks:
        move(incoming / track, destination / track)
    return destination
