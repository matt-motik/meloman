"""Из выбора человека в теги: что записать в каждый файл принятого альбома."""

from collections import Counter

from apps.audio.writer import TagValues
from apps.intake.chosen import ChosenAlbum
from apps.intake.models import Candidate


def track_tags(
    candidate: Candidate,
    chosen: ChosenAlbum,
    *,
    disc_total: int | None = None,
    picture: bytes | None = None,
) -> dict[int, TagValues]:
    """Собирает теги каждого трека кандидата.

    Исполнитель и жанр трека, если их не выбрали, берутся с альбома.
    Имя для сортировки есть только у исполнителя из словаря: у нового его пока нет.

    Args:
        candidate: Кандидат: из него берутся выбранный исполнитель и релиз MusicBrainz.
        chosen: Итоговые значения кандидата.
        disc_total: Сколько дисков будет в альбоме. По умолчанию — сколько их у кандидата;
            число нужно задать, когда альбом дополняют новыми дисками.
        picture: JPEG, который пишется в каждый трек как обложка; None — без обложки.

    Returns:
        Теги по ID треков кандидата.
    """
    artist = candidate.chosen_artist
    tracks_on_disc = Counter(track.disc_number for track in chosen.tracks)
    discs = len(tracks_on_disc) if disc_total is None else disc_total
    release_id = str(candidate.musicbrainz_release_id or "")
    return {
        track.id: TagValues(
            artist=track.artist or chosen.artist,
            album_artist=chosen.artist,
            album_artist_sort=artist.sort_name if artist else "",
            album=chosen.album,
            title=track.title,
            track_number=track.track_number,
            track_total=tracks_on_disc[track.disc_number],
            disc_number=track.disc_number,
            disc_total=discs,
            genre=track.genre or chosen.genre,
            year=chosen.year,
            release_year=chosen.release_year,
            country=chosen.country,
            label=chosen.label,
            catalog_number=chosen.catalog_number,
            musicbrainz_album_id=release_id,
            picture=picture,
        )
        for track in chosen.tracks
    }
