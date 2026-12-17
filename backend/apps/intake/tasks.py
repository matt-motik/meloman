"""Фоновые задачи приёмки: сканирование Incoming и разбор кандидатов."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta

from celery import shared_task
from django.core.cache import cache
from django.utils import timezone

from apps.core.models import ServiceSettings
from apps.intake.analysis import reset_stuck, run_analysis
from apps.intake.models import Candidate, CandidateStatus
from apps.intake.scanner import scan
from apps.users.models import User

logger = logging.getLogger(__name__)

# Разбор одного альбома — секунды; пять минут значат, что он завис.
ANALYSIS_TIME_LIMIT = 5 * 60

SCAN_LOCK_KEY = "intake:scan:lock"
LAST_SCAN_KEY = "intake:scan:last_started"
# Если воркер упадёт посреди сканирования, блокировка снимется сама.
SCAN_LOCK_SECONDS = 60 * 60


@contextmanager
def scan_lock() -> Iterator[bool]:
    """Блокировка «одно сканирование за раз»; отдаёт True, если удалось её взять."""
    acquired = cache.add(SCAN_LOCK_KEY, timezone.now(), timeout=SCAN_LOCK_SECONDS)
    try:
        yield acquired
    finally:
        if acquired:
            cache.delete(SCAN_LOCK_KEY)


def is_scan_running() -> bool:
    """Идёт ли сейчас сканирование."""
    return cache.get(SCAN_LOCK_KEY) is not None


def last_scan_started() -> datetime | None:
    """Когда последний раз начиналось сканирование."""
    started: datetime | None = cache.get(LAST_SCAN_KEY)
    return started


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
