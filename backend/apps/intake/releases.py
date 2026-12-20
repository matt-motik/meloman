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
from dataclasses import asdict, dataclass, field
from string import capwords
from typing import Any

from django.db import transaction

from apps.audit.journal import record
from apps.audit.models import JournalAction
from apps.intake import workflow
from apps.intake.covers import replace_archive
from apps.intake.models import Candidate, Proposal, ProposalField, ProposalSource
from apps.integrations.coverart import CoverArt, CoverArtError, front_cover
from apps.integrations.musicbrainz import (
    Release,
    ReleaseDetails,
    get_release,
    search_releases,
)
from apps.users.models import User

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
        """Издание найдено по номеру или выбрано человеком: его поля издания можно отмечать."""
        return self.marking.confidence in (MUSICBRAINZ_CATALOG_CONFIDENCE, CHOSEN_CONFIDENCE)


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


def look_up_chosen(
    release_id: str, artist: str, album: str, catalog_number: str, track_count: int
) -> Lookup:
    """Как `look_up`, но издание уже выбрал человек — оно и остаётся отмеченным.

    Поиск всё равно идёт: список изданий в карточке обновляется. Если выбранное
    нашлось в своём поиске человека, а не в поиске разбора, оно дописывается в список.

    Raises:
        MusicBrainzError: MusicBrainz выключен или недоступен.
    """
    releases = search_releases(artist, search_title(album), catalog_number=catalog_number)
    details = get_release(release_id)
    chosen = next((r for r in releases if r.id == details.id), None)
    if chosen is None:
        chosen = release_of(details)
        releases = [*releases, chosen]
    # Отметку по правилам не берём, но предупреждение о чужом номере в тегах — да.
    mismatch = mark_release(releases, catalog_number, track_count).mismatch
    return Lookup(releases, Marking(chosen, CHOSEN_CONFIDENCE, mismatch), details)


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
    значение поля взять, по-прежнему решает принимающий. Обложка из Cover Art
    Archive берётся у нового издания.

    Args:
        candidate: Кандидат.
        release_id: MBID выбранного издания.

    Raises:
        MusicBrainzError: MusicBrainz выключен или недоступен.
    """
    details = get_release(release_id)
    archive = _archive_cover(details.id)
    with transaction.atomic():
        _apply_release(candidate, details, archive)


def choose_release(candidate: Candidate, user: User, release_id: str) -> None:
    """Принимающий выбирает издание MusicBrainz — из найденных или из своего поиска.

    Варианты MusicBrainz пересобираются по выбранному изданию. Выбор человека по
    другим источникам не трогается. Если же поле было взято из MusicBrainz, оно
    остаётся взятым из MusicBrainz — уже из нового издания: человек выбрал
    «как в MusicBrainz», а сменил только само издание. Издание из ручного поиска
    добавляется к найденным, чтобы его было видно в карточке.

    Args:
        candidate: Кандидат в работе у этого человека.
        user: Кто выбирает.
        release_id: MBID издания.

    Raises:
        NotAllowedError: Нет права или кандидат у другого человека.
        WrongStatusError: Кандидат не в работе.
        ReleaseNotFoundError: Такого издания в MusicBrainz нет.
        MusicBrainzError: MusicBrainz выключен или недоступен.
    """
    workflow.ensure_editable(candidate, user)
    # Сеть — до транзакции: очередь запросов к MusicBrainz может ждать секунды.
    details = get_release(release_id)
    archive = _archive_cover(details.id)
    with transaction.atomic():
        locked = (
            Candidate.objects.select_for_update(of=("self",))
            .select_related("taken_by")
            .get(pk=candidate.pk)
        )
        workflow.ensure_editable(locked, user)
        before = str(locked.musicbrainz_release_id or "")
        if before == details.id:
            # То же издание, что отметил разбор, но теперь его выбрал человек:
            # повторный разбор должен его оставить.
            if not locked.musicbrainz_release_chosen:
                locked.musicbrainz_release_chosen = True
                locked.save(update_fields=["musicbrainz_release_chosen", "updated_at"])
            return
        taken = set(
            locked.proposals.filter(
                source=ProposalSource.MUSICBRAINZ, is_selected=True
            ).values_list("field", "track_id")
        )
        _apply_release(locked, details, archive)
        for field_name, track_id in taken:
            locked.proposals.filter(
                source=ProposalSource.MUSICBRAINZ, field=field_name, track_id=track_id
            ).update(is_selected=True)

        known = {release["id"] for release in locked.musicbrainz_releases}
        if details.id not in known:
            locked.musicbrainz_releases = [*locked.musicbrainz_releases, release_variant(details)]
            locked.save(update_fields=["musicbrainz_releases", "updated_at"])
        record(
            JournalAction.CANDIDATE_EDIT,
            user=user,
            target=locked,
            message=(
                f"Издание MusicBrainz: {_describe(locked.musicbrainz_releases, before)} → "
                f"{_describe(locked.musicbrainz_releases, details.id)}."
            ),
            details={"field": "musicbrainz_release", "before": before or None, "after": details.id},
        )
    candidate.refresh_from_db()


def release_variant(details: ReleaseDetails) -> dict[str, Any]:
    """Издание в том виде, в каком варианты изданий лежат у кандидата."""
    return asdict(release_of(details))


def release_of(details: ReleaseDetails) -> Release:
    """Издание как вариант для выбора — по его подробностям, без поиска."""
    return Release(
        id=details.id,
        title=details.title,
        artist=details.artist,
        country=details.country,
        date=details.date,
        label=details.label,
        catalog_number=details.catalog_number,
        track_count=len(details.tracks),
        disc_count=len({track.disc for track in details.tracks}),
    )


def _archive_cover(release_id: str) -> CoverArt | None:
    """Обложка нового издания. Архив не ответил — считаем, что обложки нет: выбору это не помеха."""
    try:
        return front_cover(release_id)
    except CoverArtError:
        return None


def _apply_release(candidate: Candidate, details: ReleaseDetails, archive: CoverArt | None) -> None:
    """Заменяет варианты MusicBrainz вариантами выбранного издания, без отметок.

    Обложка Cover Art Archive тоже берётся у нового издания.
    """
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
    candidate.proposals.filter(source=ProposalSource.MUSICBRAINZ).delete()
    Proposal.objects.bulk_create(proposals)
    replace_archive(candidate, archive)
    candidate.musicbrainz_release_id = details.id
    candidate.musicbrainz_release_chosen = True
    candidate.save(
        update_fields=[
            "musicbrainz_release_id",
            "musicbrainz_release_chosen",
            "cover_choice",
            "updated_at",
        ]
    )


def search_title(album: str) -> str:
    """Название для поиска — без хвостов в скобках: «Risk (1999 Toshiba, Japan)» → «Risk».

    В тегах издание часто дописано прямо в название, и с ним поиск не находит ничего.
    """
    title = album.strip()
    while (shorter := _TAIL.sub("", title)) and shorter != title:
        title = shorter
    return title


def _describe(releases: list[dict[str, Any]], release_id: str) -> str:
    """Издание для журнала: «Risk (1999, JP, TOCP-65272)», а неизвестное — по MBID."""
    if not release_id:
        return "не выбрано"
    found = next((r for r in releases if r["id"] == release_id), None)
    if found is None:
        return release_id
    parts = [_year(found["date"]), found["country"], found["catalog_number"]]
    edition = ", ".join(part for part in parts if part)
    return f"«{found['title']}» ({edition})" if edition else f"«{found['title']}»"


def _catalog_key(text: str) -> str:
    """Каталожный номер без пробелов, дефисов и регистра: «TOCP-65272» = «tocp 65272»."""
    return re.sub(r"[\s_\-.]", "", text).casefold()


def _year(text: str) -> str:
    match = _YEAR.search(text or "")
    return match.group() if match else ""
