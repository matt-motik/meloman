from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.utils import timezone


class JournalAction(models.TextChoices):
    """Что произошло."""

    LOGIN = "login", "Вход"
    LOGIN_FAILED = "login_failed", "Неудачный вход"
    SCAN = "scan", "Сканирование"
    CANDIDATE_TAKE = "candidate_take", "Кандидат взят в работу"
    CANDIDATE_RELEASE = "candidate_release", "Кандидат возвращён в очередь"
    CANDIDATE_EDIT = "candidate_edit", "Кандидат изменён"
    CANDIDATE_ACCEPT = "candidate_accept", "Кандидат принят"
    CANDIDATE_REJECT = "candidate_reject", "Кандидат отклонён"
    CANDIDATE_REPARSE = "candidate_reparse", "Повторный разбор"
    CANDIDATE_PARSED = "candidate_parsed", "Кандидат разобран"
    CANDIDATE_PARSE_FAILED = "candidate_parse_failed", "Ошибка разбора кандидата"
    CREATE = "create", "Создание"
    UPDATE = "update", "Изменение"
    DELETE = "delete", "Удаление"
    MERGE = "merge", "Слияние"
    TAGS_WRITE = "tags_write", "Запись тегов"
    FILES_MOVE = "files_move", "Перенос файлов"
    TRASH = "trash", "Перенос в корзину"
    RESTORE = "restore", "Восстановление из корзины"
    PURGE = "purge", "Очистка корзины"
    LMS_RESCAN = "lms_rescan", "Обновление LMS"
    ERROR = "error", "Ошибка"


class JournalEntry(models.Model):
    """Запись журнала действий.

    Объект хранится типом, ID и снимком имени: после удаления объекта запись
    остаётся читаемой. Записи только добавляются.
    """

    created_at = models.DateTimeField("время", default=timezone.now, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="пользователь",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="journal_entries",
        help_text="Пусто — действие фоновой задачи.",
    )
    action = models.CharField("действие", max_length=30, choices=JournalAction, db_index=True)
    content_type = models.ForeignKey(
        ContentType,
        verbose_name="тип объекта",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    object_id = models.PositiveBigIntegerField("ID объекта", null=True, blank=True)
    object_repr = models.CharField("объект", max_length=500, blank=True)
    message = models.TextField("описание", blank=True)
    details = models.JSONField("подробности", default=dict, blank=True)

    class Meta:
        verbose_name = "запись журнала"
        verbose_name_plural = "журнал"
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["content_type", "object_id"], name="audit_entry_object"),
        ]

    def __str__(self) -> str:
        when = timezone.localtime(self.created_at).strftime("%d.%m.%Y %H:%M")
        who = self.user or "система"
        return f"{when} {who}: {self.get_action_display()}"
