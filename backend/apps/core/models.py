import string
from pathlib import PurePosixPath
from typing import Any, override

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import models, transaction


class TimeStampedModel(models.Model):
    """Абстрактная модель с датами создания и последнего изменения."""

    created_at = models.DateTimeField("создано", auto_now_add=True)
    updated_at = models.DateTimeField("изменено", auto_now=True)

    class Meta:
        abstract = True


class CaseStyle(models.TextChoices):
    """Как приводить регистр в именах новых исполнителей и названиях."""

    TITLE = "title", "Каждое Слово С Заглавной"
    SENTENCE = "sentence", "Только первое слово"
    AS_IS = "as_is", "Как есть"


FOLDER_TEMPLATE_FIELDS = frozenset(
    {"artist", "album", "year", "edition", "quality", "genre", "disc", "track", "title"}
)

# Значения для пробной подстановки: так заодно проверяются форматы вроде {track:02}.
_TEMPLATE_SAMPLE = {
    "artist": "The Beatles",
    "album": "Help!",
    "year": 1965,
    "edition": "Remaster 2009",
    "quality": "FLAC 24-96",
    "genre": "Rock",
    "disc": 1,
    "track": 7,
    "title": "Yesterday",
}


def validate_folder_template(template: str) -> None:
    """Проверяет шаблон раскладки файлов по папкам коллекции.

    Args:
        template: Шаблон вида ``{artist}/{year} - {album}/{track:02} - {title}``.

    Raises:
        ValidationError: Неизвестная подстановка, неверный формат, абсолютный путь
            или выход за пределы коллекции через ``..``.
    """
    try:
        names = {name for _, name, _, _ in string.Formatter().parse(template) if name}
    except ValueError as error:
        raise ValidationError(f"Шаблон не разбирается: {error}.") from error

    unknown = names - FOLDER_TEMPLATE_FIELDS
    if unknown:
        allowed = ", ".join(f"{{{name}}}" for name in sorted(FOLDER_TEMPLATE_FIELDS))
        raise ValidationError(
            f"Неизвестные подстановки: {', '.join(sorted(unknown))}. Допустимы: {allowed}."
        )
    if "title" not in names and "track" not in names:
        raise ValidationError("В шаблоне нужен {title} или {track}, иначе имена файлов совпадут.")

    try:
        sample = template.format(**_TEMPLATE_SAMPLE)
    except (ValueError, IndexError) as error:
        raise ValidationError(f"Неверный формат подстановки: {error}.") from error

    path = PurePosixPath(sample)
    if path.is_absolute() or ".." in path.parts:
        raise ValidationError("Шаблон должен задавать путь внутри коллекции.")


class ServiceSettings(models.Model):
    """Настройки сервиса, которые владелец меняет без перезапуска.

    В таблице всегда одна строка. Читать настройки нужно через `load()`:
    значение берётся из кэша и сбрасывается при каждом сохранении.
    """

    CACHE_KEY = "core:service-settings"

    incoming_path = models.CharField("папка Incoming", max_length=1000, default="/music/incoming")
    collection_path = models.CharField(
        "папка коллекции", max_length=1000, default="/music/collection"
    )
    trash_path = models.CharField("папка корзины", max_length=1000, default="/music/trash")
    backup_path = models.CharField("папка бэкапов", max_length=1000, default="/music/backup")
    folder_template = models.CharField(
        "шаблон папок",
        max_length=255,
        default="{artist}/{year} - {album} ({edition}) [{quality}]/{track:02} - {title}",
        validators=[validate_folder_template],
        help_text="Подстановки: {artist}, {album}, {year}, {edition}, {quality}, {genre}, "
        "{disc}, {track}, {title}. Номер с нулём впереди — {track:02}. "
        "{quality} — качество по файлам, например FLAC 24-96.",
    )
    case_style = models.CharField(
        "стиль регистра", max_length=20, choices=CaseStyle, default=CaseStyle.TITLE
    )
    lms_url = models.URLField("адрес LMS", blank=True, help_text="Например, http://nas.local:9000")
    scan_interval_minutes = models.PositiveSmallIntegerField(
        "интервал сканирования, мин",
        default=60,
        help_text="0 — сканировать только по запросу.",
    )
    settle_minutes = models.PositiveSmallIntegerField(
        "пауза перед разбором, мин",
        default=5,
        help_text="Папка разбирается, только если её файлы не менялись это время.",
    )
    embed_cover = models.BooleanField(
        "прописывать обложку в файлы",
        default=False,
        help_text="Включено — в каждый трек записывается обложка, JPEG не больше 1000 px. "
        "Выключено — картинки из треков удаляются, обложка остаётся только в cover.jpg.",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="кто изменил",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    updated_at = models.DateTimeField("изменено", auto_now=True)

    class Meta:
        verbose_name = "настройки сервиса"
        verbose_name_plural = "настройки сервиса"
        constraints = [
            models.CheckConstraint(condition=models.Q(pk=1), name="service_settings_single_row"),
        ]

    def __str__(self) -> str:
        return "Настройки сервиса"

    @override
    def save(self, *args: Any, **kwargs: Any) -> None:
        self.pk = 1
        super().save(*args, **kwargs)
        # Сбрасываем и сразу, и после коммита: иначе другой процесс может успеть
        # положить в кэш старое значение, пока транзакция ещё не закрыта.
        cache.delete(self.CACHE_KEY)
        transaction.on_commit(lambda: cache.delete(self.CACHE_KEY))

    @override
    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValidationError("Настройки сервиса нельзя удалить.")

    @override
    def clean(self) -> None:
        """Проверяет, что папки заданы абсолютными путями и не совпадают."""
        paths = {
            "incoming_path": self.incoming_path,
            "collection_path": self.collection_path,
            "trash_path": self.trash_path,
            "backup_path": self.backup_path,
        }
        errors = {
            field: "Нужен абсолютный путь."
            for field, value in paths.items()
            if not PurePosixPath(value).is_absolute()
        }
        normalized = [PurePosixPath(value) for value in paths.values()]
        if len(set(normalized)) != len(normalized):
            errors.setdefault(
                "__all__", "Папки Incoming, коллекции, корзины и бэкапов должны быть разными."
            )
        if errors:
            raise ValidationError(errors)

    @classmethod
    def load(cls) -> ServiceSettings:
        """Возвращает настройки, при первом обращении создаёт их со значениями по умолчанию."""
        cached: ServiceSettings | None = cache.get(cls.CACHE_KEY)
        if cached is not None:
            return cached
        instance, _ = cls.objects.get_or_create(pk=1)
        cache.set(cls.CACHE_KEY, instance, timeout=None)
        return instance
