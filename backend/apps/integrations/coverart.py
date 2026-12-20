"""Клиент Cover Art Archive: передняя обложка издания MusicBrainz.

Архив отвечает по MBID того же издания, что выбрано в MusicBrainz. Самих картинок
клиент не качает, только находит адреса: большую — для записи в коллекцию и
среднюю — для предпросмотра.
"""

from dataclasses import dataclass

import httpx
from django.conf import settings

from apps.integrations.musicbrainz import user_agent

TIMEOUT = 5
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
        # Архив отвечает перенаправлением на список картинок, поэтому следуем за ним.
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


def _https(url: str) -> str:
    # Архив отдаёт адреса с http://, а сайт открыт по https: смешанное содержимое браузер режет.
    return url.replace("http://", "https://", 1)
