"""Жанры коллекции: отдельного справочника нет, список собирается из альбомов и треков."""

from apps.catalog.models import Album, Track


def known_genres() -> dict[str, str]:
    """Жанры коллекции: написание без учёта регистра → как оно уже записано.

    При двух написаниях одного жанра берётся написание альбомов: по нему
    работает фильтр медиатеки.
    """
    genres: dict[str, str] = {}
    for model in (Track, Album):
        names = model.objects.exclude(genre="").values_list("genre", flat=True).distinct()
        genres.update({name.casefold(): name for name in sorted(names)})
    return genres
