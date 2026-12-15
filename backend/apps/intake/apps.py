from django.apps import AppConfig


class IntakeConfig(AppConfig):
    """Сканирование Incoming, разбор кандидатов и добавление альбомов в коллекцию."""

    name = "apps.intake"
    verbose_name = "Приёмка"
