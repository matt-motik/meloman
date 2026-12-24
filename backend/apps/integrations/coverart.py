"""Клиент Cover Art Archive: передняя обложка издания MusicBrainz.

Архив отвечает по MBID того же издания, что выбрано в MusicBrainz. При разборе клиент
находит только адреса: большую картинку — для записи в коллекцию и среднюю — для
предпросмотра. Скачивается картинка один раз, когда альбом добавляют в коллекцию.
"""

from dataclasses import dataclass

import httpx
from django.conf import settings

from apps.integrations.musicbrainz import user_agent

TIMEOUT = 5
# Картинка весит сотни килобайт, а архив отдаёт её не быстро.
DOWNLOAD_TIMEOUT = 30
FULL_SIZE = "1200"
PREVIEW_SIZE = "500"


class CoverArtError(Exception):
    """Cover Art Archive недоступен или ответил непонятно; сообщение — для человека."""


@dataclass
class CoverArt:
    """Передняя обложка издания.

    Attributes:
        url: Адрес картинки для записи в коллекцию.
        preview_url: Адрес картинки поменьше — для показа в карточке.
    """

    url: str
    preview_url: str


def front_cover(release_id: str) -> CoverArt | None:
    """Находит переднюю обложку издания.

    Args:
        release_id: MBID издания.

    Returns:
        Адреса обложки или None: у издания обложки нет или MusicBrainz выключен,
        а вместе с ним и Cover Art Archive.

    Raises:
        CoverArtError: Архив не ответил или ответ не разобрать.
    """
    if not settings.MUSICBRAINZ_ENABLED:
        return None
    url = f"{settings.COVERART_URL.rstrip('/')}/release/{release_id}/"
    try:
        # Архив отвечает перенаправлением на список картинок, поэтому `follow_redirects`.
        response = httpx.get(
            url,
            headers={"User-Agent": user_agent(), "Accept": "application/json"},
            timeout=TIMEOUT,
            follow_redirects=True,
        )
    except httpx.HTTPError as e:
        raise CoverArtError(f"Cover Art Archive недоступен: нет связи ({type(e).__name__}).") from e
    if response.status_code == httpx.codes.NOT_FOUND:
        return None
    if response.status_code != httpx.codes.OK:
        raise CoverArtError(f"Cover Art Archive ответил ошибкой {response.status_code}.")
    try:
        images = response.json()["images"]
        front = next((image for image in images if image.get("front")), None)
        if front is None:
            return None
        thumbnails = front.get("thumbnails", {})
        return CoverArt(
            _https(thumbnails.get(FULL_SIZE, front["image"])),
            _https(thumbnails.get(PREVIEW_SIZE, front["image"])),
        )
    except (ValueError, KeyError, TypeError) as e:
        raise CoverArtError("Cover Art Archive ответил непонятно.") from e


def download(url: str) -> bytes:
    """Скачивает картинку обложки.

    Args:
        url: Адрес картинки из `CoverArt.url`.

    Returns:
        Байты картинки.

    Raises:
        CoverArtError: Архив не ответил или ответил ошибкой.
    """
    try:
        response = httpx.get(
            url,
            headers={"User-Agent": user_agent()},
            timeout=DOWNLOAD_TIMEOUT,
            follow_redirects=True,
        )
    except httpx.HTTPError as e:
        raise CoverArtError(f"Cover Art Archive недоступен: нет связи ({type(e).__name__}).") from e
    if response.status_code != httpx.codes.OK:
        raise CoverArtError(f"Cover Art Archive ответил ошибкой {response.status_code}.")
    return response.content


def _https(url: str) -> str:
    # Архив отдаёт адреса с http://, а на сайте с https браузер блокирует смешанное содержимое.
    return url.replace("http://", "https://", 1)
