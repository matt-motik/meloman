from django.apps import AppConfig


class AuditConfig(AppConfig):
    """Журнал действий пользователей и фоновых задач."""

    name = "apps.audit"
    verbose_name = "Журнал"
