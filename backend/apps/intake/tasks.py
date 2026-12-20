"""Фоновые задачи приёмки: сканирование Incoming, разбор, корзина и добавление в коллекцию."""

import logging
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import asdict
from datetime import datetime, timedelta
from typing import Any

from celery import Task, shared_task
from django.core.cache import cache
from django.utils import timezone

from apps.audit.journal import record
from apps.audit.models import JournalAction
from apps.core.models import ServiceSettings
from apps.intake.adding import add_candidate
from apps.intake.analysis import reset_stuck, run_analysis
from apps.intake.models import Candidate, CandidateStatus
from apps.intake.scanner import scan
from apps.intake.trash import move_to_trash
from apps.users.models import User

logger = logging.getLogger(__name__)

# Разбор одного альбома — секунды; пять минут значат, что он завис.
ANALYSIS_TIME_LIMIT = 5 * 60

SCAN_LOCK_KEY = "intake:scan:lock"
LAST_SCAN_KEY = "intake:scan:last_started"
LAST_RESULT_KEY = "intake:scan:last_result"
# Если воркер упадёт посреди сканирования, блокировка снимется сама.
SCAN_LOCK_SECONDS = 60 * 60

ADDING_LOCK_KEY = "intake:adding:lock"
# Добавление ограничено 35 минутами; блокировка живёт чуть дольше, чтобы упавший
# воркер не держал очередь, а живой не потерял её раньше времени.
ADDING_SOFT_LIMIT = 30 * 60
ADDING_TIME_LIMIT = 35 * 60
ADDING_LOCK_SECONDS = 40 * 60
ADDING_RETRY_SECONDS = 30


@contextmanager
def _lock(key: str, seconds: int) -> Iterator[bool]:
    acquired = cache.add(key, timezone.now(), timeout=seconds)
    try:
        yield acquired
    finally:
        if acquired:
            cache.delete(key)


def scan_lock() -> AbstractContextManager[bool]:
    """Блокировка «одно сканирование за раз»; отдаёт True, если удалось её взять."""
    return _lock(SCAN_LOCK_KEY, SCAN_LOCK_SECONDS)


def adding_lock() -> AbstractContextManager[bool]:
    """Блокировка «одно добавление за раз»; отдаёт True, если удалось её взять."""
    return _lock(ADDING_LOCK_KEY, ADDING_LOCK_SECONDS)


def is_scan_running() -> bool:
    """Идёт ли сейчас сканирование."""
    return cache.get(SCAN_LOCK_KEY) is not None


def last_scan_started() -> datetime | None:
    """Когда последний раз начиналось сканирование."""
    started: datetime | None = cache.get(LAST_SCAN_KEY)
    return started


def last_scan_result() -> dict[str, Any] | None:
    """Итог последнего сканирования: когда закончилось и что нашло.

    Returns:
        `finished_at`, `completed` (False — папки Incoming не было) и `summary`
        с итогами, или None, если сканирований ещё не было.
    """
    result: dict[str, Any] | None = cache.get(LAST_RESULT_KEY)
    return result


@shared_task
def scan_incoming(user_id: int | None = None) -> None:
    """Сканирует Incoming. `user_id` — кто запустил; None — расписание."""
    with scan_lock() as acquired:
        if not acquired:
            logger.info("Сканирование уже идёт, повторный запуск пропущен")
            return
        cache.set(LAST_SCAN_KEY, timezone.now(), timeout=None)
        user = User.objects.filter(pk=user_id).first() if user_id else None
        summary = scan(user)
        # Итог нужен экрану очереди, а журнал искать по нему неудобно.
        result = {
            "finished_at": timezone.now(),
            "completed": summary is not None,
            "summary": asdict(summary) if summary else None,
        }
        cache.set(LAST_RESULT_KEY, result, timeout=None)
        logger.info(summary.message() if summary else "Сканирование не выполнено")
    queue_analysis()


def queue_analysis() -> None:
    """Ставит в очередь разбор всех кандидатов, которые его ждут."""
    reset_stuck()
    waiting = Candidate.objects.filter(status=CandidateStatus.NEW).values_list("pk", flat=True)
    for candidate_id in waiting:
        analyze_candidate.delay(candidate_id)


# Без автоповторов: упавший разбор повторит человек или изменение папки.
@shared_task(soft_time_limit=ANALYSIS_TIME_LIMIT, time_limit=ANALYSIS_TIME_LIMIT + 60)
def analyze_candidate(candidate_id: int) -> None:
    """Разбирает одного кандидата."""
    run_analysis(candidate_id)


# Без автоповторов: если не вышло (нет прав, диск занят), повтор только навредит —
# ошибка в журнале, папка остаётся на месте, и её покажет следующее сканирование.
@shared_task
def move_rejected(candidate_id: int) -> None:
    """Переносит папку отклонённого кандидата в корзину."""
    candidate = Candidate.objects.filter(pk=candidate_id, status=CandidateStatus.REJECTED).first()
    if candidate is None:
        return
    folder = candidate.path or "Incoming"
    try:
        trash_path = move_to_trash(candidate)
    except OSError as e:
        logger.exception("Не удалось перенести в корзину кандидата %s", candidate_id)
        record(
            JournalAction.ERROR,
            target=candidate,
            message=f"Не удалось перенести «{folder}» в корзину: {e.strerror or e}.",
            details={"path": candidate.path},
        )
        return
    if trash_path is None:
        record(
            JournalAction.FILES_MOVE,
            target=candidate,
            message=f"Папки «{folder}» уже нет в Incoming — переносить в корзину нечего.",
        )
        return
    Candidate.objects.filter(pk=candidate_id).update(trash_path=trash_path)
    record(
        JournalAction.FILES_MOVE,
        target=candidate,
        message=f"Перенесено в корзину: «{folder}» → «{trash_path}».",
        details={"from": candidate.path, "to": trash_path},
    )


# Задача ставится в очередь заново, если воркер погиб на полпути (`acks_late`
# и `reject_on_worker_lost`): `add_candidate` умеет продолжить с бэкапа или откатиться.
@shared_task(
    bind=True,
    acks_late=True,
    reject_on_worker_lost=True,
    soft_time_limit=ADDING_SOFT_LIMIT,
    time_limit=ADDING_TIME_LIMIT,
)
def add_to_collection(self: Task[[int], None], candidate_id: int) -> None:
    """Добавляет принятый альбом в коллекцию: бэкап, нарезка, теги, перенос, записи в базе.

    Альбомы добавляются по одному: они делят диск NAS, а два добавления одновременно
    могли бы создать одного нового исполнителя дважды. Занято — задача ждёт и пробует снова.
    """
    with adding_lock() as acquired:
        if not acquired:
            raise self.retry(countdown=ADDING_RETRY_SECONDS, max_retries=None)
        add_candidate(candidate_id)


@shared_task
def scan_tick() -> None:
    """Запускает сканирование, если по расписанию из настроек подошло время."""
    interval = ServiceSettings.load().scan_interval_minutes
    if not interval:
        return
    started = last_scan_started()
    if started and timezone.now() - started < timedelta(minutes=interval):
        return
    scan_incoming.delay()
