"""Что происходит вокруг исполнителя, когда его переименовали или слили с другим."""

from apps.catalog.files import layout_problems
from apps.catalog.keys import artist_key
from apps.catalog.models import Album, Artist, ArtistAlias, Track, TrackArtist
from apps.intake.models import Candidate


def artist_album_ids(artist: Artist) -> set[int]:
    """Альбомы исполнителя, которые не в корзине: их файлам нужны новые теги.

    Args:
        artist: Исполнитель.

    Returns:
        ID альбомов.
    """
    return set(Album.objects.active().filter(artist=artist).values_list("pk", flat=True))


def add_alias(artist: Artist, name: str) -> None:
    """Запоминает написание как псевдоним исполнителя: по нему разбор и дальше его узнает.

    Псевдоним не нужен, если ключ написания не отличается от ключа имени исполнителя
    («Beatles» → «The Beatles»: словарь и так считает их одним именем), и невозможен,
    если такое написание уже занято чьим-то псевдонимом.

    Args:
        artist: Исполнитель с актуальным именем.
        name: Написание, которое надо запомнить.
    """
    taken = ArtistAlias.objects.filter(name__iexact=name).exists()
    if artist_key(name) != artist.name_key and not taken:
        ArtistAlias.objects.create(artist=artist, name=name)


def replace_display(artist: Artist, old_name: str, new_name: str) -> set[int]:
    """Меняет исполнителя трека, записанного строкой, с `old_name` на `new_name`.

    Меняются только треки исполнителя и только запись ровно `old_name`: «Paul McCartney
    & Wings» в теге остаётся, как его написали.

    Args:
        artist: Исполнитель, чьи треки правятся.
        old_name: Как исполнитель записан сейчас.
        new_name: Как его записать.

    Returns:
        ID альбомов не в корзине, у чьих треков запись изменилась.
    """
    tracks = Track.objects.filter(artist_links__artist=artist, artist_display=old_name)
    album_ids = set(
        tracks.filter(album__deleted_at__isnull=True).values_list("album_id", flat=True)
    )
    tracks.update(artist_display=new_name)
    return album_ids


def rename_artist(artist: Artist, old_name: str) -> set[int]:
    """Подтягивает словарь и треки за новым именем исполнителя.

    Вызывается после сохранения исполнителя. Старое имя остаётся псевдонимом, если оно
    нужно (см. `add_alias`), а исполнитель трека меняется на новое имя, если был записан
    ровно старым (см. `replace_display`).

    Args:
        artist: Исполнитель с новым именем.
        old_name: Имя до переименования.

    Returns:
        ID альбомов, чьи папки, файлы и теги надо привести к новому имени: альбомы
        исполнителя и альбомы треков, у которых изменился исполнитель. В корзине альбомы
        не учитываются, но исполнитель их треков меняется так же.
    """
    add_alias(artist, old_name)
    return artist_album_ids(artist) | replace_display(artist, old_name, artist.name)


def merge_problems(source: Artist, target: Artist) -> list[str]:
    """Что мешает слить исполнителя с эталоном: проверяется до записи в базу.

    Слияние не решает такое само, а отказывает: человек сначала разбирается с альбомами.
    Альбомы в корзине не мешают, места в коллекции они не занимают.

    Args:
        source: Исполнитель, который сливается.
        target: Эталон, к которому всё переходит.

    Returns:
        Сообщения для человека, без повторов; пусто — сливать можно.
    """
    problems: list[str] = []
    for album in Album.objects.active().filter(artist=source):
        twin = Album.objects.active().filter(
            artist=target,
            title__iexact=album.title,
            edition=album.edition,
            quality=album.quality,
        )
        if twin.exists():
            problems.append(f"У «{target}» уже есть «{album.title}» с тем же изданием и качеством.")
        else:
            # Раскладка берёт имя из исполнителя альбома: эталон подставляется без сохранения.
            album.artist = target
            problems += layout_problems(album)
    return list(dict.fromkeys(problems))


def merge_artists(source: Artist, target: Artist) -> set[int]:
    """Переносит всё, что принадлежит исполнителю, на эталон и удаляет исполнителя.

    Вызывается в транзакции и после `merge_problems`: сама ничего не проверяет. К эталону
    переходят все альбомы, и из корзины тоже, иначе исполнителя не удалить; связи с треками
    (с тем же местом в списке исполнителей трека), псевдонимы и выбор исполнителя
    у кандидатов во Входящих. Имя слитого исполнителя становится псевдонимом эталона,
    а исполнитель трека, записанный ровно этим именем, меняется на имя эталона.

    Args:
        source: Исполнитель, который сливается; после вызова удалён.
        target: Эталон.

    Returns:
        ID альбомов, чьи папки, файлы и теги надо привести к имени эталона: перешедшие
        альбомы не из корзины и альбомы треков, у которых изменился исполнитель.
    """
    # Треки находятся по связи со слитым исполнителем, поэтому строка меняется до её переноса.
    album_ids = artist_album_ids(source) | replace_display(source, source.name, target.name)
    Album.objects.filter(artist=source).update(artist=target)
    # Трек, у которого эталон уже есть, второй раз его не получает.
    credited = TrackArtist.objects.filter(artist=target).values("track")
    TrackArtist.objects.filter(artist=source, track__in=credited).delete()
    TrackArtist.objects.filter(artist=source).update(artist=target)
    ArtistAlias.objects.filter(artist=source).update(artist=target)
    # Иначе у кандидата во Входящих пропадёт выбранный исполнитель.
    Candidate.objects.filter(chosen_artist=source).update(chosen_artist=target)
    add_alias(target, source.name)
    source.delete()
    return album_ids
