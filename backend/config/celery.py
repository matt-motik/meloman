"""Приложение Celery: фоновые задачи и расписание.

Воркер и планировщик запускаются из каталога backend:

    uv run celery -A config worker -l info
    uv run celery -A config beat -l info
"""

import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("meloman")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
