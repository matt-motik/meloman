# Один образ на три службы: web (Gunicorn), worker и beat (Celery).
# Чем запускать worker и beat, сказано в docker-compose.yml.
FROM python:3.14-slim

# ffmpeg режет образы с CUE на треки.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Сначала только зависимости: при правке кода этот слой берётся из кэша.
# uv нужен лишь на время установки и в образ не попадает.
COPY pyproject.toml uv.lock ./
RUN --mount=from=ghcr.io/astral-sh/uv:0.12.5,source=/uv,target=/bin/uv \
    uv sync --locked --no-dev --no-install-project

COPY . .

# Compose запускает контейнеры от владельца папки с музыкой, а его UID на NAS
# заранее неизвестен. Поэтому папка статики открыта на запись всем: из неё
# Docker создаёт общий с Nginx том, и collectstatic должен в него писать.
RUN useradd --no-create-home --uid 1000 meloman \
    && mkdir staticfiles \
    && chmod 777 staticfiles
USER meloman

EXPOSE 8000

# Управляющий сокет Gunicorn создаётся в домашней папке, а у пользователя
# контейнера её нет.
CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py collectstatic --noinput && exec gunicorn config.wsgi --bind 0.0.0.0:8000 --workers 2 --no-control-socket"]
