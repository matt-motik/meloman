from typing import Self

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex, OpClass
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.functions import Lower

from apps.core.models import TimeStampedModel


def trigram_index(field: str, name: str) -> GinIndex:
    """Триграммный индекс по полю без учёта регистра — для поиска похожих имён."""
    return GinIndex(OpClass(Lower(field), name="gin_trgm_ops"), name=name)


class TrashQuerySet[M: models.Model](models.QuerySet[M]):
    """Отбор записей по отметке удаления в корзину."""

    def active(self) -> Self:
        """Записи, которые не в корзине."""
        return self.filter(deleted_at__isnull=True)

    def trashed(self) -> Self:
        """Записи в корзине."""
        return self.filter(deleted_at__isnull=False)


class AudioFormat(models.TextChoices):
    """Поддерживаемые форматы аудиофайлов."""

    FLAC = "flac", "FLAC"
    DSF = "dsf", "DSF"
    WAV = "wav", "WAV"


class AudioProperties(models.Model):
    """Технические свойства аудиофайла: общие для трека коллекции и файла кандидата."""

    duration_ms = models.PositiveIntegerField("длительность, мс")
    format = models.CharField("формат", max_length=10, choices=AudioFormat)
    sample_rate = models.PositiveIntegerField("частота дискретизации, Гц")
    bit_depth = models.PositiveSmallIntegerField("разрядность", null=True, blank=True)
    channels = models.PositiveSmallIntegerField("каналы", default=2)
    file_size = models.PositiveBigIntegerField("размер файла, байт")
    cue_start_ms = models.PositiveIntegerField("начало в образе, мс", null=True, blank=True)
    cue_end_ms = models.PositiveIntegerField("конец в образе, мс", null=True, blank=True)

    class Meta:
        abstract = True

    # Оба свойства должны переживать незаполненную запись: Admin вызывает их
    # и для пустой строки-шаблона «добавить ещё», где полей пока нет.

    @property
    def quality(self) -> str:
        """Качество в привычной записи: «16/44.1», «24/96», «DSD64»."""
        if self.sample_rate is None:
            return ""
        if self.format == AudioFormat.DSF:
            # DSD64 — 64 × 44 100 Гц, DSD128 — вдвое больше и так далее.
            return f"DSD{self.sample_rate // 44_100}"
        return f"{self.bit_depth}/{self.sample_rate / 1000:g}"

    @property
    def duration(self) -> str:
        """Длительность для человека: «3:25», «1:02:07»."""
        if self.duration_ms is None:
            return ""
        minutes, seconds = divmod(round(self.duration_ms / 1000), 60)
        hours, minutes = divmod(minutes, 60)
        if hours:
            return f"{hours}:{minutes:02}:{seconds:02}"
        return f"{minutes}:{seconds:02}"


class Artist(TimeStampedModel):
    """Исполнитель — эталонная запись словаря.

    Одноимённые исполнители различаются уточнением: «Beck» и «Beck (американский
    музыкант)». Без уточнения два имени, отличающиеся только регистром, не создать.
    """

    name = models.CharField("имя", max_length=255)
    disambiguation = models.CharField("уточнение", max_length=255, blank=True)
    sort_name = models.CharField(
        "имя для сортировки",
        max_length=255,
        blank=True,
        help_text="Например, «Beatles, The». Пусто — сортировка по имени.",
    )
    musicbrainz_id = models.UUIDField("MusicBrainz ID", null=True, blank=True, unique=True)
    deleted_at = models.DateTimeField("удалён", null=True, blank=True)

    objects = TrashQuerySet["Artist"].as_manager()

    class Meta:
        verbose_name = "исполнитель"
        verbose_name_plural = "исполнители"
        permissions = [("merge_artist", "Объединять исполнителей")]
        ordering = ["name"]
        indexes = [trigram_index("name", "catalog_artist_name_trgm")]
        constraints = [
            models.UniqueConstraint(
                Lower("name"), "disambiguation", name="catalog_artist_unique_name"
            ),
        ]

    def __str__(self) -> str:
        if self.disambiguation:
            return f"{self.name} ({self.disambiguation})"
        return self.name


class ArtistAlias(models.Model):
    """Другое написание имени исполнителя, которое разбор сразу узнаёт."""

    artist = models.ForeignKey(
        Artist, verbose_name="исполнитель", on_delete=models.CASCADE, related_name="aliases"
    )
    name = models.CharField("вариант написания", max_length=255)
    created_at = models.DateTimeField("создан", auto_now_add=True)

    class Meta:
        verbose_name = "псевдоним исполнителя"
        verbose_name_plural = "псевдонимы исполнителей"
        ordering = ["name"]
        indexes = [trigram_index("name", "catalog_alias_name_trgm")]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="catalog_alias_unique_name"),
        ]

    def __str__(self) -> str:
        return self.name


class Album(TimeStampedModel):
    """Альбом в коллекции.

    Одинаковые альбомы различаются изданием. Пока альбом в корзине, место
    в коллекции свободно: его можно заменить новым изданием с тем же названием.
    """

    artist = models.ForeignKey(
        Artist, verbose_name="исполнитель", on_delete=models.PROTECT, related_name="albums"
    )
    title = models.CharField("название", max_length=500)
    year = models.PositiveSmallIntegerField(
        "год",
        null=True,
        blank=True,
        validators=[MinValueValidator(1000), MaxValueValidator(2100)],
    )
    genre = models.CharField("жанр", max_length=100, blank=True, db_index=True)
    edition = models.CharField("издание", max_length=255, blank=True)
    disc_total = models.PositiveSmallIntegerField("дисков всего", null=True, blank=True)
    musicbrainz_release_id = models.UUIDField("MusicBrainz ID релиза", null=True, blank=True)
    path = models.CharField("папка", max_length=1000, unique=True)
    has_cover = models.BooleanField("есть обложка", default=False)
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="кто добавил",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="added_albums",
    )
    deleted_at = models.DateTimeField("в корзине с", null=True, blank=True, db_index=True)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="кто удалил",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    trash_path = models.CharField("папка в корзине", max_length=1000, blank=True)

    objects = TrashQuerySet["Album"].as_manager()

    class Meta:
        verbose_name = "альбом"
        verbose_name_plural = "альбомы"
        permissions = [
            ("trash_album", "Переносить в корзину"),
            ("restore_album", "Восстанавливать из корзины"),
            ("purge_trash", "Окончательно очищать корзину"),
        ]
        ordering = ["year", "title"]
        indexes = [
            models.Index(fields=["artist", "year"], name="catalog_album_artist_year"),
            trigram_index("title", "catalog_album_title_trgm"),
        ]
        constraints = [
            models.UniqueConstraint(
                "artist",
                Lower("title"),
                "edition",
                condition=models.Q(deleted_at__isnull=True),
                name="catalog_album_unique_active",
            ),
            models.CheckConstraint(
                condition=models.Q(year__isnull=True) | models.Q(year__range=(1000, 2100)),
                name="catalog_album_year_range",
            ),
        ]

    def __str__(self) -> str:
        result = f"{self.artist} — {self.title}"
        if self.year:
            result += f" ({self.year})"
        if self.edition:
            result += f" [{self.edition}]"
        return result


class Track(TimeStampedModel, AudioProperties):
    """Трек альбома в коллекции."""

    album = models.ForeignKey(
        Album, verbose_name="альбом", on_delete=models.CASCADE, related_name="tracks"
    )
    disc_number = models.PositiveSmallIntegerField("диск", default=1)
    track_number = models.PositiveSmallIntegerField("номер")
    title = models.CharField("название", max_length=500)
    artists = models.ManyToManyField(
        Artist,
        verbose_name="исполнители",
        through="TrackArtist",
        related_name="tracks",
    )
    artist_display = models.CharField(
        "исполнители строкой",
        max_length=500,
        blank=True,
        help_text="Как пишется в тег: «Daft Punk feat. Pharrell Williams».",
    )
    genre = models.CharField("жанр", max_length=100, blank=True, db_index=True)
    path = models.CharField("файл", max_length=1000, unique=True)

    class Meta:
        verbose_name = "трек"
        verbose_name_plural = "треки"
        ordering = ["album", "disc_number", "track_number"]
        constraints = [
            models.UniqueConstraint(
                "album", "disc_number", "track_number", name="catalog_track_unique_position"
            ),
            models.CheckConstraint(
                condition=models.Q(disc_number__gte=1), name="catalog_track_disc_from_one"
            ),
            models.CheckConstraint(
                condition=models.Q(cue_start_ms__isnull=True)
                | models.Q(cue_end_ms__isnull=True)
                | models.Q(cue_end_ms__gt=models.F("cue_start_ms")),
                name="catalog_track_cue_order",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.disc_number}-{self.track_number:02}. {self.title}"


class TrackArtist(models.Model):
    """Исполнитель трека с порядком: «A feat. B» — не то же, что «B feat. A»."""

    track = models.ForeignKey(
        Track, verbose_name="трек", on_delete=models.CASCADE, related_name="artist_links"
    )
    artist = models.ForeignKey(
        Artist,
        verbose_name="исполнитель",
        on_delete=models.PROTECT,
        related_name="track_credits",
    )
    position = models.PositiveSmallIntegerField("порядок", default=0)

    class Meta:
        verbose_name = "исполнитель трека"
        verbose_name_plural = "исполнители трека"
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint("track", "artist", name="catalog_trackartist_unique_artist"),
            models.UniqueConstraint(
                "track", "position", name="catalog_trackartist_unique_position"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.position}. {self.artist}"
