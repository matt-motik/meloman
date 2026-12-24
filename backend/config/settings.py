"""Настройки Django.

Всё, что отличается между разработкой, тестами и NAS, задаётся переменными
окружения. Список переменных с пояснениями — в `.env.template` в корне репозитория.
"""

import tomllib
from datetime import timedelta
from pathlib import Path

import environ
from celery.schedules import crontab

BASE_DIR = Path(__file__).resolve().parent.parent

# Версия проекта хранится в одном месте — в pyproject.toml.
with (BASE_DIR / "pyproject.toml").open("rb") as pyproject:
    VERSION: str = tomllib.load(pyproject)["project"]["version"]

env = environ.Env()
# Локальный .env лежит в корне репозитория рядом с шаблоном. В Docker переменные
# приходят из окружения контейнера, и файла может не быть.
environ.Env.read_env(BASE_DIR.parent / ".env")

SECRET_KEY = env.str("SECRET_KEY")
DEBUG = env.bool("DEBUG", default=False)
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "django_filters",
    "corsheaders",
    "drf_spectacular",
    "apps.core",
    "apps.users",
    "apps.catalog",
    "apps.intake",
    "apps.reports",
    "apps.audit",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Только PostgreSQL: поиск похожих имён держится на расширении pg_trgm.
DATABASES = {
    "default": env.db_url("DATABASE_URL", default="postgres:///meloman"),
}

AUTH_USER_MODEL = "users.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "ru"
TIME_ZONE = env.str("TIME_ZONE", default="Europe/Moscow")
USE_I18N = True
USE_TZ = True

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_PAGINATION_CLASS": "apps.core.pagination.PageNumberPagination",
    "PAGE_SIZE": 50,
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "apps.core.filters.SearchFilter",
        "apps.core.filters.OrderingFilter",
    ],
    "DEFAULT_THROTTLE_RATES": {"login": "10/min"},
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env.int("JWT_ACCESS_MINUTES", default=15)),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=env.int("JWT_REFRESH_DAYS", default=30)),
    # Каждое обновление выдаёт новый refresh, старый сразу отзывается:
    # украденный refresh работает не больше одного раза.
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
}

CORS_ALLOWED_ORIGINS = env.list("CORS_ALLOWED_ORIGINS", default=[])

REDIS_URL = env.str("REDIS_URL", default="redis://localhost:6379/0")

# Один кэш на веб и воркеры: сброс кэша настроек сразу виден всем процессам.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_URL,
    },
}

CELERY_BROKER_URL = REDIS_URL
CELERY_TIMEZONE = TIME_ZONE
# Результаты задач не используются: итоги сканирования пишутся в журнал.
CELERY_TASK_IGNORE_RESULT = True
CELERY_BEAT_SCHEDULE = {
    # Интервал сканирования хранится в настройках сервиса и меняется без
    # перезапуска, поэтому beat раз в минуту проверяет, пора ли сканировать.
    "scan-tick": {"task": "apps.intake.tasks.scan_tick", "schedule": 60.0},
    "flush-expired-tokens": {
        "task": "apps.users.tasks.flush_expired_tokens",
        "schedule": crontab(hour=4, minute=0),
    },
}

MUSICBRAINZ_ENABLED = env.bool("MUSICBRAINZ_ENABLED", default=True)
MUSICBRAINZ_URL = env.str("MUSICBRAINZ_URL", default="https://musicbrainz.org/ws/2/")
MUSICBRAINZ_CONTACT = env.str(
    "MUSICBRAINZ_CONTACT", default="https://github.com/matt-motik/meloman"
)
# Обложки издания берутся из Cover Art Archive. При выключенном MusicBrainz он не используется.
COVERART_URL = env.str("COVERART_URL", default="https://coverartarchive.org/")

# ffmpeg режет образы с CUE на треки. По умолчанию ищется в PATH.
FFMPEG_BINARY = env.str("FFMPEG_BINARY", default="ffmpeg")

# Папка с музыкой, которую видят и Django, и Nginx. Задана — треки для прослушивания отдаёт
# Nginx: перемотка работает, и Gunicorn не занят, пока трек играет. Пусто (разработка
# без Docker) — отдаёт сам Django, целиком и без перемотки.
AUDIO_ACCEL_ROOT = env.str("AUDIO_ACCEL_ROOT", default="")

SPECTACULAR_SETTINGS = {
    "TITLE": "Meloman API",
    "DESCRIPTION": (
        "API каталогизатора lossless-коллекции: приёмка альбомов из Incoming, "
        "медиатека, словарь исполнителей, пользователи и журнал действий.\n\n"
        "Все методы, кроме входа и прослушивания трека по ссылке из его карточки, "
        "требуют токен: получите его в `POST /api/v1/auth/token/` и нажмите Authorize."
    ),
    "VERSION": VERSION,
    # Одно перечисление в карточке кандидата и в наборе выбора — одна схема.
    "ENUM_NAME_OVERRIDES": {
        "DuplicateDecisionEnum": "apps.intake.models.DuplicateDecision",
        "CoverSourceEnum": "apps.intake.models.CoverSource",
        # У кандидата и у сообщения об ошибке поле `status` — без своих имён схема
        # назвала бы перечисления по хешу.
        "CandidateStatusEnum": "apps.intake.models.CandidateStatus",
        "ReportStatusEnum": "apps.reports.models.ReportStatus",
    },
    # Порядок разделов в Swagger — как идёт работа с сервисом.
    "TAGS": [
        {"name": "Авторизация"},
        {"name": "Профиль"},
        {
            "name": "Входящие",
            "description": (
                "Сканирование Incoming и приёмка альбомов.\n\n"
                "Статусы кандидата и переходы:\n\n"
                "```\n"
                "new → analyzing → ready | error          разбор\n"
                "ready → in_progress                      взять в работу\n"
                "in_progress → ready                      вернуть в очередь\n"
                "in_progress → adding → accepted          подтвердить → альбом в коллекции\n"
                "adding → in_progress                     не удалось: всё откатилось\n"
                "ready | error | in_progress → rejected   отклонить\n"
                "ready | error | in_progress → new        разобрать заново\n"
                "```\n\n"
                "Пока кандидат в работе, правит его только тот, кто взял."
            ),
        },
        {"name": "Медиатека"},
        {
            "name": "Исполнители",
            "description": (
                "Словарь эталонных имён исполнителей и их псевдонимов: по нему разбор "
                "узнаёт исполнителя в папках и тегах."
            ),
        },
        {"name": "Сообщения об ошибках"},
        {"name": "Журнал"},
        {"name": "Пользователи"},
        {"name": "Настройки"},
    ],
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "SWAGGER_UI_SETTINGS": {"persistAuthorization": True},
}

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.console.EmailBackend",
    },
}
