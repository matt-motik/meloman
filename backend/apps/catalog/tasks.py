"""Фоновые задачи каталога: файлы альбома после правки и обновление библиотеки в LMS."""

import logging
from pathlib import Path

from celery import Task, shared_task
from django.core.cache import cache

from apps.audio.writer import TagWriteError, write_tags
from apps.audit.journal import record
from apps.audit.models import JournalAction
from apps.catalog.files import relayout_album
from apps.catalog.layout import LayoutError
from apps.catalog.models import Album
from apps.catalog.tagging import album_tags
from apps.core.locks import collection_lock
from apps.core.models import ServiceSettings
from apps.intake.covers import CoverError
from apps.integrations.lms import LmsError, is_scanning, start_rescan

logger = logging.getLogger(__name__)

# Задачи с файлами выполняются по одной. Если коллекция занята, задача пробует снова.
SYNC_RETRY_SECONDS = 30

# Пауза перед обновлением: альбомы часто добавляются подряд, и одного сканирования
# достаточно для всех, которые появились за это время.
LMS_RESCAN_DELAY = 30
# Если LMS занят сканированием, запуск откладывается: задача ожидает его завершения.
LMS_BUSY_RETRY_SECONDS = 60
LMS_BUSY_RETRIES = 10

LMS_PENDING_KEY = "catalog:lms_rescan:pending"
# Пока ключ существует, новые запросы не создают вторую задачу. Срок жизни ключа больше
# времени ожидания задачи. Если задача потеряна, ключ удаляется по истечении этого срока.
LMS_PENDING_SECONDS = LMS_RESCAN_DELAY + LMS_BUSY_RETRY_SECONDS * LMS_BUSY_RETRIES + 5 * 60

_LATER = "изменения в коллекции появятся в LMS после его следующего сканирования"


def request_lms_rescan() -> None:
    """Просит LMS обновить библиотеку: чуть позже и одним запуском на все просьбы.

    Если такая просьба уже ждёт своей очереди, новая задача не ставится. Вызывается
    после любого изменения коллекции, которое должно стать видно в LMS.

    Если задачу не удалось поставить в очередь (например, не работает Redis), ошибка
    уходит вызывающему, а просьба не считается ожидающей — следующая попробует снова.
    """
    if not cache.add(LMS_PENDING_KEY, True, timeout=LMS_PENDING_SECONDS):
        return
    try:
        rescan_lms.apply_async(countdown=LMS_RESCAN_DELAY)
    except Exception:
        cache.delete(LMS_PENDING_KEY)
        raise


# Повторы нужны, только пока LMS занят сканированием. Если LMS недоступен, об этом
# остаётся запись в журнале. Число повторов проверяет сама задача, чтобы после последнего
# сделать запись в журнале, а не завершиться с MaxRetriesExceededError.
@shared_task(bind=True)
def rescan_lms(self: Task[[], None]) -> None:
    """Запускает в LMS сканирование изменений; о результате пишет в журнал.

    Адрес берётся из настроек в момент запуска, а не при постановке в очередь: за
    полминуты его могли изменить или стереть. Пустой адрес — LMS не подключён, и
    это не ошибка.

    Идущее сканирование не прерывается и не запускается заново: задача ждёт его конца,
    проверяя раз в минуту, и если LMS так и не освободился, отказывается с записью
    в журнале.
    """
    url = ServiceSettings.load().lms_url
    if url:
        try:
            if not is_scanning(url):
                start_rescan(url)
                record(
                    JournalAction.LMS_RESCAN,
                    message="LMS начал обновлять библиотеку — изменения скоро появятся в ней.",
                    details={"url": url},
                )
            elif self.request.retries < LMS_BUSY_RETRIES:
                raise self.retry(countdown=LMS_BUSY_RETRY_SECONDS, max_retries=LMS_BUSY_RETRIES)
            else:
                minutes = LMS_BUSY_RETRIES * LMS_BUSY_RETRY_SECONDS // 60
                record(
                    JournalAction.LMS_RESCAN,
                    message=(
                        f"LMS занят сканированием уже больше {minutes} минут — обновление "
                        f"не запущено: {_LATER}."
                    ),
                    details={"url": url, "busy": True},
                )
        except LmsError as e:
            record(
                JournalAction.LMS_RESCAN,
                message=f"{e} — {_LATER}.",
                details={"url": url, "error": str(e)},
            )
    cache.delete(LMS_PENDING_KEY)


# Число попыток не ограничено, так как коллекция может быть занята дольше, чем длятся
# три попытки по умолчанию.
@shared_task(bind=True, max_retries=None)
def sync_album_files(self: Task[[int], None], album_id: int) -> None:
    """Приводит папку и файлы альбома к записям в базе: имена по шаблону и теги.

    Ставится после правки альбома или трека. Альбома нет или он в корзине — делать
    нечего. Ошибка не роняет задачу: причина остаётся в журнале, а LMS в этом случае
    не обновляется.
    """
    with collection_lock() as acquired:
        if not acquired:
            raise self.retry(countdown=SYNC_RETRY_SECONDS)
        album = Album.objects.active().select_related("artist").filter(pk=album_id).first()
        if album is not None:
            _sync(album)


def _sync(album: Album) -> None:
    """Переименовывает файлы альбома, переписывает теги и просит LMS обновиться."""
    collection = Path(ServiceSettings.load().collection_path)
    old_path = album.path
    try:
        if relayout_album(album):
            record(
                JournalAction.FILES_MOVE,
                target=album,
                message=_move_message(old_path, album.path),
                details={"from": old_path, "to": album.path},
            )
        tracks = list(album.tracks.all())
        tags = album_tags(album)
        for track in tracks:
            write_tags(collection / track.path, tags[track.pk])
    except (OSError, LayoutError, TagWriteError, CoverError) as error:
        logger.exception("Не удалось обновить файлы альбома %s", album.pk)
        reason = getattr(error, "strerror", None) or str(error)
        record(
            JournalAction.ERROR,
            target=album,
            message=f"Не удалось обновить файлы альбома «{album.path}»: {reason.rstrip('.')}.",
            details={"path": album.path, "error": str(error)},
        )
        return
    record(
        JournalAction.TAGS_WRITE,
        target=album,
        message=f"Теги записаны в треки альбома «{album.path}»: {len(tracks)}.",
        details={"path": album.path, "tracks": len(tracks)},
    )
    # После «Дополнить» или правки номера диска число дисков исправляется вместе с тегами.
    discs = len({track.disc_number for track in tracks})
    if album.disc_total != discs:
        album.disc_total = discs
        album.save(update_fields=["disc_total", "updated_at"])
    request_lms_rescan()


def _move_message(old_path: str, new_path: str) -> str:
    if old_path == new_path:
        return f"Файлы в папке «{new_path}» переименованы по шаблону."
    return f"Папка альбома переименована: «{old_path}» → «{new_path}»."
