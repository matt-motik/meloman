"""Фоновые задачи каталога: обновление библиотеки в Lyrion Music Server."""

from celery import Task, shared_task
from django.core.cache import cache

from apps.audit.journal import record
from apps.audit.models import JournalAction
from apps.core.models import ServiceSettings
from apps.integrations.lms import LmsError, is_scanning, start_rescan

# Пауза перед обновлением: альбомы часто добавляют подряд, и одного сканирования
# хватит на все, которые успели появиться за это время.
LMS_RESCAN_DELAY = 30
# LMS может быть занят сканированием, и тогда новый запуск ему ни к чему: ждём конца.
LMS_BUSY_RETRY_SECONDS = 60
LMS_BUSY_RETRIES = 10

LMS_PENDING_KEY = "catalog:lms_rescan:pending"
# Пока ключ есть, новые запросы не ставят вторую задачу. Живёт дольше, чем задача
# может ждать, а если воркер её потеряет, ключ снимется сам и обновления не заблокируются навсегда.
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


# Повторы нужны, только пока LMS занят сканированием: недоступный LMS повторами не
# включить, о нём остаётся запись в журнале. Их число задача проверяет сама — чтобы
# после последнего написать в журнал, а не упасть с MaxRetriesExceededError.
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
