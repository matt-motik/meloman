from django.conf import settings
from django.core.validators import MaxValueValidator
from django.db import models

from apps.catalog.models import Album, Artist, AudioProperties
from apps.core.models import TimeStampedModel


class CandidateStatus(models.TextChoices):
    """Этапы, через которые проходит кандидат."""

    NEW = "new", "Новый"
    ANALYZING = "analyzing", "Анализ"
    READY = "ready", "Готов к проверке"
    IN_PROGRESS = "in_progress", "В работе"
    ADDING = "adding", "Добавляется"
    ACCEPTED = "accepted", "Принят"
    REJECTED = "rejected", "Отклонён"
    ERROR = "error", "Ошибка разбора"


CLOSED_STATUSES = (CandidateStatus.ACCEPTED, CandidateStatus.REJECTED)
# Кандидат за человеком: правит только он, а упавшее добавление вернётся к нему же.
OWNED_STATUSES = (CandidateStatus.IN_PROGRESS, CandidateStatus.ADDING)


def as_is_key(field: str, disc: int | None = None, number: int | None = None) -> str:
    """Ключ поля «как в файле»: поле альбома — «album», трека — «track_title@1-03».

    Трек узнаётся по диску и номеру, а не по ID: при повторном разборе треки
    создаются заново и ID у них другие.
    """
    if number is None:
        return field
    return f"{field}@{disc or 1}-{number:02}"


def parse_as_is_key(key: str) -> tuple[str, tuple[int, int] | None]:
    """Обратно к полю и позиции трека (диск, номер); у поля альбома позиции нет."""
    field, _, position = key.partition("@")
    if not position:
        return field, None
    disc, _, number = position.partition("-")
    return field, (int(disc), int(number))


class DuplicateDecision(models.TextChoices):
    """Что делать, если такой альбом уже есть в коллекции или в очереди."""

    NEW_EDITION = "new_edition", "Добавить отдельным изданием"
    REPLACE = "replace", "Заменить существующий"
    EXTEND = "extend", "Дополнить существующий"
    REJECT = "reject", "Отклонить"


# Выбор «без обложки» в `Candidate.cover_choice`.
NO_COVER = "none"


class Candidate(TimeStampedModel):
    """Папка в Incoming, которая ждёт решения: принять в коллекцию или отклонить."""

    path = models.CharField(
        "папка", max_length=1000, blank=True, help_text="Относительно Incoming; пусто — корень."
    )
    source = models.CharField(
        "источник",
        max_length=1000,
        blank=True,
        db_index=True,
        help_text="Верхняя папка в Incoming: по ней группируются альбомы одной дискографии.",
    )
    status = models.CharField(
        "статус",
        max_length=20,
        choices=CandidateStatus,
        default=CandidateStatus.NEW,
        db_index=True,
    )
    fingerprint = models.CharField(
        "отпечаток содержимого",
        max_length=64,
        blank=True,
        help_text="Хеш списка файлов, размеров и времени изменения.",
    )
    detected_artist = models.CharField("обнаруженный исполнитель", max_length=255, blank=True)
    detected_album = models.CharField("обнаруженный альбом", max_length=500, blank=True)
    confidence = models.PositiveSmallIntegerField(
        "достоверность, %", null=True, blank=True, validators=[MaxValueValidator(100)]
    )
    parse_errors = models.JSONField("ошибки разбора", default=list, blank=True)
    quality = models.CharField(
        "качество", max_length=30, blank=True, help_text="По файлам: «FLAC 24-96», «DSD64»."
    )
    musicbrainz_releases = models.JSONField(
        "варианты релиза MusicBrainz",
        default=list,
        blank=True,
        help_text="Найденные издания: страна, год, лейбл, каталожный номер, число треков.",
    )
    musicbrainz_release_id = models.UUIDField(
        "выбранный релиз MusicBrainz",
        null=True,
        blank=True,
        help_text="Отмечен при разборе, окончательно выбирает принимающий.",
    )
    musicbrainz_release_chosen = models.BooleanField(
        "издание выбрал человек",
        default=False,
        help_text="Повторный разбор кандидата в работе оставляет это издание, а не отмечает своё.",
    )
    kept_as_is = models.JSONField(
        "поля «как в файле»",
        default=list,
        blank=True,
        help_text=(
            "Поля, которые человек оставил как в файле: «album», а у трека — "
            "«track_title@1-03» (диск и номер). Повторный разбор их не отмечает."
        ),
    )
    cover_choice = models.CharField(
        "выбор обложки",
        max_length=1010,
        blank=True,
        help_text=(
            "Что выбрал человек: «folder:путь», «embedded:файл», «coverartarchive» "
            "или «none» (без обложки). Пусто — обложку отмечает сам разбор."
        ),
    )
    analysis_attempts = models.PositiveSmallIntegerField(
        "неудачных разборов",
        default=0,
        help_text="После двух подряд разбор не повторяется, пока папка не изменится.",
    )
    taken_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="в работе у",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="taken_candidates",
    )
    taken_at = models.DateTimeField("взят в работу", null=True, blank=True)
    chosen_artist = models.ForeignKey(
        Artist,
        verbose_name="выбранный исполнитель",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Существующий эталон из словаря.",
    )
    new_artist_name = models.CharField(
        "новый исполнитель",
        max_length=255,
        blank=True,
        help_text="Если в словаре нужного нет: эталон создаётся при добавлении альбома.",
    )
    new_artist_disambiguation = models.CharField(
        "уточнение нового исполнителя", max_length=255, blank=True
    )
    duplicate_album = models.ForeignKey(
        Album,
        verbose_name="дубликат в коллекции",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="duplicate_candidates",
    )
    duplicate_candidate = models.ForeignKey(
        "self",
        verbose_name="дубликат в очереди",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    duplicate_decision = models.CharField(
        "решение по дубликату", max_length=20, choices=DuplicateDecision, blank=True
    )
    album = models.ForeignKey(
        Album,
        verbose_name="альбом в коллекции",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="source_candidates",
    )
    finished_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="кто завершил",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    finished_at = models.DateTimeField("завершён", null=True, blank=True)
    resolution_comment = models.TextField("комментарий к итогу", blank=True)
    trash_path = models.CharField(
        "папка в корзине", max_length=1000, blank=True, help_text="Для отклонённого кандидата."
    )
    backup_path = models.CharField(
        "бэкап на время добавления",
        max_length=1000,
        blank=True,
        help_text="Относительно папки бэкапов; пусто, когда бэкапа нет.",
    )

    class Meta:
        verbose_name = "кандидат"
        verbose_name_plural = "кандидаты"
        permissions = [
            ("scan_incoming", "Запускать сканирование Incoming"),
            ("take_candidate", "Брать кандидата в работу и править"),
            ("finish_candidate", "Принимать и отклонять кандидатов"),
            ("release_any_candidate", "Возвращать в очередь чужих кандидатов"),
        ]
        ordering = ["created_at"]
        constraints = [
            # Одну и ту же папку нельзя разбирать дважды, пока по ней нет решения.
            models.UniqueConstraint(
                "path",
                condition=~models.Q(status__in=CLOSED_STATUSES),
                name="intake_candidate_unique_open_path",
            ),
            models.CheckConstraint(
                condition=~models.Q(status__in=OWNED_STATUSES) | models.Q(taken_by__isnull=False),
                name="intake_candidate_owned_has_owner",
            ),
            models.CheckConstraint(
                condition=models.Q(duplicate_album__isnull=True)
                | models.Q(duplicate_candidate__isnull=True),
                name="intake_candidate_one_duplicate",
            ),
            models.CheckConstraint(
                condition=models.Q(confidence__isnull=True) | models.Q(confidence__lte=100),
                name="intake_candidate_confidence_range",
            ),
        ]

    def __str__(self) -> str:
        return self.path or "Incoming (корень)"


class CandidateTrack(AudioProperties):
    """Трек кандидата. У образа с CUE несколько треков ссылаются на один файл."""

    candidate = models.ForeignKey(
        Candidate, verbose_name="кандидат", on_delete=models.CASCADE, related_name="tracks"
    )
    path = models.CharField("файл", max_length=1000, help_text="Относительно Incoming.")
    disc_number = models.PositiveSmallIntegerField("диск", default=1)
    track_number = models.PositiveSmallIntegerField("номер", null=True, blank=True)
    raw_tags = models.JSONField("теги из файла", default=dict, blank=True)

    class Meta:
        verbose_name = "трек кандидата"
        verbose_name_plural = "треки кандидата"
        ordering = ["candidate", "disc_number", "track_number", "path"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(disc_number__gte=1), name="intake_track_disc_from_one"
            ),
            models.CheckConstraint(
                condition=models.Q(cue_start_ms__isnull=True)
                | models.Q(cue_end_ms__isnull=True)
                | models.Q(cue_end_ms__gt=models.F("cue_start_ms")),
                name="intake_track_cue_order",
            ),
        ]

    def __str__(self) -> str:
        number = f"{self.track_number:02}" if self.track_number else "??"
        return f"{self.disc_number}-{number}. {self.path}"


class CoverSource(models.TextChoices):
    """Откуда взят вариант обложки."""

    FOLDER = "folder", "Папка альбома"
    EMBEDDED = "embedded", "В тегах трека"
    COVERARTARCHIVE = "coverartarchive", "Cover Art Archive"


class CandidateCover(models.Model):
    """Вариант обложки альбома, который нашёл разбор. Отмечен из них не больше одного."""

    candidate = models.ForeignKey(
        Candidate, verbose_name="кандидат", on_delete=models.CASCADE, related_name="covers"
    )
    source = models.CharField("источник", max_length=20, choices=CoverSource)
    path = models.CharField(
        "файл",
        max_length=1000,
        blank=True,
        help_text="Относительно Incoming: картинка из папки или трек, в тегах которого она лежит.",
    )
    url = models.URLField("адрес", max_length=1000, blank=True, help_text="Для Cover Art Archive.")
    preview_url = models.URLField(
        "адрес для просмотра", max_length=1000, blank=True, help_text="Для Cover Art Archive."
    )
    width = models.PositiveIntegerField("ширина, px", null=True, blank=True)
    height = models.PositiveIntegerField("высота, px", null=True, blank=True)
    file_size = models.PositiveIntegerField(
        "размер, байт", null=True, blank=True, help_text="У Cover Art Archive неизвестен."
    )
    is_selected = models.BooleanField("выбрана", default=False)

    class Meta:
        verbose_name = "вариант обложки"
        verbose_name_plural = "варианты обложки"
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                "candidate",
                condition=models.Q(is_selected=True),
                name="intake_cover_one_selected",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"{self.get_source_display()}: {self.path}" if self.path else self.get_source_display()
        )

    @property
    def key(self) -> str:
        """Как вариант записывается в `Candidate.cover_choice`: «folder:cover.jpg»."""
        return f"{self.source}:{self.path}" if self.path else self.source


class ProposalField(models.TextChoices):
    """Поля, по которым разбор предлагает значения."""

    ARTIST = "artist", "Исполнитель"
    ALBUM = "album", "Альбом"
    YEAR = "year", "Год"
    GENRE = "genre", "Жанр"
    EDITION = "edition", "Издание"
    RELEASE_YEAR = "release_year", "Год издания"
    COUNTRY = "country", "Страна издания"
    LABEL = "label", "Лейбл"
    CATALOG_NUMBER = "catalog_number", "Каталожный номер"
    TRACK_TITLE = "track_title", "Название трека"
    TRACK_ARTIST = "track_artist", "Исполнитель трека"
    TRACK_GENRE = "track_genre", "Жанр трека"


TRACK_FIELDS = (ProposalField.TRACK_TITLE, ProposalField.TRACK_ARTIST, ProposalField.TRACK_GENRE)


class ProposalSource(models.TextChoices):
    """Откуда взято предложенное значение."""

    TAG = "tag", "Тег"
    CUE = "cue", "CUE"
    FILENAME = "filename", "Имя файла"
    FOLDER = "folder", "Имя папки"
    DICTIONARY = "dictionary", "Словарь"
    MUSICBRAINZ = "musicbrainz", "MusicBrainz"
    USER = "user", "Пользователь"


class Proposal(models.Model):
    """Вариант значения поля от одного источника.

    На одно поле бывает несколько вариантов, выбран из них не больше одного.
    Если не выбран ни один, поле остаётся таким, как в файле.
    """

    candidate = models.ForeignKey(
        Candidate, verbose_name="кандидат", on_delete=models.CASCADE, related_name="proposals"
    )
    track = models.ForeignKey(
        CandidateTrack,
        verbose_name="трек",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="proposals",
    )
    field = models.CharField("поле", max_length=20, choices=ProposalField)
    current_value = models.TextField("сейчас в файле", blank=True)
    proposed_value = models.TextField("предложено")
    source = models.CharField("источник", max_length=20, choices=ProposalSource)
    confidence = models.PositiveSmallIntegerField(
        "достоверность, %", validators=[MaxValueValidator(100)]
    )
    is_selected = models.BooleanField("выбрано", default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="кто ввёл",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    created_at = models.DateTimeField("создано", auto_now_add=True)

    class Meta:
        verbose_name = "предложение правки"
        verbose_name_plural = "предложения правок"
        ordering = ["field", "-confidence"]
        indexes = [
            models.Index(fields=["candidate", "field"], name="intake_proposal_cand_field"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(field__in=TRACK_FIELDS, track__isnull=False)
                | (~models.Q(field__in=TRACK_FIELDS) & models.Q(track__isnull=True)),
                name="intake_proposal_track_matches_field",
            ),
            models.CheckConstraint(
                condition=models.Q(confidence__lte=100), name="intake_proposal_confidence_range"
            ),
            # Два условных ограничения вместо одного: NULL в track не считается
            # равным другому NULL, и общее ограничение пропустило бы дубли полей альбома.
            models.UniqueConstraint(
                "candidate",
                "field",
                condition=models.Q(is_selected=True, track__isnull=True),
                name="intake_proposal_one_selected_album_field",
            ),
            models.UniqueConstraint(
                "track",
                "field",
                condition=models.Q(is_selected=True, track__isnull=False),
                name="intake_proposal_one_selected_track_field",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"{self.get_field_display()}: {self.proposed_value} "
            f"({self.get_source_display()}, {self.confidence}%)"
        )
