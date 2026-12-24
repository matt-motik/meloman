"""Клиент MusicBrainz: поиск изданий альбома и подробности выбранного.

У MusicBrainz свои правила для клиентов, и их нарушение кончается блокировкой:

- в User-Agent — название программы, версия и контакт;
- не больше одного запроса в секунду с одного адреса. Воркеров несколько,
  поэтому очередь общая — через кэш (Redis);
- когда сервер перегружен, он отвечает 503: надо подождать и повторить.

Ответы кэшируются на сутки: повторный разбор того же альбома не требует запросов.
"""

import hashlib
from collections import Counter
from dataclasses import dataclass, field
from time import monotonic, sleep
from typing import Any

import httpx
from django.conf import settings
from django.core.cache import cache

TIMEOUT = 10
# Повторов после первой попытки: сервер часто занят по нескольку секунд.
RETRIES = 3
RETRY_PAUSE = 2
CACHE_SECONDS = 24 * 60 * 60
SEARCH_LIMIT = 10

# Очередь запросов: ключ живёт секунду, пока он есть — следующий запрос ждёт.
TURN_KEY = "musicbrainz:turn"
TURN_SECONDS = 1
TURN_WAIT_LIMIT = 30
TURN_POLL = 0.1

RELEASE_INCLUDES = "recordings+artist-credits+release-groups+labels+genres"


class MusicBrainzError(Exception):
    """MusicBrainz выключен, недоступен или ответил ошибкой."""


class ReleaseNotFoundError(MusicBrainzError):
    """Релиза с таким MBID в MusicBrainz нет: ошибка в запросе, а не в сервисе."""


@dataclass
class Release:
    """Издание альбома из поиска — один из вариантов для выбора.

    Attributes:
        id: MBID релиза.
        title: Название.
        artist: Исполнитель, как в MusicBrainz: «Simon & Garfunkel».
        country: Код страны: JP, US, XE (Европа).
        date: Дата выхода этого издания: «1999-08-18».
        label: Лейбл.
        catalog_number: Каталожный номер.
        track_count: Треков на всех дисках.
        disc_count: Сколько дисков.
        media: Носитель: «CD», «2×CD», «CD+DVD».
        release_group_id: MBID группы релиза — альбома как произведения.
        score: Насколько релиз подходит под запрос, 0–100.
    """

    id: str
    title: str
    artist: str = ""
    country: str = ""
    date: str = ""
    label: str = ""
    catalog_number: str = ""
    track_count: int = 0
    disc_count: int = 0
    media: str = ""
    release_group_id: str = ""
    score: int = 0


@dataclass
class ReleaseTrack:
    """Трек релиза."""

    disc: int
    number: int
    title: str
    length_ms: int | None = None
    artist: str = ""


@dataclass
class ReleaseDetails:
    """Подробности релиза для предложений по полям.

    Attributes:
        id: MBID релиза.
        title: Название.
        artist: Исполнитель альбома.
        artist_id: MBID исполнителя.
        artist_disambiguation: Уточнение для одноимённых исполнителей.
        date: Дата этого издания.
        first_release_date: Дата первого выпуска альбома (группы релиза).
        country: Код страны издания.
        label: Лейбл.
        catalog_number: Каталожный номер.
        genre: Жанр, за который в MusicBrainz больше всего голосов.
        tracks: Треки по порядку: диск, номер.
    """

    id: str
    title: str
    artist: str = ""
    artist_id: str = ""
    artist_disambiguation: str = ""
    date: str = ""
    first_release_date: str = ""
    country: str = ""
    label: str = ""
    catalog_number: str = ""
    genre: str = ""
    tracks: list[ReleaseTrack] = field(default_factory=list)


def search_releases(artist: str, album: str, *, catalog_number: str = "") -> list[Release]:
    """Ищет издания альбома.

    Каталожный номер — самый точный признак издания, поэтому если он известен,
    сначала поиск идёт по нему, а потом по исполнителю и названию.

    Args:
        artist: Исполнитель.
        album: Название альбома.
        catalog_number: Каталожный номер, если известен.

    Returns:
        До десяти изданий, самые подходящие первыми.

    Raises:
        MusicBrainzError: MusicBrainz выключен или недоступен.
    """
    queries = []
    if catalog_number:
        queries.append(f'catno:"{_escape(catalog_number)}"')
    if album:
        query = f'release:"{_escape(album)}"'
        if artist:
            query += f' AND artist:"{_escape(artist)}"'
        queries.append(query)

    found: dict[str, Release] = {}
    for query in queries:
        data = _get("release/", {"query": query, "limit": SEARCH_LIMIT})
        for item in data.get("releases", []):
            release = _release(item)
            found.setdefault(release.id, release)
    return list(found.values())[:SEARCH_LIMIT]


def get_release(release_id: str) -> ReleaseDetails:
    """Получает релиз с треками, группой релиза, лейблом и жанрами.

    Args:
        release_id: MBID релиза.

    Returns:
        Подробности релиза.

    Raises:
        MusicBrainzError: MusicBrainz выключен, недоступен или релиза нет.
    """
    data = _get(f"release/{release_id}", {"inc": RELEASE_INCLUDES})
    group = data.get("release-group") or {}
    label, catalog_number = _label_info(data)
    artist = (data.get("artist-credit") or [{}])[0].get("artist") or {}
    # Жанры обычно отмечают у альбома в целом, у конкретного издания их мало.
    genres = group.get("genres") or data.get("genres") or []
    tracks = [
        ReleaseTrack(
            disc=medium.get("position") or 1,
            number=track.get("position") or 0,
            title=track.get("title", ""),
            length_ms=track.get("length"),
            artist=_credit(track.get("artist-credit")),
        )
        for medium in data.get("media", [])
        for track in medium.get("tracks", [])
    ]
    return ReleaseDetails(
        id=data["id"],
        title=data.get("title", ""),
        artist=_credit(data.get("artist-credit")),
        artist_id=artist.get("id", ""),
        artist_disambiguation=artist.get("disambiguation", ""),
        date=data.get("date", ""),
        first_release_date=group.get("first-release-date", ""),
        country=data.get("country", ""),
        label=label,
        catalog_number=catalog_number,
        genre=_top_genre(genres),
        tracks=tracks,
    )


def user_agent() -> str:
    """User-Agent для внешних сервисов: программа, версия и контакт."""
    return f"Meloman/{settings.VERSION} ( {settings.MUSICBRAINZ_CONTACT} )"


def _get(path: str, params: dict[str, Any]) -> dict[str, Any]:
    """GET к API с кэшем, общей очередью и повторами при перегрузке."""
    if not settings.MUSICBRAINZ_ENABLED:
        raise MusicBrainzError("Поиск в MusicBrainz выключен в настройках.")
    url = settings.MUSICBRAINZ_URL.rstrip("/") + "/" + path
    params = {**params, "fmt": "json"}
    key = "musicbrainz:" + hashlib.sha256(f"{url}?{sorted(params.items())}".encode()).hexdigest()
    cached: dict[str, Any] | None = cache.get(key)
    if cached is not None:
        return cached

    headers = {"User-Agent": user_agent(), "Accept": "application/json"}
    problem = ""
    for attempt in range(1, RETRIES + 2):
        _wait_turn()
        try:
            response = httpx.get(url, params=params, headers=headers, timeout=TIMEOUT)
        except httpx.HTTPError as e:
            problem = f"нет связи ({type(e).__name__})"
        else:
            if response.status_code == httpx.codes.OK:
                data: dict[str, Any] = response.json()
                cache.set(key, data, timeout=CACHE_SECONDS)
                return data
            if response.status_code == httpx.codes.NOT_FOUND:
                raise ReleaseNotFoundError("В MusicBrainz такого релиза нет.")
            if response.status_code != httpx.codes.SERVICE_UNAVAILABLE:
                raise MusicBrainzError(f"MusicBrainz ответил ошибкой {response.status_code}.")
            problem = "сервер перегружен"
        if attempt <= RETRIES:
            sleep(RETRY_PAUSE * attempt)
    raise MusicBrainzError(f"MusicBrainz недоступен: {problem}.")


def _wait_turn() -> None:
    """Ждёт своей очереди: не больше одного запроса в секунду на все процессы."""
    deadline = monotonic() + TURN_WAIT_LIMIT
    while not cache.add(TURN_KEY, True, timeout=TURN_SECONDS):
        if monotonic() > deadline:
            raise MusicBrainzError("MusicBrainz недоступен: очередь запросов не освободилась.")
        sleep(TURN_POLL)


def _escape(text: str) -> str:
    # Внутри кавычек в запросе Lucene особые только сами кавычки и обратная косая.
    return text.replace("\\", "\\\\").replace('"', '\\"')


def _release(item: dict[str, Any]) -> Release:
    label, catalog_number = _label_info(item)
    media = item.get("media") or []
    return Release(
        id=item["id"],
        title=item.get("title", ""),
        artist=_credit(item.get("artist-credit")),
        country=item.get("country", ""),
        date=item.get("date", ""),
        label=label,
        catalog_number=catalog_number,
        track_count=item.get("track-count") or 0,
        disc_count=len(media),
        media=_media(media),
        release_group_id=(item.get("release-group") or {}).get("id", ""),
        score=item.get("score") or 0,
    )


def _credit(credits: list[dict[str, Any]] | None) -> str:
    """Исполнитель одной строкой: «Daft Punk feat. Pharrell Williams»."""
    return "".join(c.get("name", "") + c.get("joinphrase", "") for c in credits or []).strip()


def _label_info(item: dict[str, Any]) -> tuple[str, str]:
    """Лейбл и каталожный номер — первые, где они указаны."""
    label = catalog_number = ""
    for info in item.get("label-info") or []:
        label = label or ((info.get("label") or {}).get("name") or "")
        number = info.get("catalog-number") or ""
        # «none» в MusicBrainz значит, что номера у издания нет совсем.
        if number.strip("[]").casefold() != "none":
            catalog_number = catalog_number or number
    return label, catalog_number


def _media(media: list[dict[str, Any]]) -> str:
    """Носитель: «CD», «2×CD», «CD+DVD»."""
    counts = Counter(m.get("format") or "?" for m in media)
    return "+".join(name if count == 1 else f"{count}×{name}" for name, count in counts.items())


def _top_genre(genres: list[dict[str, Any]]) -> str:
    if not genres:
        return ""
    best = max(genres, key=lambda g: g.get("count") or 0)
    name: str = best.get("name", "")
    return name
