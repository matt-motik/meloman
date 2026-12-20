"""Блокировки между воркерами: общий кэш не даёт двум задачам делать одно и то же вместе."""

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager

from django.core.cache import cache
from django.utils import timezone

COLLECTION_LOCK_KEY = "core:collection:lock"
# Добавление альбома ограничено 35 минутами (см. `intake.tasks`); блокировка живёт чуть
# дольше, чтобы упавший воркер не держал очередь, а живой не потерял её раньше времени.
COLLECTION_LOCK_SECONDS = 40 * 60


@contextmanager
def cache_lock(key: str, seconds: int) -> Iterator[bool]:
    """Берёт блокировку по ключу на время блока.

    Если блокировка занята, она не ждёт и чужую не снимает. Если воркер упадёт
    с блокировкой в руках, она снимется сама через `seconds`.

    Args:
        key: Ключ в кэше.
        seconds: Сколько живёт блокировка, если её не снимут.

    Yields:
        True, если блокировка взята; False, если её держит кто-то другой.
    """
    acquired = cache.add(key, timezone.now(), timeout=seconds)
    try:
        yield acquired
    finally:
        if acquired:
            cache.delete(key)


def collection_lock() -> AbstractContextManager[bool]:
    """Блокировка «одна работа с файлами коллекции за раз».

    Добавление альбома и переименование его папки делят диск NAS и не должны идти
    одновременно: оба могут создать или занять одну и ту же папку.

    Returns:
        Менеджер контекста, который отдаёт True, если удалось взять блокировку.
    """
    return cache_lock(COLLECTION_LOCK_KEY, COLLECTION_LOCK_SECONDS)
