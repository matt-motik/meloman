# Meloman

Каталогизатор lossless-коллекции для домашнего NAS: разбирает новые альбомы из папки Incoming, приводит в порядок теги и имена исполнителей и складывает их в коллекцию Lyrion Music Server.

Проект в разработке.

## Разработка

Нужны Python 3.14, [uv](https://docs.astral.sh/uv/) и ffmpeg: он режет образы с CUE на треки.
Если ffmpeg нет в PATH, путь к нему задаёт переменная `FFMPEG_BINARY`.

```bash
cp .env.template .env    # и вписать SECRET_KEY
cd backend
uv sync
uv run python manage.py migrate
uv run python manage.py createsuperuser
uv run python manage.py runserver
```

Документация API: http://127.0.0.1:8000/api/docs/ (Swagger) и http://127.0.0.1:8000/api/redoc/.

Линтеры, типы и тесты:

```bash
cd backend
uv run ruff check .
uv run ruff format .
uv run mypy .
uv run pytest --cov
```

Ruff и mypy также запускаются перед каждым коммитом через pre-commit:

```bash
uv run --project backend pre-commit install
```
