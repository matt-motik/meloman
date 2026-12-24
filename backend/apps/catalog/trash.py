"""Корзина: перенос альбома, восстановление, перечень и очистка.

Перенос в корзину ничего не удаляет: папка альбома уезжает в `Trash/collection/`,
а запись остаётся в базе с отметкой `deleted_at`. Навсегда альбом пропадает только
при очистке корзины. Туда же входят папки отклонённых кандидатов из `Trash/rejected/`.
"""

import shutil
from functools import partial
from pathlib import Path
from typing import Any

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from apps.audit.journal import record
from apps.audit.models import JournalAction
from apps.catalog.models import Album, Artist, TrackArtist
from apps.catalog.tasks import sync_album_files
from apps.core.files import move, remove_empty_parents, tree_size
from apps.core.models import ServiceSettings
from apps.intake.models import Candidate, CandidateStatus
from apps.intake.trash import move_album_to_trash
from apps.users.models import User


class TrashError(Exception):
    """Действие с корзиной отказано; текст исключения — причина для человека."""


def reason(error: OSError) -> str:
    """Причина сбоя с файлами для сообщения человеку, без точки на конце."""
    return str(error.strerror or error).rstrip(".")


def trash_album(album: Album, user: User) -> None:
    """Переносит альбом в корзину: папка уезжает в `Trash/collection/`, запись остаётся.

    LMS не трогает: тот, кто переносит несколько альбомов подряд (например, все альбомы
    удаляемого исполнителя), просит обновить библиотеку один раз, когда закончит.

    Args:
        album: Альбом не из корзины.
        user: Кто переносит.

    Raises:
        OSError: Папку перенести не удалось. Запись альбома при этом не меняется.
    """
    # Если папки на диске уже нет, альбом переносится в корзину с пустым `trash_path`.
    trash_path = move_album_to_trash(album) or ""
    message = f"Альбом «{album}» перенесён в корзину."
    if not trash_path:
        message += " Папки на диске уже не было."
    with transaction.atomic():
        album.deleted_at = timezone.now()
        album.deleted_by = user
        album.trash_path = trash_path
        album.save(update_fields=["deleted_at", "deleted_by", "trash_path", "updated_at"])
        record(
            JournalAction.TRASH,
            user=user,
            target=album,
            message=message,
            details={"path": album.path, "trash_path": trash_path},
        )


def delete_artist(artist: Artist, user: User) -> int:
    """Убирает исполнителя из словаря.

    Без единого альбома (ни в коллекции, ни в корзине) запись удаляется сразу: вместе
    с псевдонимами и участием в чужих треках. Строка исполнителя в треках и теги в файлах
    остаются как были. Если альбомы есть, каждый альбом из коллекции уходит в корзину,
    а исполнитель получает `deleted_at` и пропадает из словаря. Запись удалится позже,
    когда очистка корзины заберёт его последний альбом; восстановление любого альбома
    вернёт и исполнителя.

    Args:
        artist: Исполнитель, который ещё не удалён.
        user: Кто удаляет.

    Returns:
        Сколько альбомов ушло в корзину сейчас; альбомы, что там уже лежали, не считаются.

    Raises:
        TrashError: Папку альбома перенести не удалось. Альбомы, которые успели уйти,
            остаются в корзине (каждый перенос записан в журнале), а `deleted_at`
            не ставится: исполнитель остаётся в словаре.
    """
    albums = Album.objects.filter(artist=artist)
    if not albums.exists():
        with transaction.atomic():
            # Запись журнала — до удаления: у удалённого объекта уже нет ID.
            record(
                JournalAction.DELETE,
                user=user,
                target=artist,
                message=f"Исполнитель «{artist}» удалён из словаря.",
            )
            # Участие в чужих треках («feat.») защищено от удаления исполнителя.
            TrackArtist.objects.filter(artist=artist).delete()
            artist.delete()
        return 0

    moved = 0
    for album in albums.active().select_related("artist"):
        try:
            trash_album(album, user)
        except OSError as error:
            raise TrashError(
                f"Не удалось перенести в корзину альбом «{album}»: {reason(error)}."
            ) from error
        moved += 1
    with transaction.atomic():
        artist.deleted_at = timezone.now()
        artist.save(update_fields=["deleted_at", "updated_at"])
        record(
            JournalAction.DELETE,
            user=user,
            target=artist,
            message=f"Исполнитель «{artist}» удалён, альбомов в корзине: {albums.count()}.",
        )
    return moved


def restore_album(album: Album, user: User) -> None:
    """Возвращает альбом из корзины на прежнее место в коллекции.

    Папка уходит на `album.path` и там остаётся: другого места не подбирается, а если это
    место занято, возврат отказывает. Пока альбом лежал в корзине, исполнителя могли
    переименовать или слить с другим, поэтому следом ставится задача, которая подтянет
    папку и теги к базе. Исполнитель, которого удалили вместе с альбомом, возвращается тоже.

    Args:
        album: Альбом из корзины.
        user: Кто восстанавливает.

    Raises:
        TrashError: Папки в корзине нет, её место в коллекции занято, такой же альбом
            уже есть или папку не удалось перенести. Ничего при этом не тронуто.
    """
    service = ServiceSettings.load()
    trash = Path(service.trash_path)
    source = _folder_in_trash(trash, album.trash_path)
    target = Path(service.collection_path) / album.path
    if source is None:
        raise TrashError("Папки альбома нет в корзине — восстанавливать нечего.")
    if target.exists() or Album.objects.active().filter(path=album.path).exists():
        raise TrashError(f"Папка «{album.path}» уже занята.")
    twin = Album.objects.active().filter(
        artist=album.artist, title__iexact=album.title, edition=album.edition, quality=album.quality
    )
    if twin.exists():
        raise TrashError("В коллекции уже есть этот альбом с тем же изданием и качеством.")

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        move(source, target)
        remove_empty_parents(source, trash)
    except OSError as error:
        raise TrashError(f"Не удалось вернуть папку из корзины: {reason(error)}.") from error

    trash_path = album.trash_path
    with transaction.atomic():
        album.deleted_at = None
        album.deleted_by = None
        album.trash_path = ""
        album.save(update_fields=["deleted_at", "deleted_by", "trash_path", "updated_at"])
        if album.artist.deleted_at:
            album.artist.deleted_at = None
            album.artist.save(update_fields=["deleted_at", "updated_at"])
        record(
            JournalAction.RESTORE,
            user=user,
            target=album,
            message=f"Альбом «{album}» восстановлен из корзины.",
            details={"path": album.path, "trash_path": trash_path},
        )
        # Задача стартует, только когда альбом уже в коллекции: иначе она его не увидит.
        transaction.on_commit(partial(sync_album_files.delay, album.pk))


def trash_contents() -> dict[str, list[dict[str, Any]]]:
    """Что лежит в корзине: альбомы и отклонённые кандидаты, новые сверху.

    Returns:
        Две группы. `albums`: id, исполнитель именем, title, year, edition, quality,
        deleted_at, deleted_by и size — размер папки в корзине. `rejected`: id, path,
        finished_at, finished_by и size. Размер — 0, если папки уже нет.
    """
    trash = Path(ServiceSettings.load().trash_path)
    albums = Album.objects.trashed().select_related("artist", "deleted_by")
    candidates = _rejected_in_trash().select_related("finished_by")
    return {
        "albums": [
            {
                "id": album.pk,
                "artist": album.artist.name,
                "title": album.title,
                "year": album.year,
                "edition": album.edition,
                "quality": album.quality,
                "deleted_at": album.deleted_at,
                "deleted_by": _user(album.deleted_by),
                "size": _folder_size(trash, album.trash_path),
            }
            for album in albums.order_by("-deleted_at", "-pk")
        ],
        "rejected": [
            {
                "id": candidate.pk,
                "path": candidate.path,
                "finished_at": candidate.finished_at,
                "finished_by": _user(candidate.finished_by),
                "size": _folder_size(trash, candidate.trash_path),
            }
            for candidate in candidates.order_by("-finished_at", "-pk")
        ],
    }


def purge(album_ids: list[int], candidate_ids: list[int], user: User) -> tuple[int, int]:
    """Окончательно удаляет из корзины только то, что человек выбрал в перечне.

    Берутся лишь те из переданных ID, что сейчас в корзине: перечень мог устареть,
    и тогда лишнее молча пропускается. Альбом удаляется с диска и из базы вместе с треками
    и сообщениями об ошибках. Исполнитель, удалённый вместе с альбомами, уходит, когда
    не осталось ни одного его альбома. Отклонённый кандидат остаётся записью, у него
    очищается `trash_path`. Одной записью в журнале ложится весь перечень. Необратимо.

    Args:
        album_ids: Альбомы из корзины.
        candidate_ids: Отклонённые кандидаты, чьи папки лежат в корзине.
        user: Кто очищает.

    Returns:
        Сколько альбомов и сколько папок отклонённых кандидатов удалено.

    Raises:
        OSError: Папку удалить не удалось. Записи в базе при этом не меняются, а уже
            удалённые папки при повторной очистке просто пропускаются.
    """
    trash = Path(ServiceSettings.load().trash_path)
    albums = list(Album.objects.trashed().filter(pk__in=album_ids).select_related("artist"))
    candidates = list(_rejected_in_trash().filter(pk__in=candidate_ids))
    if not albums and not candidates:
        return 0, 0

    with transaction.atomic():
        for album in albums:
            _delete_folder(trash, album.trash_path)
        for candidate in candidates:
            _delete_folder(trash, candidate.trash_path)
            candidate.trash_path = ""
            candidate.save(update_fields=["trash_path", "updated_at"])
        # Имена считываются до удаления, так как после него они недоступны.
        names = [str(album) for album in albums]
        Album.objects.filter(pk__in=[album.pk for album in albums]).delete()
        _delete_orphan_artists({album.artist_id for album in albums})
        record(
            JournalAction.PURGE,
            user=user,
            message=f"Корзина очищена: альбомов {len(albums)}, папок кандидатов {len(candidates)}.",
            details={"albums": names, "rejected": [str(c) for c in candidates]},
        )
    return len(albums), len(candidates)


def _rejected_in_trash() -> QuerySet[Candidate]:
    return Candidate.objects.filter(status=CandidateStatus.REJECTED).exclude(trash_path="")


def _user(user: User | None) -> dict[str, Any] | None:
    return {"id": user.pk, "username": user.username} if user else None


def _folder_in_trash(trash: Path, trash_path: str) -> Path | None:
    """Папка в корзине или None, если её нет.

    Пустой `trash_path` — это «папки не было», а не сама корзина: без этой проверки
    восстановление унесло бы всю корзину, а очистка стёрла бы её.
    """
    if not trash_path:
        return None
    folder = trash / trash_path
    return folder if folder.is_dir() else None


def _folder_size(trash: Path, trash_path: str) -> int:
    folder = _folder_in_trash(trash, trash_path)
    return tree_size(folder) if folder else 0


def _delete_folder(trash: Path, trash_path: str) -> None:
    """Удаляет папку из корзины и опустевшие над ней папки; нет папки — делать нечего."""
    folder = _folder_in_trash(trash, trash_path)
    if folder:
        shutil.rmtree(folder)
        remove_empty_parents(folder, trash)


def _delete_orphan_artists(artist_ids: set[int]) -> None:
    """Удаляет исполнителей с отметкой удаления, у которых не осталось альбомов."""
    orphans = Artist.objects.trashed().filter(pk__in=artist_ids, albums__isnull=True)
    orphan_ids = list(orphans.values_list("pk", flat=True))
    # Связи с чужими треками («feat.») защищены от удаления исполнителя, поэтому
    # удаляются отдельно.
    TrackArtist.objects.filter(artist_id__in=orphan_ids).delete()
    Artist.objects.filter(pk__in=orphan_ids).delete()
