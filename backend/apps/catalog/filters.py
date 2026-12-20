import django_filters
from django.db.models import QuerySet

from apps.catalog.models import Album, AudioFormat, Track


class AlbumFilter(django_filters.FilterSet):
    """Фильтры альбомов: исполнитель, жанр, год и формат файлов."""

    artist = django_filters.NumberFilter(field_name="artist_id", label="ID исполнителя альбома")
    genre = django_filters.CharFilter(lookup_expr="iexact", label="Жанр (без учёта регистра)")
    year = django_filters.NumberFilter(label="Год (первого издания)")
    # Не `format`: так в DRF называется параметр выбора формата ответа (`?format=json`),
    # и запрос с `format=flac` получил бы 404 ещё до фильтра.
    audio_format = django_filters.ChoiceFilter(
        choices=AudioFormat.choices,
        method="filter_audio_format",
        label="Формат файлов: альбомы, где есть треки в этом формате",
    )

    class Meta:
        model = Album
        fields = ("artist", "genre", "year", "audio_format")

    def filter_audio_format(
        self, queryset: QuerySet[Album], name: str, value: str
    ) -> QuerySet[Album]:
        """Альбомы с треками нужного формата.

        Подзапрос вместо соединения с треками: соединение размножило бы строки и
        испортило бы счётчик треков.
        """
        return queryset.filter(pk__in=Track.objects.filter(format=value).values("album"))


class TrackFilter(django_filters.FilterSet):
    """Фильтры треков: альбом, исполнитель трека, жанр и формат."""

    album = django_filters.NumberFilter(field_name="album_id", label="ID альбома")
    artist = django_filters.NumberFilter(field_name="artists", label="ID исполнителя трека")
    genre = django_filters.CharFilter(lookup_expr="iexact", label="Жанр (без учёта регистра)")
    # Имя параметра то же, что у альбомов, и по той же причине не `format`.
    audio_format = django_filters.ChoiceFilter(
        field_name="format", choices=AudioFormat.choices, label="Формат файла"
    )

    class Meta:
        model = Track
        fields = ("album", "artist", "genre", "audio_format")
