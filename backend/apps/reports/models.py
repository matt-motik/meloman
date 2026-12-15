from django.conf import settings
from django.db import models

from apps.catalog.models import Album, Track
from apps.core.models import TimeStampedModel


class ReportStatus(models.TextChoices):
    """Этапы разбора сообщения об ошибке."""

    CREATED = "created", "Создано"
    IN_PROGRESS = "in_progress", "В работе"
    FIXED = "fixed", "Исправлено"
    REJECTED = "rejected", "Отклонено"


class Report(TimeStampedModel):
    """Сообщение об ошибке в альбоме или треке от пользователя без права правки."""

    album = models.ForeignKey(
        Album,
        verbose_name="альбом",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="reports",
    )
    track = models.ForeignKey(
        Track,
        verbose_name="трек",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="reports",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="автор",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reports",
    )
    description = models.TextField("описание")
    status = models.CharField(
        "статус",
        max_length=20,
        choices=ReportStatus,
        default=ReportStatus.CREATED,
        db_index=True,
    )
    taken_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="в работе у",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="taken_reports",
    )
    taken_at = models.DateTimeField("взято в работу", null=True, blank=True)
    resolution = models.TextField("итог", blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="кто закрыл",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    resolved_at = models.DateTimeField("закрыто", null=True, blank=True)

    class Meta:
        verbose_name = "сообщение об ошибке"
        verbose_name_plural = "сообщения об ошибках"
        permissions = [("handle_report", "Разбирать сообщения об ошибках")]
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(album__isnull=False, track__isnull=True)
                | models.Q(album__isnull=True, track__isnull=False),
                name="reports_report_album_or_track",
            ),
            models.CheckConstraint(
                condition=~models.Q(status=ReportStatus.IN_PROGRESS)
                | models.Q(taken_by__isnull=False),
                name="reports_report_in_progress_has_owner",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.track or self.album}: {self.description[:50]}"
