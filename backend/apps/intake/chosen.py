"""Итоговые значения кандидата: что в итоге выбрал человек по каждому полю.

Значение поля — отмеченный вариант. Не отмечен ни один — поле остаётся «как в файле»,
и берётся то, что в файле было. Раскладка по папкам, проверка подтверждения и запись
тегов спрашивают значения здесь, чтобы не расходиться в том, что считать выбором.
"""

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from apps.intake.models import Candidate, CandidateTrack, Proposal, ProposalField

# Год в «как в файле» бывает целой датой: «1965-03-01».
_YEAR = re.compile(r"(?<!\d)\d{4}(?!\d)")
_YEAR_RANGE = range(1000, 2101)


@dataclass(frozen=True)
class ChosenTrack:
    """Трек кандидата с итоговыми значениями полей.

    Attributes:
        id: ID трека кандидата.
        disc_number: Номер диска.
        track_number: Номер трека; None, если его не нашли.
        title: Название; пусто, если ни выбрано, ни в файле его нет.
        artist: Исполнитель трека.
        genre: Жанр трека.
        source: Трек кандидата: файл, формат и свойства звука.
    """

    id: int
    disc_number: int
    track_number: int | None
    title: str
    artist: str
    genre: str
    source: CandidateTrack


@dataclass(frozen=True)
class ChosenAlbum:
    """Альбом кандидата с итоговыми значениями полей.

    Attributes:
        artist: Имя исполнителя альбома: выбранный из словаря или новый.
        album: Название альбома.
        year: Год первого издания; None, если года нет или он не читается.
        genre: Жанр.
        edition: Издание.
        release_year: Год этого издания; None, если нет.
        country: Страна издания.
        label: Лейбл.
        catalog_number: Каталожный номер.
        tracks: Треки в порядке диска и номера.
    """

    artist: str
    album: str
    year: int | None
    genre: str
    edition: str
    release_year: int | None
    country: str
    label: str
    catalog_number: str
    tracks: tuple[ChosenTrack, ...]

    @property
    def has_names(self) -> bool:
        """Есть исполнитель, название альбома и название каждого трека."""
        return bool(self.artist and self.album and all(track.title for track in self.tracks))


def chosen_album(candidate: Candidate) -> ChosenAlbum:
    """Собирает итоговые значения кандидата.

    Читает варианты и треки одним запросом каждый — или берёт из `prefetch_related`,
    если кандидат загружен с ними.

    Args:
        candidate: Кандидат.

    Returns:
        Значения альбома и треков.
    """
    proposals: dict[tuple[int | None, str], list[Proposal]] = defaultdict(list)
    for proposal in candidate.proposals.all():
        proposals[proposal.track_id, proposal.field].append(proposal)

    def value(field: ProposalField, track: CandidateTrack | None = None) -> str:
        options = proposals[track.pk if track else None, field]
        selected = next((p for p in options if p.is_selected), None)
        return selected.proposed_value.strip() if selected is not None else file_value(options)

    artist = candidate.chosen_artist.name if candidate.chosen_artist else candidate.new_artist_name
    tracks = tuple(
        ChosenTrack(
            id=track.pk,
            disc_number=track.disc_number,
            track_number=track.track_number,
            title=value(ProposalField.TRACK_TITLE, track),
            artist=value(ProposalField.TRACK_ARTIST, track),
            genre=value(ProposalField.TRACK_GENRE, track),
            source=track,
        )
        for track in candidate.tracks.all()
    )
    return ChosenAlbum(
        artist=artist,
        album=value(ProposalField.ALBUM),
        year=_year(value(ProposalField.YEAR)),
        genre=value(ProposalField.GENRE),
        edition=value(ProposalField.EDITION),
        release_year=_year(value(ProposalField.RELEASE_YEAR)),
        country=value(ProposalField.COUNTRY),
        label=value(ProposalField.LABEL),
        catalog_number=value(ProposalField.CATALOG_NUMBER),
        tracks=tracks,
    )


def file_value(proposals: Iterable[Proposal]) -> str:
    """Значение поля «как в файле»: первое непустое среди вариантов этого поля.

    Args:
        proposals: Варианты одного поля — у каждого своё «сейчас в файле».

    Returns:
        Что в файле; пусто, если там ничего нет.
    """
    return next((p.current_value.strip() for p in proposals if p.current_value.strip()), "")


def _year(text: str) -> int | None:
    match = _YEAR.search(text)
    year = int(match.group()) if match else None
    return year if year in _YEAR_RANGE else None
