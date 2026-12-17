"""Исполнитель кандидата: поиск в словаре, похожие имена и регистр.

Словарь — эталонные исполнители коллекции и их псевдонимы. Имя из тега
сравнивается с ними по «ключу»: без регистра, лишних пробелов, ведущего
«The», с «&» как «and» и без «feat. …». Так «BEATLES» и «The Beatles»
оказываются одним исполнителем, а выбор всё равно подтверждает человек.
"""

import re
from dataclasses import dataclass

from django.contrib.postgres.search import TrigramSimilarity
from django.db.models import Count, Q
from django.db.models.functions import Lower

from apps.catalog.models import Artist, ArtistAlias
from apps.core.models import CaseStyle

SIMILARITY_THRESHOLD = 0.4

_FEATURING = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+.*$", re.IGNORECASE)
_AMPERSAND = re.compile(r"\s*&\s*")
_LEADING_THE = re.compile(r"^the\s+")
# Римские цифры: «MCMXC», «II», «IV» — в названиях их не переписывают в «Ii».
_ROMAN = re.compile(r"^M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})$")
# Точка или косая черта внутри слова: «a.D.», «E.S.T.», «MD.45», «AC/DC».
_INNER_MARK = re.compile(r"[./]\w")
_FIRST_LETTER = re.compile(r"[^\W\d_]")


@dataclass
class DictionaryMatch:
    """Что нашлось в словаре по ключу имени.

    Attributes:
        artist: Эталон, если он ровно один.
        ambiguous: Несколько эталонов с тем же ключом — выбирает человек.
    """

    artist: Artist | None = None
    ambiguous: list[Artist] | None = None


@dataclass
class SimilarArtist:
    """Исполнитель из словаря, похожий на имя кандидата."""

    id: int
    name: str
    disambiguation: str
    album_count: int
    similarity: float


def artist_key(name: str) -> str:
    """Ключ для сравнения имён: «The Beatles» и «BEATLES» → «beatles».

    Args:
        name: Имя исполнителя как есть.

    Returns:
        Ключ: без регистра, лишних пробелов, ведущего «The» и «feat. …».
    """
    key = _FEATURING.sub("", name).casefold()
    key = _AMPERSAND.sub(" and ", key)
    key = " ".join(key.split())
    return _LEADING_THE.sub("", key)


def find_in_dictionary(name: str) -> DictionaryMatch:
    """Ищет эталон исполнителя по ключу имени среди эталонов и псевдонимов.

    Args:
        name: Имя из тега, CUE или папки.

    Returns:
        Один эталон, несколько одноимённых или ничего.
    """
    key = artist_key(name)
    if not key:
        return DictionaryMatch()
    found: dict[int, Artist] = {}
    for artist in Artist.objects.active():
        if artist_key(artist.name) == key:
            found[artist.pk] = artist
    aliases = ArtistAlias.objects.filter(artist__deleted_at__isnull=True).select_related("artist")
    for alias in aliases:
        if artist_key(alias.name) == key:
            found[alias.artist.pk] = alias.artist
    if len(found) == 1:
        return DictionaryMatch(artist=next(iter(found.values())))
    if found:
        return DictionaryMatch(ambiguous=sorted(found.values(), key=lambda a: a.pk))
    return DictionaryMatch()


def find_similar_artists(name: str, limit: int = 10) -> list[SimilarArtist]:
    """Исполнители словаря, похожие на имя: тот же ключ или близкое написание.

    Args:
        name: Имя исполнителя кандидата.
        limit: Сколько вариантов вернуть.

    Returns:
        Похожие исполнители, самые похожие первыми.
    """
    text = name.lower()
    best: dict[int, float] = {}
    by_name = (
        Artist.objects.active()
        .annotate(similarity=TrigramSimilarity(Lower("name"), text))
        .filter(similarity__gte=SIMILARITY_THRESHOLD)
        .values_list("pk", "similarity")
    )
    by_alias = (
        ArtistAlias.objects.filter(artist__deleted_at__isnull=True)
        .annotate(similarity=TrigramSimilarity(Lower("name"), text))
        .filter(similarity__gte=SIMILARITY_THRESHOLD)
        .values_list("artist_id", "similarity")
    )
    for pk, similarity in [*by_name, *by_alias]:
        best[pk] = max(best.get(pk, 0.0), similarity)
    match = find_in_dictionary(name)
    for artist in [match.artist] if match.artist else match.ambiguous or []:
        best[artist.pk] = 1.0

    artists = Artist.objects.filter(pk__in=best).annotate(
        album_count=Count("albums", filter=Q(albums__deleted_at__isnull=True))
    )
    result = [
        SimilarArtist(a.pk, a.name, a.disambiguation, a.album_count, round(best[a.pk], 2))
        for a in artists
    ]
    result.sort(key=lambda a: (-a.similarity, a.name))
    return result[:limit]


def style_artist(name: str, style: str) -> str:
    """Приводит имя нового исполнителя к стилю регистра из настроек.

    Args:
        name: Имя как в источнике.
        style: Стиль регистра (`CaseStyle`).

    Returns:
        Имя в нужном регистре; «McCartney», «AC/DC», «E.S.T.» не меняются.
    """
    # Слово заглавными в нормально написанном имени — аббревиатура: «BBC Symphony
    # Orchestra». Целиком заглавное имя («BEATLES») — испорченное, его приводим.
    return _apply_style(name, style, keep_caps=not name.isupper())


def style_title(title: str, style: str) -> str:
    """Приводит название альбома или трека к стилю — только явно испорченное.

    Меняется лишь название целиком в верхнем или нижнем регистре: «ONE VISION»,
    «one vision». «MCMXC a.D.» или «Sgt. Pepper's…» написаны так нарочно.

    Args:
        title: Название как в источнике.
        style: Стиль регистра (`CaseStyle`).

    Returns:
        Название в нужном регистре или как было.
    """
    if not (title.isupper() or title.islower()):
        return title
    return _apply_style(title, style)


def _apply_style(text: str, style: str, *, keep_caps: bool = False) -> str:
    if style == CaseStyle.AS_IS:
        return text
    words = text.split(" ")
    styled = [
        _style_word(word, style, first=index == 0, keep_caps=keep_caps)
        for index, word in enumerate(words)
    ]
    return " ".join(styled)


def _style_word(word: str, style: str, *, first: bool, keep_caps: bool) -> str:
    if _is_protected(word) or (keep_caps and word.isupper() and len(word) > 1):
        return word
    lowered = word.lower()
    if style == CaseStyle.TITLE or first:
        # Первая буква, а не первый символ: «(live)» → «(Live)».
        return _FIRST_LETTER.sub(lambda m: m.group().upper(), lowered, count=1)
    return lowered


def _is_protected(word: str) -> bool:
    letters = word.strip("()[]{}\"'«»,:;!?")
    if not letters:
        return True
    if _ROMAN.fullmatch(letters):
        return True
    if _INNER_MARK.search(letters):
        return True
    # «McCartney», «iPod»: заглавная не в начале рядом со строчными.
    return any(c.isupper() for c in letters[1:]) and any(c.islower() for c in letters)
