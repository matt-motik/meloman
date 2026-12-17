"""Фоновые задачи пользователей."""

from celery import shared_task
from django.core.management import call_command


@shared_task
def flush_expired_tokens() -> None:
    """Удаляет из базы просроченные refresh-токены и их отметки об отзыве."""
    call_command("flushexpiredtokens")
