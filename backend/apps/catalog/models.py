from typing import Any, Self

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex, OpClass
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.functions import Lower

from apps.catalog.keys import artist_key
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
    """Поддерживаемые форматы аудиофайлов. Подпись идёт и в запись качества: «WV 24-96»."""

    FLAC = "flac", "FLAC"
    ALAC = "alac", "ALAC"
    WAV = "wav", "WAV"
    AIFF = "aiff", "AIFF"
    APE = "ape", "APE"
    WAVPACK = "wv", "WV"
    DSF = "dsf", "DSF"
    DFF = "dff", "DFF"
    MP3 = "mp3", "MP3"
    AAC = "aac", "AAC"
    VORBIS = "ogg", "OGG"
    OPUS = "opus", "Opus"


DSD_FORMATS = frozenset({AudioFormat.DSF, AudioFormat.DFF})
LOSSY_FORMATS = frozenset({AudioFormat.MP3, AudioFormat.AAC, AudioFormat.VORBIS, AudioFormat.OPUS})
LOSSLESS_FORMATS = frozenset(
    {
        AudioFormat.FLAC,
        AudioFormat.ALAC,
        AudioFormat.WAV,
        AudioFormat.AIFF,
        AudioFormat.APE,
        AudioFormat.WAVPACK,
    }
)
# Форматы, которые воспроизводят все браузеры, и Content-Type для них. ALAC и AIFF
# воспроизводит только Safari, а APE, WavPack и DSD — ни один браузер. AAC хранится
# только в `.m4a`, то есть в контейнере MP4.
PLAYABLE_TYPES: dict[str, str] = {
    AudioFormat.FLAC: "audio/flac",
    AudioFormat.WAV: "audio/wav",
    AudioFormat.MP3: "audio/mpeg",
    AudioFormat.AAC: "audio/mp4",
    AudioFormat.VORBIS: "audio/ogg",
    AudioFormat.OPUS: "audio/ogg",
}


def quality_label(
    audio_format: str, sample_rate: int, bit_depth: int | None, bitrate: int | None
) -> str:
    """Качество в записи для имени папки: «FLAC 16-44», «DSD64», «MP3 320».

    Частота округляется до целых килогерц: 44,1 кГц — «44», 88,2 кГц — «88».
    """
    if audio_format in DSD_FORMATS:
        # DSD64 — 64 × 44 100 Гц, DSD128 — вдвое больше и так далее.
        return f"DSD{sample_rate // 44_100}"
    name = AudioFormat(audio_format).label
    if audio_format in LOSSY_FORMATS:
        return f"{name} {bitrate}" if bitrate else name
    khz = sample_rate // 1000
    return f"{name} {bit_depth}-{khz}" if bit_depth else f"{name} {khz}"


class AudioProperties(models.Model):
    """Технические свойства аудиофайла: общие для трека коллекции и файла кандидата."""

    duration_ms = models.PositiveIntegerField("длительность, мс")
    format = models.CharField("формат", max_length=10, choices=AudioFormat)
    sample_rate = models.PositiveIntegerField("частота дискретизации, Гц")
    bit_depth = models.PositiveSmallIntegerField("разрядность", null=True, blank=True)
    bitrate = models.PositiveIntegerField(
        "битрейт, кбит/с", null=True, blank=True, help_text="Только для форматов со сжатием."
    )
    channels = models.PositiveSmallIntegerField("каналы", default=2)
    file_size = models.PositiveBigIntegerField("размер файла, байт")
    cue_start_ms = models.PositiveIntegerField("начало в образе, мс", null=True, blank=True)
    cue_end_ms = models.PositiveIntegerField("конец в образе, мс", null=True, blank=True)

    class Meta:
        abstract = True

    # Все свойства должны переживать незаполненную запись: Admin вызывает их
    # и для пустой строки-шаблона «добавить ещё», где полей пока нет.

    @property
    def quality(self) -> str:
        """Качество файла: «FLAC 24-96», «DSD64», «MP3 320»."""
        if self.sample_rate is None or not self.format:
            return ""
        return quality_label(self.format, self.sample_rate, self.bit_depth, self.bitrate)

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

    @property
    def playable(self) -> bool:
        """Играет ли браузер этот формат."""
        return self.format in PLAYABLE_TYPES


class Artist(TimeStampedModel):
    """Исполнитель — эталонная запись словаря.

    Одноимённые исполнители различаются уточнением: «Beck» и «Beck (американский
    музыкант)». Без уточнения два имени, отличающиеся только регистром, не создать.
    """

    name = models.CharField("имя", max_length=255)
    name_key = models.CharField(
        "ключ имени",
        max_length=255,
        editable=False,
        db_index=True,
        help_text="Имя для поиска в словаре: «The Beatles» → «beatles».",
    )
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

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Сохраняет исполнителя, пересчитывая ключ имени."""
        _update_name_key(self, kwargs)
        super().save(*args, **kwargs)


class ArtistAlias(models.Model):
    """Другое написание имени исполнителя, которое разбор сразу узнаёт."""

    artist = models.ForeignKey(
        Artist, verbose_name="исполнитель", on_delete=models.CASCADE, related_name="aliases"
    )
    name = models.CharField("вариант написания", max_length=255)
    name_key = models.CharField(
        "ключ имени",
        max_length=255,
        editable=False,
        db_index=True,
        help_text="Вариант написания для поиска в словаре.",
    )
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

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Сохраняет псевдоним, пересчитывая ключ имени."""
        _update_name_key(self, kwargs)
        super().save(*args, **kwargs)


def _update_name_key(instance: Artist | ArtistAlias, save_kwargs: dict[str, Any]) -> None:
    # Ключ следует за именем и в частичном сохранении: save(update_fields=["name"]).
    instance.name_key = artist_key(instance.name)
    update_fields = save_kwargs.get("update_fields")
    if update_fields is not None and "name" in update_fields:
        save_kwargs["update_fields"] = {*update_fields, "name_key"}


class Album(TimeStampedModel):
    """Альбом в коллекции.

    Одинаковые альбомы различаются изданием и качеством. Пока альбом в корзине,
    место в коллекции свободно: его можно заменить новым изданием с тем же названием.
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
        help_text="Год первого издания: по нему альбом стоит в хронологии исполнителя.",
    )
    genre = models.CharField("жанр", max_length=100, blank=True, db_index=True)
    edition = models.CharField(
        "издание",
        max_length=255,
        blank=True,
        help_text="Например, «2004, Capitol, EU, Remastered».",
    )
    release_year = models.PositiveSmallIntegerField(
        "год издания",
        null=True,
        blank=True,
        validators=[MinValueValidator(1000), MaxValueValidator(2100)],
        help_text="Год этого издания: ремастера, переиздания.",
    )
    country = models.CharField(
        "страна издания",
        max_length=2,
        blank=True,
        help_text="Код MusicBrainz: JP, US, XE (Европа).",
    )
    label = models.CharField("лейбл", max_length=255, blank=True)
    catalog_number = models.CharField("каталожный номер", max_length=100, blank=True)
    quality = models.CharField(
        "качество", max_length=30, blank=True, help_text="По файлам: «FLAC 24-96», «DSD64»."
    )
    disc_total = models.PositiveSmallIntegerField("дисков всего", null=True, blank=True)
    musicbrainz_release_id = models.UUIDField("MusicBrainz ID релиза", null=True, blank=True)
    path = models.CharField("папка", max_length=1000)
    has_cover = models.BooleanField("есть обложка", default=False)
    cover_embedded = models.BooleanField("обложка в файлах", default=False)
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
            # Качество — часть уникальности: FLAC 16-44 и 24-192 одного издания
            # могут лежать рядом.
            models.UniqueConstraint(
                "artist",
                Lower("title"),
                "edition",
                "quality",
                condition=models.Q(deleted_at__isnull=True),
                name="catalog_album_unique_active",
            ),
            # Папка занята, пока альбом не в корзине: на её месте может лечь новое издание.
            models.UniqueConstraint(
                fields=["path"],
                condition=models.Q(deleted_at__isnull=True),
                name="catalog_album_unique_path",
            ),
            models.CheckConstraint(
                condition=models.Q(year__isnull=True) | models.Q(year__range=(1000, 2100)),
                name="catalog_album_year_range",
            ),
            models.CheckConstraint(
                condition=models.Q(release_year__isnull=True)
                | models.Q(release_year__range=(1000, 2100)),
                name="catalog_album_release_year_range",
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
    # Не уникален: трек альбома из корзины хранит прежний путь, а по нему может лежать
    # новый альбом. Конфликта нет, так как папки активных альбомов уникальны.
    path = models.CharField("файл", max_length=1000, db_index=True)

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
