"""Альбомы коллекции, похожие на кандидата: что уже лежит у этого исполнителя.

Сканер здесь ничего не решает. Он только показывает принимающему все издания
этого альбома, которые уже есть в коллекции, — японское и европейское, FLAC
16-44 и 24-192. Положить рядом, заменить, дополнить или отклонить — выбирает
человек.
"""

from dataclasses import dataclass

from django.contrib.postgres.search import TrigramSimilarity, TrigramWordSimilarity
from django.db.models import Q
from django.db.models.functions import Greatest, Lower

from apps.catalog.models import Album
from apps.intake.artists import find_in_dictionary
from apps.intake.models import Candidate, ProposalField
from apps.intake.releases import search_title

# Порог сходства названий. Ниже — уже другой альбом того же исполнителя.
TITLE_SIMILARITY = 0.5


@dataclass
class CollectionAlbum:
    """Альбом коллекции, похожий на кандидата.

    Attributes:
        id: ID альбома.
        artist: Исполнитель альбома.
        title: Название.
        year: Год первого издания.
        edition: Текст издания.
        release_year: Год этого издания.
        country: Страна издания.
        label: Лейбл.
        catalog_number: Каталожный номер.
        quality: Качество: «FLAC 24-96», «DSD64».
        path: Папка относительно Collection.
        similarity: Сходство названий, 0–1.
        same_release: Тот же релиз MusicBrainz, что отмечен у кандидата.
    """

    id: int
    artist: str
    title: str
    year: int | None
    edition: str
    release_year: int | None
    country: str
    label: str
    catalog_number: str
    quality: str
    path: str
    similarity: float
    same_release: bool


def collection_albums(candidate: Candidate) -> list[CollectionAlbum]:
    """Альбомы коллекции, похожие на кандидата, — по отмеченным исполнителю и альбому.

    Args:
        candidate: Разобранный кандидат.

    Returns:
        Похожие альбомы: тот же релиз MusicBrainz первым, дальше по сходству.
    """
    selected = dict(
        candidate.proposals.filter(
            is_selected=True,
            track__isnull=True,
            field__in=[ProposalField.ARTIST, ProposalField.ALBUM],
        ).values_list("field", "proposed_value")
    )
    release_id = str(candidate.musicbrainz_release_id) if candidate.musicbrainz_release_id else ""
    return albums_like(
        selected.get(ProposalField.ARTIST, candidate.detected_artist),
        selected.get(ProposalField.ALBUM, candidate.detected_album),
        release_id,
    )


def albums_like(artist: str, album: str, release_id: str = "") -> list[CollectionAlbum]:
    """Альбомы коллекции этого исполнителя с похожим названием.

    Исполнитель ищется в словаре по ключу: у одноимённых исполнителей
    показываются альбомы всех. Альбом с тем же релизом MusicBrainz попадает
    в список всегда, даже если название или написание исполнителя другое.

    Args:
        artist: Исполнитель кандидата.
        album: Название альбома кандидата.
        release_id: Отмеченный релиз MusicBrainz, если есть.

    Returns:
        Похожие альбомы не из корзины: тот же релиз первым, дальше по сходству и году.
    """
    match = find_in_dictionary(artist)
    artists = [match.artist] if match.artist else match.ambiguous or []
    title = search_title(album).lower()

    condition = Q()
    if artists and title:
        same_artist = Q(artist__in=artists)
        similar = Q(similarity__gte=TITLE_SIMILARITY) | Q(title__iexact=title)
        condition |= same_artist & similar
    if release_id:
        condition |= Q(musicbrainz_release_id=release_id)
    if not condition:
        return []

    albums = (
        Album.objects.active()
        .select_related("artist")
        # word_similarity находит «risk» и в «Risk (Remastered)»: в коллекции
        # издание иногда дописано прямо в название.
        .annotate(
            similarity=Greatest(
                TrigramSimilarity(Lower("title"), title),
                TrigramWordSimilarity(title, Lower("title")),
            )
        )
        .filter(condition)
    )
    result = [_to_item(album, release_id) for album in albums]
    # word_similarity даёт 1 и «Risk Live» — точное название без хвоста важнее.
    result.sort(
        key=lambda a: (
            not a.same_release,
            search_title(a.title).lower() != title,
            -a.similarity,
            a.year or 9999,
            a.title,
        )
    )
    return result


def _to_item(album: Album, release_id: str) -> CollectionAlbum:
    same = bool(release_id) and str(album.musicbrainz_release_id) == release_id
    return CollectionAlbum(
        id=album.pk,
        artist=str(album.artist),
        title=album.title,
        year=album.year,
        edition=album.edition,
        release_year=album.release_year,
        country=album.country,
        label=album.label,
        catalog_number=album.catalog_number,
        quality=album.quality,
        path=album.path,
        similarity=round(float(getattr(album, "similarity", 0.0)), 2),
        same_release=same,
    )
