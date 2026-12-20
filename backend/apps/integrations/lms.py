"""Клиент Lyrion Music Server (LMS): запуск обновления библиотеки.

LMS стоит на отдельном стримере, который часто выключен, поэтому недоступный сервер
здесь обычное дело, а не авария: клиент не повторяет запросы и не ждёт долго, а просто
сообщает об ошибке. Что с ней делать, решает вызывающий.

Управление идёт через JSON-RPC: `POST {адрес}/jsonrpc.js`.
"""

from typing import Any

import httpx

# Стример в домашней сети: если он не ответил за несколько секунд, он выключен.
TIMEOUT = 5


class LmsError(Exception):
    """LMS недоступен или ответил не так; сообщение — для человека, с адресом сервера."""


def is_scanning(url: str) -> bool:
    """Идёт ли сейчас сканирование библиотеки.

    Args:
        url: Адрес LMS, например `http://nas.local:9000`.

    Returns:
        True, если LMS сканирует библиотеку.

    Raises:
        LmsError: LMS недоступен или ответил ошибкой.
    """
    result = _request(url, ["rescan", "?"])
    # Число приходит то целым, то строкой — зависит от версии сервера.
    return str(result.get("_rescan", 0)) == "1"


def start_rescan(url: str) -> None:
    """Запускает сканирование изменений в библиотеке.

    Просматриваются только новые, изменённые и удалённые файлы, а не вся
    библиотека заново — на большой коллекции это разница в часы.

    Args:
        url: Адрес LMS, например `http://nas.local:9000`.

    Raises:
        LmsError: LMS недоступен или ответил ошибкой.
    """
    _request(url, ["rescan"])


def _request(url: str, command: list[str]) -> dict[str, Any]:
    """Выполняет команду LMS и возвращает её результат."""
    endpoint = url.rstrip("/") + "/jsonrpc.js"
    body = {"id": 1, "method": "slim.request", "params": ["", command]}
    try:
        response = httpx.post(endpoint, json=body, timeout=TIMEOUT)
    except httpx.HTTPError as e:
        raise LmsError(f"LMS не отвечает по адресу {url}") from e
    if not response.is_success:
        raise LmsError(f"LMS по адресу {url} ответил ошибкой {response.status_code}")
    try:
        result = response.json()["result"]
    except ValueError, KeyError, TypeError:
        result = None
    if not isinstance(result, dict):
        raise LmsError(f"LMS по адресу {url} ответил непонятно")
    return result
