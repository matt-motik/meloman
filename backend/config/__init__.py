# Celery подхватывает задачи только после загрузки своего приложения вместе с Django.
from config.celery import app as celery_app

__all__ = ("celery_app",)
