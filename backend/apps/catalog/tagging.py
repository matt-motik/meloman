"""Теги треков альбома из записей коллекции: что должно лежать в файлах по базе."""

from collections import Counter
from pathlib import Path

from apps.audio.writer import TagValues
from apps.catalog.models import Album
from apps.core.models import ServiceSettings
from apps.intake.covers import COVER_FILE, embedded_copy


def album_tags(album: Album) -> dict[int, TagValues]:
    """Собирает теги каждого трека альбома.

    Так же, как при добавлении: исполнитель и жанр трека, если их нет, берутся
    с альбома. Число дисков считается по трекам, поэтому после «Дополнить» старый
    `DISCTOTAL` в файлах заменяется верным. Обложка пишется, только если альбом
    добавлен с ней в тегах и `cover.jpg` лежит в его папке.

    Args:
        album: Альбом; его `path` — там, где файлы лежат сейчас.

    Returns:
        Теги по ID треков.

    Raises:
        CoverError: Обложку не удалось уменьшить для записи в файлы.
    """
    tracks = list(album.tracks.all())
    tracks_on_disc = Counter(track.disc_number for track in tracks)
    artist = album.artist
    picture = _picture(album)
    return {
        track.pk: TagValues(
            artist=track.artist_display or artist.name,
            album_artist=artist.name,
            album_artist_sort=artist.sort_name,
            album=album.title,
            title=track.title,
            track_number=track.track_number,
            track_total=tracks_on_disc[track.disc_number],
            disc_number=track.disc_number,
            disc_total=len(tracks_on_disc),
            genre=track.genre or album.genre,
            year=album.year,
            release_year=album.release_year,
            country=album.country,
            label=album.label,
            catalog_number=album.catalog_number,
            musicbrainz_album_id=str(album.musicbrainz_release_id or ""),
            picture=picture,
        )
        for track in tracks
    }


def _picture(album: Album) -> bytes | None:
    if not album.cover_embedded:
        return None
    cover = Path(ServiceSettings.load().collection_path) / album.path / COVER_FILE
    return embedded_copy(cover.read_bytes()) if cover.is_file() else None
