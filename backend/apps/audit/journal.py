from typing import Any

from django.contrib.auth.models import AnonymousUser
from django.contrib.contenttypes.models import ContentType
from django.db import models

from apps.audit.models import JournalAction, JournalEntry
from apps.users.models import User


def record(
    action: JournalAction,
    *,
    user: User | AnonymousUser | None = None,
    target: models.Model | None = None,
    message: str = "",
    details: dict[str, Any] | None = None,
) -> JournalEntry:
    """Добавляет запись в журнал.

    Args:
        action: Что произошло.
        user: Кто сделал. Анонимный пользователь и None — фоновая задача.
        target: Объект действия; запоминаются его тип, ID и текущее имя.
        message: Описание для человека.
        details: Подробности, например значения до и после правки.

    Returns:
        Созданная запись.
    """
    entry = JournalEntry(
        action=action,
        user=user if isinstance(user, User) else None,
        message=message,
        details=details or {},
    )
    if target is not None:
        entry.content_type = ContentType.objects.get_for_model(target)
        entry.object_id = target.pk
        entry.object_repr = str(target)[:500]
    entry.save()
    return entry
