"""Папка и файлы альбома в коллекции: куда они ложатся по шаблону и как их туда переложить.

Раскладка считается из значений записи `Album` и `Track`, а не из тегов файлов:
правка в базе должна быть видна в именах на диске.
"""

from collections.abc import Sequence
from pathlib import Path, PurePosixPath

from django.db import transaction

from apps.catalog.layout import AlbumValues, Layout, LayoutError, TrackValues, build_layout
from apps.catalog.models import Album, Track
from apps.core.files import remove_empty_parents
from apps.core.models import ServiceSettings

# Временное имя на время обмена: в одной папке с файлом, поэтому переименование мгновенное.
TEMP_SUFFIX = ".meloman-tmp"


def album_layout(album: Album, tracks: Sequence[Track] | None = None) -> Layout:
    """Куда по шаблону из настроек ляжет альбом.

    Значения берутся из объектов в памяти, а не из базы, поэтому раскладку можно
    посчитать для правки, которая ещё не сохранена. Диски уходят в подпапки `CD1`,
    `CD2`, только если их больше одного.

    Args:
        album: Альбом.
        tracks: Треки с нужными значениями — например, один из них с новым номером.
            По умолчанию — треки альбома из базы. Расширение файла берётся
            из `Track.path`.

    Returns:
        Папка альбома и путь каждого трека, в порядке треков.

    Raises:
        LayoutError: По шаблону путь построить нельзя.
    """
    if tracks is None:
        tracks = list(album.tracks.order_by("disc_number", "track_number"))
    return build_layout(
        ServiceSettings.load().folder_template,
        AlbumValues(
            artist=album.artist.name,
            album=album.title,
            year=album.year,
            edition=album.edition,
            quality=album.quality,
            genre=album.genre,
        ),
        [
            TrackValues(
                track.disc_number, track.track_number, track.title, PurePosixPath(track.path).suffix
            )
            for track in tracks
        ],
        disc_folders=len({track.disc_number for track in tracks}) > 1,
    )


def layout_problems(album: Album, tracks: Sequence[Track] | None = None) -> list[str]:
    """Что мешает уложить альбом по шаблону: ошибка шаблона или занятая папка.

    Проверяется до записи правки в базу. Папка не занята, если альбом и так в ней лежит.

    Args:
        album: Альбом с новыми значениями.
        tracks: Треки с новыми значениями, если правится трек.

    Returns:
        Сообщения для человека; пусто — класть можно.
    """
    try:
        folder = str(album_layout(album, tracks).album_folder)
    except LayoutError as error:
        return [str(error)]
    if folder == album.path:
        return []
    collection = Path(ServiceSettings.load().collection_path)
    taken = Album.objects.active().filter(path=folder).exclude(pk=album.pk).exists()
    if taken or (collection / folder).exists():
        return [f"Папка «{folder}» уже занята."]
    return []


def relayout_album(album: Album) -> bool:
    """Приводит папку и файлы альбома на диске к раскладке из базы.

    Папка переезжает одним переименованием, вместе со сканами и обложкой. Файлы треков
    переименовываются внутри неё в два прохода: сначала во временные имена, потом
    в итоговые — иначе два трека, поменявшиеся номерами, наступили бы друг на друга.
    Пустые подпапки дисков и папка исполнителя после этого удаляются, пути в базе
    обновляются одной транзакцией.

    Если что-то пошло не так, переименования возвращаются в обратном порядке (вместе
    с созданными папками), пути в базе остаются прежними, а ошибка уходит вызывающему.
    Файлы не копируются: вся коллекция лежит на одном диске.

    Args:
        album: Альбом; после переноса его `path` обновлён.

    Returns:
        True, если что-то переименовано; False, если всё уже лежит как надо.

    Raises:
        LayoutError: По шаблону путь построить нельзя.
        OSError: Файлы переименовать не удалось.
    """
    collection = Path(ServiceSettings.load().collection_path)
    tracks = list(album.tracks.order_by("disc_number", "track_number"))
    layout = album_layout(album, tracks)
    folder = str(layout.album_folder)
    targets = {track.pk: str(path) for track, path in zip(tracks, layout.files, strict=True)}
    folder_changed = folder != album.path
    if not folder_changed and all(track.path == targets[track.pk] for track in tracks):
        return False

    old_folder, new_folder = collection / album.path, collection / folder
    steps = [(old_folder, new_folder)] if folder_changed else []
    # Папка уже переехала, файлы в ней пока под прежними именами.
    moves = []
    for track in tracks:
        current = new_folder / PurePosixPath(track.path).relative_to(album.path)
        target = collection / targets[track.pk]
        if target != current:
            moves.append((current, current.with_name(current.name + TEMP_SUFFIX), target))
    steps += [(current, temp) for current, temp, _ in moves]
    steps += [(temp, target) for _, temp, target in moves]

    done: list[tuple[Path, Path]] = []
    try:
        for source, destination in steps:
            _rename(source, destination)
            done.append((source, destination))
        for current, _, _ in moves:
            _tidy(current, new_folder)
        if folder_changed:
            _tidy(old_folder, collection)
        with transaction.atomic():
            for track in tracks:
                track.path = targets[track.pk]
            Track.objects.bulk_update(tracks, ["path"])
            album.path = folder
            album.save(update_fields=["path", "updated_at"])
    except Exception:
        # Файлы возвращаются на место не только при ошибке диска, но и при ошибке базы.
        for source, destination in reversed(done):
            _rename(destination, source)
            # Удаляются и созданные при переименовании папки, иначе останется пустая папка
            # исполнителя.
            _tidy(destination, collection)
        raise
    return True


def _rename(source: Path, destination: Path) -> None:
    # Родительские папки создаются и при откате: пустые к этому времени могли быть удалены.
    destination.parent.mkdir(parents=True, exist_ok=True)
    source.rename(destination)


def _tidy(path: Path, root: Path) -> None:
    """Убирает опустевшие папки выше `path`; верхняя могла уйти вместе с соседним файлом."""
    if path.parent.exists():
        remove_empty_parents(path, root)
