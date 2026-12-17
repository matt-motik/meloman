"""Издания из MusicBrainz: какие нашлись, какое отметить и что оно предлагает.

Выбор издания — за человеком. Разбор только отмечает подходящее:

- совпал каталожный номер — это почти наверняка то самое издание;
- иначе — первое с тем же числом треков. Это догадка: исполнитель и альбом
  у всех изданий одни, а год, страна и лейбл — свои, поэтому поля издания
  из такого варианта только предлагаются, но не отмечаются;
- иначе не отмечается ничего, и предложений из MusicBrainz нет: угадывать
  японское издание или европейское по длительностям мы не берёмся.
"""

import re
from dataclasses import dataclass, field
from string import capwords

from django.db import transaction

from apps.intake.models import Candidate, Proposal, ProposalField, ProposalSource
from apps.integrations.musicbrainz import (
    Release,
    ReleaseDetails,
    get_release,
    search_releases,
)

# Совпал каталожный номер — издание найдено, а не угадано.
MUSICBRAINZ_CATALOG_CONFIDENCE = 95
# Совпало только число треков: ниже тегов, но выше имён папки и файла.
MUSICBRAINZ_TRACKS_CONFIDENCE = 70
# Издание выбрал человек: дальше сопоставление точное.
CHOSEN_CONFIDENCE = 95

# Поля, которые у каждого издания свои.
EDITION_FIELDS = frozenset(
    {
        ProposalField.EDITION,
        ProposalField.RELEASE_YEAR,
        ProposalField.COUNTRY,
        ProposalField.LABEL,
        ProposalField.CATALOG_NUMBER,
    }
)

_YEAR = re.compile(r"(?:19|20)\d{2}")
_TAIL = re.compile(r"\s*[(\[{][^()\[\]{}]*[)\]}]\s*$")


@dataclass
class Marking:
    """Какое издание отмечено и почему.

    Attributes:
        release: Отмеченное издание или None.
        confidence: Достоверность предложений по нему.
        mismatch: Издание с тем же каталожным номером, но другим числом треков.
    """

    release: Release | None = None
    confidence: int = 0
    mismatch: Release | None = None


@dataclass
class Lookup:
    """Что нашлось в MusicBrainz для кандидата.

    Attributes:
        releases: Найденные издания — варианты для выбора.
        marking: Какое издание отмечено и почему.
        details: Подробности отмеченного издания.
    """

    releases: list[Release] = field(default_factory=list)
    marking: Marking = field(default_factory=Marking)
    details: ReleaseDetails | None = None

    @property
    def exact(self) -> bool:
        """Издание найдено по каталожному номеру: его поля издания можно отмечать."""
        return self.marking.confidence == MUSICBRAINZ_CATALOG_CONFIDENCE


def look_up(artist: str, album: str, catalog_number: str, track_count: int) -> Lookup:
    """Ищет издания альбома, отмечает подходящее и получает его подробности.

    Args:
        artist: Исполнитель — лучший из локальных вариантов.
        album: Название альбома.
        catalog_number: Каталожный номер из тегов или имени папки, если есть.
        track_count: Сколько треков у кандидата.

    Returns:
        Найденные издания и отмеченное.

    Raises:
        MusicBrainzError: MusicBrainz выключен или недоступен.
    """
    releases = search_releases(artist, search_title(album), catalog_number=catalog_number)
    marking = mark_release(releases, catalog_number, track_count)
    details = get_release(marking.release.id) if marking.release else None
    return Lookup(releases, marking, details)


def mark_release(releases: list[Release], catalog_number: str, track_count: int) -> Marking:
    """Отмечает издание по каталожному номеру или по числу треков.

    Номер засчитывается, только если и треков у издания столько же. Бывает, что
    в теги попал номер соседнего издания — того, что когда-то выбрали в
    MusicBrainz по привычке. Такое издание существует, номер совпадает идеально,
    но альбом не тот: тогда отмечаем по числу треков, как без номера.
    """
    mismatch = None
    if catalog_number:
        key = _catalog_key(catalog_number)
        for release in releases:
            if release.catalog_number and _catalog_key(release.catalog_number) == key:
                if release.track_count == track_count:
                    return Marking(release, MUSICBRAINZ_CATALOG_CONFIDENCE)
                mismatch = mismatch or release
    for release in releases:
        if release.track_count == track_count:
            return Marking(release, MUSICBRAINZ_TRACKS_CONFIDENCE, mismatch)
    return Marking(mismatch=mismatch)


def release_values(details: ReleaseDetails, track_count: int) -> tuple[dict[str, str], list[str]]:
    """Что издание предлагает для полей альбома и названий треков.

    Названия треков берутся, только если их столько же, сколько у кандидата:
    иначе непонятно, какой трек какому соответствует.

    Returns:
        Значения полей альбома (пустые пропущены) и названия треков по порядку.
    """
    release_year = _year(details.date)
    album = {
        ProposalField.ARTIST: details.artist,
        ProposalField.ALBUM: details.title,
        ProposalField.YEAR: _year(details.first_release_date) or release_year,
        ProposalField.RELEASE_YEAR: release_year,
        ProposalField.COUNTRY: details.country,
        ProposalField.LABEL: details.label,
        ProposalField.CATALOG_NUMBER: details.catalog_number,
        # Жанры в MusicBrainz пишут строчными: «heavy metal» → «Heavy Metal».
        ProposalField.GENRE: capwords(details.genre),
        ProposalField.EDITION: edition_text(details),
    }
    titles = [t.title for t in details.tracks] if len(details.tracks) == track_count else []
    return {name: value for name, value in album.items() if value}, titles


def edition_text(details: ReleaseDetails) -> str:
    """Издание одной строкой: «1999, Capitol Records, JP, TOCP-65272»."""
    parts = [_year(details.date), details.label, details.country, details.catalog_number]
    return ", ".join(part for part in parts if part)


def reselect_release(candidate: Candidate, release_id: str) -> None:
    """Пересобирает предложения MusicBrainz по изданию, которое выбрал человек.

    Старые предложения из MusicBrainz заменяются, новые не отмечаются: какое
    значение поля взять, по-прежнему решает принимающий.

    Args:
        candidate: Кандидат.
        release_id: MBID выбранного издания.

    Raises:
        MusicBrainzError: MusicBrainz выключен или недоступен.
    """
    details = get_release(release_id)
    tracks = list(candidate.tracks.all())
    album, titles = release_values(details, len(tracks))
    proposals = [
        Proposal(
            candidate=candidate,
            field=name,
            proposed_value=value,
            source=ProposalSource.MUSICBRAINZ,
            confidence=CHOSEN_CONFIDENCE,
        )
        for name, value in album.items()
    ]
    proposals += [
        Proposal(
            candidate=candidate,
            track=track,
            field=ProposalField.TRACK_TITLE,
            current_value=track.raw_tags.get("title", [""])[0],
            proposed_value=title,
            source=ProposalSource.MUSICBRAINZ,
            confidence=CHOSEN_CONFIDENCE,
        )
        for track, title in zip(tracks, titles, strict=False)
    ]
    with transaction.atomic():
        candidate.proposals.filter(source=ProposalSource.MUSICBRAINZ).delete()
        Proposal.objects.bulk_create(proposals)
        candidate.musicbrainz_release_id = release_id
        candidate.save(update_fields=["musicbrainz_release_id", "updated_at"])


def search_title(album: str) -> str:
    """Название для поиска — без хвостов в скобках: «Risk (1999 Toshiba, Japan)» → «Risk».

    В тегах издание часто дописано прямо в название, и с ним поиск не находит ничего.
    """
    title = album.strip()
    while (shorter := _TAIL.sub("", title)) and shorter != title:
        title = shorter
    return title


def _catalog_key(text: str) -> str:
    """Каталожный номер без пробелов, дефисов и регистра: «TOCP-65272» = «tocp 65272»."""
    return re.sub(r"[\s_\-.]", "", text).casefold()


def _year(text: str) -> str:
    match = _YEAR.search(text or "")
    return match.group() if match else ""
