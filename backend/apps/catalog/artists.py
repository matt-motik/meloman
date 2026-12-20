"""Что происходит вокруг исполнителя, когда его переименовали."""

from apps.catalog.keys import artist_key
from apps.catalog.models import Album, Artist, ArtistAlias, Track


def artist_album_ids(artist: Artist) -> set[int]:
    """Альбомы исполнителя, которые не в корзине: их файлам нужны новые теги.

    Args:
        artist: Исполнитель.

    Returns:
        ID альбомов.
    """
    return set(Album.objects.active().filter(artist=artist).values_list("pk", flat=True))


def rename_artist(artist: Artist, old_name: str) -> set[int]:
    """Подтягивает словарь и треки за новым именем исполнителя.

    Вызывается после сохранения исполнителя. Старое имя остаётся псевдонимом: по нему
    разбор и дальше узнаёт исполнителя. Псевдоним не нужен, если ключ имени не изменился
    («Beatles» → «The Beatles»: словарь и так считает их одним именем), и невозможен, если
    такое написание уже занято чьим-то псевдонимом.

    Исполнитель трека меняется, только если записан ровно старым именем: «Paul McCartney
    & Wings» в теге остаётся, как его написали.

    Args:
        artist: Исполнитель с новым именем.
        old_name: Имя до переименования.

    Returns:
        ID альбомов, чьи папки, файлы и теги надо привести к новому имени: альбомы
        исполнителя и альбомы треков, у которых изменился исполнитель. В корзине альбомы
        не учитываются, но исполнитель их треков меняется так же.
    """
    taken = ArtistAlias.objects.filter(name__iexact=old_name).exists()
    if artist_key(old_name) != artist.name_key and not taken:
        ArtistAlias.objects.create(artist=artist, name=old_name)

    tracks = Track.objects.filter(artist_links__artist=artist, artist_display=old_name)
    album_ids = artist_album_ids(artist)
    album_ids.update(
        tracks.filter(album__deleted_at__isnull=True).values_list("album_id", flat=True)
    )
    tracks.update(artist_display=artist.name)
    return album_ids
