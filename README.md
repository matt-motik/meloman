# Meloman — каталогизатор lossless-коллекции для домашнего NAS

[![CI](https://github.com/matt-motik/meloman/actions/workflows/ci.yml/badge.svg)](https://github.com/matt-motik/meloman/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.14+-blue.svg)](https://www.python.org/)
[![Django](https://img.shields.io/badge/Django-6.1+-green.svg)](https://www.djangoproject.com/)
[![DRF](https://img.shields.io/badge/DRF-3.18+-red.svg)](https://www.django-rest-framework.org/)
[![Ruff](https://img.shields.io/badge/Ruff-0.17+-purple.svg)](https://docs.astral.sh/ruff/)

Бэкенд сервиса, который разбирает новые альбомы из папки Incoming, приводит в порядок теги и имена исполнителей и складывает альбомы в коллекцию Lyrion Music Server (LMS). Сканер собирает варианты из тегов, CUE, имён папок и MusicBrainz, а решение по каждому альбому принимает человек. Работает в Docker на NAS, наружу отдаёт REST API.

## 🚀 Возможности программы

- **Сканирование Incoming** по запросу и по расписанию из настроек; папка разбирается, только когда её файлы перестали меняться
- **Форматы**: FLAC, APE, WavPack, WAV, AIFF, ALAC, DSF, DFF, MP3, OGG, Opus, AAC
- **Многодисковые альбомы**: папка с подпапками `CD1`, `Disc 2` и соседние папки дисков — один кандидат
- **Разбор тегов и CUE**: альбом, исполнитель, треки, время начала трека в образе
- **Кодировки**: теги и CUE в cp1251 и «кракозябры» распознаются и исправляются (`charset-normalizer`)
- **Имена папок и файлов** как источник, если тегов нет
- **Варианты по каждому полю** с источником и достоверностью: исполнитель, альбом, год, жанр, издание, названия треков
- **Словарь исполнителей**: эталонные имена, уточнения для тёзок, псевдонимы, имя для сортировки; похожие имена ищутся через `pg_trgm`
- **Стиль регистра** для новых исполнителей и названий: «Каждое Слово С Заглавной», «Только первое слово», «Как есть»
- **Дубликаты**: похожий альбом в коллекции с учётом издания и качества; решение — отдельное издание, замена, дополнение или отказ
- **MusicBrainz и Cover Art Archive**: поиск изданий при разборе и вручную, варианты изданий выбирает человек
- **Приёмка**: очередь, взятие в работу, правка только тем, кто взял, возврат в очередь, подтверждение или отклонение, история кандидата
- **Добавление в коллекцию в фоне**: бэкап исходной папки, нарезка образа с CUE на треки FLAC без потерь, теги по белому списку, обложка `cover.jpg` и по желанию в тегах, раскладка по шаблону папок, откат всего при сбое
- **Оповещение LMS**: после изменений в коллекции LMS получает команду обновить библиотеку через JSON-RPC
- **Медиатека**: альбомы и треки, поиск, фильтры по исполнителю, жанру, году и формату; правка с переименованием папки и перезаписью тегов в фоне
- **Исполнители**: создание, переименование, слияние с перезаписью тегов, удаление
- **Корзина**: альбомы и папки отклонённых кандидатов, восстановление, окончательная очистка только владельцем и только по перечню
- **Сообщения об ошибках** в альбоме или треке: создано → в работе → исправлено или отклонено
- **Роли и права**: пять ролей на группах Django, дополнительные права выдаёт владелец; JWT с ротацией refresh-токенов
- **Журнал действий**: сканирование, приёмка, правки, переносы, удаления и ошибки — с пользователем и временем
- **Настройки сервиса**: пути, шаблон папок, стиль регистра, адрес LMS, расписание; меняются владельцем без перезапуска
- **Документация API**: Swagger и Redoc (`drf-spectacular`), схема проверяется в CI
- **Docker Compose**: PostgreSQL, Redis, Gunicorn, Celery worker и beat, Nginx одной командой
- **CI на GitHub Actions**: линтеры, типы, тесты, сборка образа, публикация в GHCR по тегу версии

## 📋 Содержание

- [Технологии](#технологии)
- [Установка](#установка)
  - [Docker Compose](#docker)
  - [Без Docker](#без-docker)
- [Конфигурация](#конфигурация)
  - [Безопасность и секреты](#секреты)
- [CI/CD на GitHub Actions](#ci-cd)
- [Использование](#использование)
  - [Документация API](#документация-api)
  - [Авторизация](#авторизация)
  - [Путь альбома от Incoming до LMS](#путь-альбома)
  - [Эндпоинты API](#эндпоинты)
  - [Примеры запросов](#примеры)
  - [Фоновые задачи](#фоновые-задачи)
  - [Роли и права](#права)
  - [Настройки сервиса и журнал](#настройки)
- [Админ-панель](#админ-панель)
- [Разработка](#разработка)
  - [Структура проекта](#структура-проекта)
  - [Линтеры и форматирование](#линтеры)
  - [Тесты](#тесты)
  - [Документация по коду](#документация-по-коду)
- [To do](#to-do)
- [Команда проекта](#команда-проекта)

<div id="технологии"></div>

## Технологии

| Компонент | Технология |
|-----------|------------|
| **Язык** | Python 3.14 |
| **Фреймворк** | Django 6.1 |
| **API** | Django REST framework 3.18 |
| **Фильтрация** | django-filter |
| **Авторизация** | Simple JWT |
| **Документация API** | drf-spectacular (OpenAPI 3, Swagger, Redoc) |
| **CORS** | django-cors-headers |
| **Очередь задач** | Celery, celery beat |
| **Брокер и кэш** | Redis |
| **База данных** | PostgreSQL 18, расширение pg_trgm |
| **Теги** | mutagen |
| **Нарезка образов** | ffmpeg |
| **Кодировки** | charset-normalizer |
| **Обложки** | Pillow |
| **HTTP-клиент** | httpx |
| **Внешние сервисы** | MusicBrainz, Cover Art Archive, JSON-RPC API Lyrion Music Server |
| **Управление зависимостями** | uv |
| **Контейнеризация** | Docker, Docker Compose |
| **WSGI-сервер** | Gunicorn |
| **Веб-сервер** | Nginx |
| **CI/CD** | GitHub Actions, GitHub Container Registry |
| **Линтинг** | Ruff |
| **Типизация** | mypy |
| **Тесты** | pytest, pytest-django, pytest-cov, factory-boy, respx |
| **Pre-commit** | pre-commit |

<div id="установка"></div>

## Установка

```bash
git clone https://github.com/matt-motik/meloman.git
cd meloman
cp .env.template .env
```

Заполните `.env` (см. [Конфигурация](#конфигурация)), затем выберите способ запуска.

<div id="docker"></div>

### 🐳 Запуск через Docker Compose

Нужны Docker и Docker Compose v2 (команда `docker compose`). В `.env` обязательно заполнить `SECRET_KEY`, `POSTGRES_PASSWORD`, `MUSIC_ROOT` и вписать в `ALLOWED_HOSTS` адрес, по которому сервис будут открывать (на NAS — его адрес и имя в домашней сети). При запуске на своём компьютере `PUID` и `PGID` — свои (`id -u`, `id -g`), а `MUSIC_ROOT` — папка с музыкой на нём.

Локально образ собирается из исходников:

```bash
docker compose up -d --build
```

На NAS исходники не нужны: достаточно `docker-compose.yml`, `.env` и `deploy/nginx/default.conf` в одной папке, образ скачивается из GHCR:

```bash
docker compose pull && docker compose up -d
```

| Служба | Образ | Что делает | Доступ |
|--------|-------|------------|--------|
| `postgres` | `postgres:18` | База данных, данные в томе `postgres` | только внутри сети Docker |
| `redis` | `redis:8-alpine` | Очередь Celery и кэш | только внутри сети Docker |
| `web` | `ghcr.io/matt-motik/meloman` | При старте применяет миграции и собирает статику, затем Gunicorn с двумя воркерами | через Nginx |
| `worker` | `ghcr.io/matt-motik/meloman` | Celery worker на два процесса: сканирование, разбор, добавление в коллекцию, файлы после правок | — |
| `beat` | `ghcr.io/matt-motik/meloman` | Расписание задач Celery | — |
| `nginx` | `nginx:alpine` | Проксирует `/api/` и `/admin/` в `web`, раздаёт статику, с `/` ведёт в Swagger | `http://<адрес>:8090/` |

`web`, `worker` и `beat` стартуют, когда PostgreSQL и Redis прошли healthcheck. Наружу открыт только порт Nginx (`HTTP_PORT`, по умолчанию 8090: порты 5000 и 5001 на NAS занимает DSM, 9000 — LMS). У каждой службы свой лимит памяти: `postgres` 512m, `redis` 128m, `web` 512m, `worker` 2g (ffmpeg и разбор — самая тяжёлая работа), `beat` 256m, `nginx` 64m.

**Папка с музыкой.** `MUSIC_ROOT` подключается в контейнеры целиком как `/music`. Incoming, коллекция, корзина и бэкапы должны лежать внутри неё, на одном томе: тогда перенос альбома — переименование, а не копирование. Пути к папкам задаются в [настройках сервиса](#настройки): по умолчанию `/music/incoming`, `/music/collection`, `/music/trash`, `/music/backup`. Если папки называются иначе (на NAS это `Incoming`, `Collection`, `Trash`, `Backups`), поменяйте пути после первого входа.

**Владелец файлов.** Контейнеры `web`, `worker` и `beat` работают не от root, а от пользователя `PUID:PGID` — владельца папки с музыкой. Новые файлы коллекции остаются его файлами, и DSM с LMS работают с ними как раньше.

Первый пользователь — суперпользователь, ему нужна роль «Владелец»:

```bash
docker compose exec web python manage.py createsuperuser
```

Затем Admin → Пользователи → созданный пользователь, в блоке «Права доступа» поле «Группы»: добавить «Владелец» и сохранить. Остальных пользователей владелец создаёт через API (`POST /api/v1/users/`) или в Admin.

Адреса:

| Адрес | Что там |
|-------|---------|
| `http://<адрес>:8090/api/docs/` | Swagger |
| `http://<адрес>:8090/api/redoc/` | Redoc |
| `http://<адрес>:8090/admin/` | Admin |

Команды:

```bash
docker compose ps -a                                   # состояние служб
docker compose logs -f web worker beat                 # логи
docker stats --no-stream                               # память по контейнерам
docker compose restart worker                          # перезапуск одной службы
docker compose exec postgres pg_dump -U meloman meloman > backup.sql  # бэкап базы
docker compose down                                    # остановить, база остаётся в томе
docker compose down -v                                 # остановить и удалить тома вместе с базой
```

Конкретную версию образа вместо `latest` задаёт `IMAGE_TAG` в `.env`. После обновления: `docker compose pull && docker compose up -d`, миграции применит `web` при старте.

<div id="без-docker"></div>

### 💻 Локальный запуск без Docker

Нужны Python 3.14, [uv](https://docs.astral.sh/uv/), PostgreSQL 15+, Redis и ffmpeg. Если ffmpeg нет в PATH, путь к нему задаёт `FFMPEG_BINARY`.

```bash
# Arch, Manjaro
sudo pacman -S postgresql redis ffmpeg

# Ubuntu, Debian
sudo apt install postgresql redis-server ffmpeg
```

База создаётся пустой, расширение `pg_trgm` включит миграция. По умолчанию Django подключается через сокет под своим пользователем ОС (`DATABASE_URL=postgres:///meloman`):

```bash
createdb meloman
```

Для разработки в `.env` удобно поставить `DEBUG=True`. Затем:

```bash
cd backend
uv sync
uv run python manage.py migrate
uv run python manage.py createsuperuser
uv run python manage.py runserver
```

API доступно по адресу http://127.0.0.1:8000/api/v1/, Swagger — http://127.0.0.1:8000/api/docs/.

Сканирование, разбор и добавление в коллекцию идут в Celery. Worker и beat запускаются в отдельных терминалах:

```bash
cd backend
uv run celery -A config worker -l info
uv run celery -A config beat -l info
```

Пути к папкам с музыкой задаются в настройках сервиса (`PATCH /api/v1/settings/` или Admin).

<div id="конфигурация"></div>

## ⚙️ Конфигурация

### Переменные окружения

Один `.env` в корне репозитория читают и Django при разработке, и Docker Compose. Подробные пояснения к каждой переменной — в [`.env.template`](.env.template).

| Переменная | Описание | По умолчанию |
|------------|----------|--------------|
| **SECRET_KEY** | Секретный ключ Django, без символа `$` | — |
| **DEBUG** | Режим отладки, на NAS только `False` | False |
| **ALLOWED_HOSTS** | Имена и адреса, по которым открывают сервис | localhost,127.0.0.1 |
| **DATABASE_URL** | Подключение к PostgreSQL; в Docker задаётся в `docker-compose.yml` | postgres:///meloman |
| **TIME_ZONE** | Часовой пояс журнала, Admin и расписания | Europe/Moscow |
| **JWT_ACCESS_MINUTES** | Срок жизни access-токена, минуты | 15 |
| **JWT_REFRESH_DAYS** | Срок жизни refresh-токена, дни | 30 |
| **CORS_ALLOWED_ORIGINS** | Адреса фронтенда на другом домене или порту | — |
| **REDIS_URL** | Redis для Celery и кэша; в Docker задаётся в `docker-compose.yml` | redis://localhost:6379/0 |
| **MUSICBRAINZ_ENABLED** | Искать альбомы в MusicBrainz при разборе | True |
| **MUSICBRAINZ_URL** | Адрес API MusicBrainz или своего зеркала | https://musicbrainz.org/ws/2/ |
| **MUSICBRAINZ_CONTACT** | Контакт для User-Agent запросов в MusicBrainz | https://github.com/matt-motik/meloman |
| **COVERART_URL** | Адрес Cover Art Archive | https://coverartarchive.org/ |
| **FFMPEG_BINARY** | Путь к ffmpeg, если его нет в PATH | ffmpeg |

Только для Docker Compose:

| Переменная | Описание | По умолчанию |
|------------|----------|--------------|
| **MUSIC_ROOT** | Папка с музыкой на хосте, в контейнерах — `/music` | — |
| **PUID**, **PGID** | Владелец папки с музыкой: от него работают контейнеры | 1000 |
| **HTTP_PORT** | Порт, на котором открывается сервис | 8090 |
| **POSTGRES_PASSWORD** | Пароль базы, только латинские буквы и цифры | — |
| **IMAGE_TAG** | Метка образа: `latest` или номер версии | latest |

`POSTGRES_PASSWORD` задаётся один раз: PostgreSQL создаёт пользователя при первом запуске, пока том пустой. Если потом поменять пароль в `.env`, сервис перестанет подключаться к базе.

<div id="секреты"></div>

### 🔒 Безопасность и секреты

Сервис рассчитан на домашнюю сеть и работает по HTTP, наружу из дома не публикуется. Что сделано:

- `.env` в `.gitignore` и `.dockerignore`: секреты не попадают ни в репозиторий, ни в образ, на NAS лежат только в `.env` рядом с `docker-compose.yml`
- наружу открыт только Nginx; PostgreSQL, Redis и Gunicorn доступны лишь внутри сети Docker
- контейнеры с кодом работают от владельца папки с музыкой, а не от root; Nginx видит музыку только на чтение
- все методы API, кроме входа и обновления токенов, требуют JWT; вход ограничен 10 попытками в минуту с адреса, удачные и неудачные попытки пишутся в журнал
- refresh-токен одноразовый: при обновлении выдаётся новый, старый отзывается; выход отзывает refresh текущего устройства
- Nginx затирает присланный клиентом `X-Forwarded-For`, поэтому адрес в журнале и лимит попыток подделать нельзя
- открытой регистрации нет, учётные записи создаёт владелец

<div id="ci-cd"></div>

## 🔄 CI/CD на GitHub Actions

Workflow: [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

| Задача | Что делает |
|--------|------------|
| `backend` | Поднимает PostgreSQL 18, ставит зависимости (`uv sync --locked`), запускает `ruff check`, `ruff format --check`, `mypy`, проверку схемы OpenAPI и тесты с покрытием. Redis не нужен: в тестах кэш в памяти, задачи Celery подменяются |
| `image` | Запускается, только если `backend` прошёл. Собирает образ `linux/amd64` из `backend/Dockerfile`, с тегом версии публикует его в `ghcr.io/matt-motik/meloman` |

| Событие | backend | сборка образа | публикация в GHCR |
|---------|:-------:|:-------------:|:-----------------:|
| push в `main` и `develop`, Pull Request | ✅ | ✅ | — |
| тег `v*` | ✅ | ✅ | ✅ `<версия>` и `latest` |
| ручной запуск (**Run workflow**) | ✅ | ✅ | ✅ `latest` |

Образ собирается в каждом запуске, чтобы поломка `Dockerfile` была видна сразу, а публикуется только версия. Для входа в GHCR используется встроенный `GITHUB_TOKEN`, отдельный секрет не нужен. NAS сам образы не собирает, а скачивает готовые.

<div id="использование"></div>

## 💻 Использование

<div id="документация-api"></div>

### 📘 Документация API

| URL | Описание |
|-----|----------|
| `/api/docs/` | Swagger UI: описание и проверка запросов |
| `/api/redoc/` | Redoc: описание API |
| `/api/schema/` | Схема OpenAPI 3 (`?format=json` — в JSON) |

Документация открыта без входа. Чтобы выполнять запросы из Swagger, получите токен в `POST /api/v1/auth/token/`, нажмите **Authorize** и вставьте `access`. Разделы Swagger идут в том порядке, в каком идёт работа с сервисом; у раздела «Входящие» — схема статусов кандидата.

Все методы API — под `/api/v1/`, документация — без версии.

<div id="авторизация"></div>

### 🔐 Авторизация

Все методы, кроме входа и обновления токенов, требуют заголовок:

```
Authorization: Bearer <access>
```

| Метод | URL | Описание |
|-------|-----|----------|
| POST | `/api/v1/auth/token/` | Вход: пара `access` и `refresh` по `username` и `password` |
| POST | `/api/v1/auth/token/refresh/` | Новая пара токенов по `refresh`, старый `refresh` отзывается |
| POST | `/api/v1/auth/logout/` | Выход: отзывает `refresh` текущего устройства |

Access живёт 15 минут, refresh — 30 дней (`JWT_ACCESS_MINUTES`, `JWT_REFRESH_DAYS`). Просроченные refresh-токены удаляет из базы ночная задача.

<div id="путь-альбома"></div>

### 🎵 Путь альбома от Incoming до LMS

1. Музыка попадает в Incoming: копированием с компьютера или из торрент-клиента.
2. Сканирование (по расписанию или `POST /api/v1/scan/`) находит новые и изменённые папки. Каждая папка альбома становится кандидатом, но только когда её файлы не менялись `settle_minutes` минут — недокачанное не разбирается.
3. Разбор в фоне: теги, CUE, кодировки, имена папок и файлов, словарь исполнителей, MusicBrainz и Cover Art Archive. Для каждого поля — варианты с источником и достоверностью, похожие исполнители из словаря и похожие альбомы коллекции.
4. Человек с ролью «Пополнение» берёт кандидата в работу, выбирает варианты полей, исполнителя, обложку, решение по дубликату и подтверждает. Можно вернуть кандидата в очередь, отклонить или разобрать заново.
5. Добавление в фоне, по одному альбому за раз: исходные папки переезжают в бэкап, образы с CUE режутся на треки FLAC без потерь, в файлы пишутся теги, обложка ложится в `cover.jpg`, альбом раскладывается по шаблону папок вместе со сканами и логами. Новый исполнитель становится эталоном в словаре. После успеха бэкап удаляется, при сбое всё откатывается и файлы возвращаются в Incoming.
6. LMS получает команду обновить библиотеку и видит альбом.

Отклонённый кандидат уезжает в `rejected/` внутри корзины, чтобы следующее сканирование не нашло его снова.

| Статус | Название | Что значит |
|--------|----------|------------|
| `new` | Новый | Найден сканированием, ждёт разбора |
| `analyzing` | Анализ | Идёт разбор |
| `ready` | Готов к проверке | В очереди, его можно взять в работу |
| `error` | Ошибка разбора | Разобрать не удалось: разобрать заново или отклонить |
| `in_progress` | В работе | Закреплён за тем, кто взял; править может только он |
| `adding` | Добавляется | Подтверждён, идёт добавление в коллекцию |
| `accepted` | Принят | Альбом в коллекции |
| `rejected` | Отклонён | Папка в корзине |

```text
new → analyzing → ready | error          разбор
ready → in_progress                      взять в работу
in_progress → ready                      вернуть в очередь
in_progress → adding → accepted          подтвердить → альбом в коллекции
adding → in_progress                     не удалось: всё откатилось
ready | error | in_progress → rejected   отклонить
ready | error | in_progress → new        разобрать заново
```

<div id="эндпоинты"></div>

### 🌐 Эндпоинты API

Пути — от `/api/v1/`. Подробно, с параметрами, телами и ошибками, — в Swagger.

**Профиль**

| Метод | URL | Описание |
|-------|-----|----------|
| GET, PATCH | `/users/me/` | Свой профиль |
| POST | `/users/me/password/` | Сменить свой пароль |

**Входящие**

| Метод | URL | Описание |
|-------|-----|----------|
| GET | `/scan/` | Состояние сканирования и следующий запуск по расписанию |
| POST | `/scan/` | Запустить сканирование Incoming |
| GET | `/candidates/` | Очередь: фильтры по статусу, папке и дубликату, поиск, сортировка |
| GET | `/candidates/{id}/` | Карточка: треки, варианты полей, обложки, похожие исполнители и альбомы, ошибки разбора |
| GET | `/candidates/{id}/history/` | История: кто брал, что менял, чем закончилось |
| GET | `/candidates/{id}/covers/{cover_id}/` | Картинка варианта обложки |
| POST | `/candidates/{id}/take/` | Взять в работу |
| PUT | `/candidates/{id}/selection/` | Сохранить выбор: поля, исполнитель, обложка, решение по дубликату |
| GET | `/candidates/{id}/musicbrainz-search/` | Искать издание в MusicBrainz вручную |
| POST | `/candidates/{id}/musicbrainz-release/` | Выбрать издание MusicBrainz |
| POST | `/candidates/{id}/accept/` | Подтвердить: добавление в коллекцию в фоне |
| POST | `/candidates/{id}/reject/` | Отклонить |
| POST | `/candidates/{id}/return/` | Вернуть в очередь |
| POST | `/candidates/{id}/reparse/` | Разобрать заново |

**Медиатека**

| Метод | URL | Описание |
|-------|-----|----------|
| GET | `/albums/` | Альбомы: поиск, фильтры по исполнителю, жанру, году и формату, сортировка |
| GET, PATCH | `/albums/{id}/` | Карточка альбома с дисками и треками; правка |
| GET | `/albums/{id}/cover/` | Обложка альбома |
| POST | `/albums/{id}/trash/` | Убрать в корзину |
| POST | `/albums/{id}/restore/` | Восстановить из корзины |
| GET | `/tracks/` | Треки: поиск и фильтры |
| GET, PATCH | `/tracks/{id}/` | Трек; правка |
| GET | `/genres/` | Жанры коллекции |
| GET | `/trash/` | Корзина: альбомы и папки отклонённых с размерами |
| POST | `/trash/purge/` | Очистить корзину: удаляется только перечисленное |

**Исполнители**

| Метод | URL | Описание |
|-------|-----|----------|
| GET, POST | `/artists/` | Словарь: поиск по имени и псевдонимам, число альбомов; добавить эталон |
| GET, PATCH, DELETE | `/artists/{id}/` | Карточка с псевдонимами и альбомами; правка; удаление |
| POST | `/artists/{id}/merge/` | Слить с другим исполнителем |

**Сообщения об ошибках**

| Метод | URL | Описание |
|-------|-----|----------|
| GET, POST | `/reports/` | Сообщения; сообщить об ошибке в альбоме или треке |
| GET | `/reports/{id}/` | Карточка сообщения |
| POST | `/reports/{id}/take/` | Взять в работу |
| POST | `/reports/{id}/resolve/` | Закрыть: исправлено или отклонено |

**Журнал**

| Метод | URL | Описание |
|-------|-----|----------|
| GET | `/journal/` | Журнал: фильтры по пользователю, действию, времени и объекту |
| GET | `/journal/{id}/` | Запись журнала |

**Пользователи и настройки**

| Метод | URL | Описание |
|-------|-----|----------|
| GET, POST | `/users/` | Пользователи; создать |
| GET, PATCH | `/users/{id}/` | Пользователь: роли, дополнительные права |
| POST | `/users/{id}/block/` | Заблокировать |
| POST | `/users/{id}/unblock/` | Разблокировать |
| POST | `/users/{id}/password/` | Задать пароль |
| GET | `/roles/` | Роли и их права |
| GET | `/permissions/` | Права, которые можно выдать дополнительно |
| GET, PATCH | `/settings/` | Настройки сервиса и состояние папок |

Списки выводятся постранично, по 50 записей: `?page=2`, `?page_size=100` (не больше 200). Корзина и справочники (жанры, роли, права) — без пагинации.

<div id="примеры"></div>

### 🧪 Примеры запросов

Главный сценарий через `curl`, токен из ответа достаёт `jq`. Адрес — для Docker; при `runserver` это `http://127.0.0.1:8000/api/v1`.

```bash
API=http://localhost:8090/api/v1
```

Вход:

```bash
TOKEN=$(curl -s -X POST $API/auth/token/ -H 'Content-Type: application/json' \
  -d '{"username": "owner", "password": "<пароль>"}' | jq -r .access)
```

Запустить сканирование Incoming — ответ `202`, разбор идёт в фоне:

```bash
curl -s -X POST $API/scan/ -H "Authorization: Bearer $TOKEN"
```

Очередь Входящих — кандидаты, готовые к проверке:

```bash
curl -s "$API/candidates/?status=ready" -H "Authorization: Bearer $TOKEN" | jq '.results[] | {id, detected_artist, detected_album, confidence}'
```

Взять кандидата в работу:

```bash
curl -s -X POST $API/candidates/1/take/ -H "Authorization: Bearer $TOKEN"
```

Подтвердить. Исполнитель здесь новый — он станет эталоном в словаре; существующего указывают по ID: `{"artist": {"id": 3}}`. Остальные поля — как их отметил разбор:

```bash
curl -s -X POST $API/candidates/1/accept/ -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"artist": {"name": "Within Temptation"}}'
```

Поиск в медиатеке — по названию альбома, исполнителю и трекам:

```bash
curl -s "$API/albums/?search=within&ordering=year" -H "Authorization: Bearer $TOKEN"
```

<div id="фоновые-задачи"></div>

### ⏱️ Фоновые задачи

Celery настроен в `config/celery.py`, брокер — Redis. Время в расписании — по `TIME_ZONE`.

| Задача | Запуск | Что делает |
|--------|--------|------------|
| `apps.intake.tasks.scan_tick` | beat, раз в минуту | Запускает сканирование, если по интервалу из настроек подошло время. Интервал меняется без перезапуска |
| `apps.intake.tasks.scan_incoming` | `POST /scan/` или `scan_tick` | Сканирует Incoming и ставит в очередь разбор новых и изменённых папок. Одно сканирование за раз |
| `apps.intake.tasks.analyze_candidate` | после сканирования, «Разобрать заново» | Разбирает одного кандидата |
| `apps.intake.tasks.add_to_collection` | после «Подтвердить» | Добавляет альбом в коллекцию; альбомы идут по одному |
| `apps.intake.tasks.move_rejected` | после «Отклонить» | Переносит папку отклонённого кандидата в корзину |
| `apps.catalog.tasks.sync_album_files` | после правки альбома, трека или исполнителя, слияния, восстановления из корзины | Переименовывает папку и файлы по шаблону, переписывает теги |
| `apps.catalog.tasks.rescan_lms` | через 30 секунд после изменений в коллекции | Просит LMS обновить библиотеку, одним запуском на все изменения; итог — в журнале |
| `apps.users.tasks.flush_expired_tokens` | beat, каждый день в 04:00 | Удаляет из базы просроченные refresh-токены |

<div id="права"></div>

### 👥 Роли и права

Роли — группы Django, их права складываются: пользователь может быть, например, и в «Пополнении», и в «Редактировании». Сверх ролей владелец выдаёт отдельные права (`extra_permissions` пользователя, список — `GET /api/v1/permissions/`). Права проверяются на каждом методе через permissions DRF.

| Действие | Слушатель | Пополнение | Редактирование | Удаление | Владелец |
|----------|:---------:|:----------:|:--------------:|:--------:|:--------:|
| Медиатека, исполнители, Входящие, журнал — просмотр | ✅ | ✅ | ✅ | ✅ | ✅ |
| Сообщить об ошибке | ✅ | ✅ | ✅ | ✅ | ✅ |
| Сканирование, взять в работу, выбор, подтвердить, отклонить | ❌ | ✅ | ❌ | ❌ | ✅ |
| Добавить исполнителя | ❌ | ✅ | ✅ | ❌ | ✅ |
| Правка альбомов, треков и исполнителей, слияние | ❌ | ❌ | ✅ | ❌ | ✅ |
| Разбор сообщений об ошибках | ❌ | ❌ | ✅ | ❌ | ✅ |
| Убрать в корзину и восстановить, удалить исполнителя | ❌ | ❌ | ❌ | ✅ | ✅ |
| Очистить корзину | ❌ | ❌ | ❌ | ❌ | ✅ |
| Вернуть в очередь чужого кандидата | ❌ | ❌ | ❌ | ❌ | ✅ |
| Пользователи и настройки | ❌ | ❌ | ❌ | ❌ | ✅ |

Заменить альбом в коллекции при подтверждении можно только с правом «Удаление»: старый альбом уходит в корзину. Последнего владельца нельзя заблокировать или лишить роли. Роли и их права описаны в `apps/users/roles.py`.

<div id="настройки"></div>

### 🛠️ Настройки сервиса и журнал

Настройки — одна запись в базе, их меняет владелец через `PATCH /api/v1/settings/` или в Admin, без перезапуска. В ответе `GET` есть `folders`: существует ли каждая папка и можно ли в неё писать.

| Настройка | Что задаёт | По умолчанию |
|-----------|------------|--------------|
| `incoming_path`, `collection_path`, `trash_path`, `backup_path` | Папки Incoming, коллекции, корзины и бэкапов | `/music/incoming` и т. д. |
| `folder_template` | Шаблон папок и файлов коллекции | `{artist}/{year} - {album} ({edition}) [{quality}]/{track:02} - {title}` |
| `case_style` | Стиль регистра новых исполнителей и названий | `title` — Каждое Слово С Заглавной |
| `lms_url` | Адрес LMS для обновления библиотеки | — |
| `scan_interval_minutes` | Интервал сканирования; 0 — только по запросу | 60 |
| `settle_minutes` | Сколько файлы папки не должны меняться перед разбором | 5 |
| `embed_cover` | Прописывать обложку в каждый трек | False |

Подстановки шаблона: `{artist}`, `{album}`, `{year}`, `{edition}`, `{quality}`, `{genre}`, `{disc}`, `{track}`, `{title}`; номер с нулём впереди — `{track:02}`. Подстановка без значения пропадает вместе со скобками вокруг неё: для альбома без года и издания шаблон по умолчанию даст папку `Help! [FLAC 16-44]`.

Журнал (`GET /api/v1/journal/`) хранит все действия: вход, сканирование, разбор, приёмку, правки, переносы файлов, запись тегов, корзину, обновление LMS и ошибки фоновых задач — с пользователем, временем, объектом и подробностями «было — стало». Смотреть журнал может любая роль.

<div id="админ-панель"></div>

## 👤 Админ-панель

Admin доступна по адресу `/admin/`. Входят суперпользователь и пользователи с ролью «Владелец»: когда роль выдают через API, флаг `is_staff` ставится сам.

Зарегистрированы: пользователи и группы-роли, исполнители и псевдонимы, альбомы, треки, кандидаты с треками и вариантами, сообщения об ошибках, журнал, настройки сервиса.

<div id="разработка"></div>

## Разработка

<div id="структура-проекта"></div>

### Структура проекта
<!-- СЕКЦИЯ_AUTO_STRUCTURE: СТАРТ -->
<details>
<summary>📁 Структура проекта (развёрнуть)</summary>

*Этот раздел генерируется автоматически.*

```text
meloman/
├── backend/
│   ├── apps/
│   │   ├── audio/
│   │   │   ├── __init__.py
│   │   │   ├── cue.py
│   │   │   ├── encoding.py
│   │   │   ├── names.py
│   │   │   ├── split.py
│   │   │   ├── tags.py
│   │   │   └── writer.py
│   │   ├── audit/
│   │   │   ├── migrations/
│   │   │   │   ├── 0001_initial.py
│   │   │   │   ├── 0002_alter_journalentry_action.py
│   │   │   │   ├── 0003_candidate_parse_actions.py
│   │   │   │   └── __init__.py
│   │   │   ├── __init__.py
│   │   │   ├── admin.py
│   │   │   ├── apps.py
│   │   │   ├── filters.py
│   │   │   ├── journal.py
│   │   │   ├── models.py
│   │   │   ├── serializers.py
│   │   │   ├── urls.py
│   │   │   └── views.py
│   │   ├── catalog/
│   │   │   ├── migrations/
│   │   │   │   ├── 0001_initial.py
│   │   │   │   ├── 0002_alter_album_options_alter_artist_options.py
│   │   │   │   ├── 0003_trigram_indexes.py
│   │   │   │   ├── 0004_formats_edition_quality.py
│   │   │   │   ├── 0005_artist_name_key.py
│   │   │   │   ├── 0006_album_cover_embedded.py
│   │   │   │   ├── 0007_album_path_unique_among_active.py
│   │   │   │   └── __init__.py
│   │   │   ├── __init__.py
│   │   │   ├── admin.py
│   │   │   ├── apps.py
│   │   │   ├── artists.py
│   │   │   ├── files.py
│   │   │   ├── filters.py
│   │   │   ├── genres.py
│   │   │   ├── keys.py
│   │   │   ├── layout.py
│   │   │   ├── models.py
│   │   │   ├── quality.py
│   │   │   ├── serializers.py
│   │   │   ├── tagging.py
│   │   │   ├── tasks.py
│   │   │   ├── trash.py
│   │   │   ├── urls.py
│   │   │   └── views.py
│   │   ├── core/
│   │   │   ├── migrations/
│   │   │   │   ├── 0001_initial.py
│   │   │   │   ├── 0002_folder_template_quality.py
│   │   │   │   ├── 0003_embed_cover.py
│   │   │   │   └── __init__.py
│   │   │   ├── __init__.py
│   │   │   ├── admin.py
│   │   │   ├── apps.py
│   │   │   ├── files.py
│   │   │   ├── filters.py
│   │   │   ├── locks.py
│   │   │   ├── models.py
│   │   │   ├── openapi.py
│   │   │   ├── pagination.py
│   │   │   ├── permissions.py
│   │   │   ├── serializers.py
│   │   │   ├── urls.py
│   │   │   └── views.py
│   │   ├── intake/
│   │   │   ├── migrations/
│   │   │   │   ├── 0001_initial.py
│   │   │   │   ├── 0002_alter_candidate_options.py
│   │   │   │   ├── 0003_quality_musicbrainz_attempts.py
│   │   │   │   ├── 0004_adding_status_chosen_artist.py
│   │   │   │   ├── 0005_musicbrainz_release_chosen.py
│   │   │   │   ├── 0006_kept_as_is.py
│   │   │   │   ├── 0007_candidate_backup_path.py
│   │   │   │   ├── 0008_candidate_covers.py
│   │   │   │   └── __init__.py
│   │   │   ├── __init__.py
│   │   │   ├── adding.py
│   │   │   ├── admin.py
│   │   │   ├── analysis.py
│   │   │   ├── apps.py
│   │   │   ├── artists.py
│   │   │   ├── chosen.py
│   │   │   ├── collection.py
│   │   │   ├── covers.py
│   │   │   ├── filters.py
│   │   │   ├── images.py
│   │   │   ├── incoming.py
│   │   │   ├── issues.py
│   │   │   ├── models.py
│   │   │   ├── releases.py
│   │   │   ├── scanner.py
│   │   │   ├── selection.py
│   │   │   ├── serializers.py
│   │   │   ├── tagging.py
│   │   │   ├── target.py
│   │   │   ├── tasks.py
│   │   │   ├── trash.py
│   │   │   ├── urls.py
│   │   │   ├── views.py
│   │   │   └── workflow.py
│   │   ├── integrations/
│   │   │   ├── __init__.py
│   │   │   ├── coverart.py
│   │   │   ├── lms.py
│   │   │   └── musicbrainz.py
│   │   ├── reports/
│   │   │   ├── migrations/
│   │   │   │   ├── 0001_initial.py
│   │   │   │   ├── 0002_alter_report_options.py
│   │   │   │   └── __init__.py
│   │   │   ├── __init__.py
│   │   │   ├── admin.py
│   │   │   ├── apps.py
│   │   │   ├── filters.py
│   │   │   ├── models.py
│   │   │   ├── serializers.py
│   │   │   ├── urls.py
│   │   │   └── views.py
│   │   ├── users/
│   │   │   ├── migrations/
│   │   │   │   ├── 0001_initial.py
│   │   │   │   ├── 0002_alter_user_options.py
│   │   │   │   ├── 0003_roles.py
│   │   │   │   └── __init__.py
│   │   │   ├── __init__.py
│   │   │   ├── admin.py
│   │   │   ├── apps.py
│   │   │   ├── filters.py
│   │   │   ├── models.py
│   │   │   ├── roles.py
│   │   │   ├── serializers.py
│   │   │   ├── services.py
│   │   │   ├── tasks.py
│   │   │   ├── tokens.py
│   │   │   ├── urls.py
│   │   │   └── views.py
│   │   └── __init__.py
│   ├── config/
│   │   ├── __init__.py
│   │   ├── asgi.py
│   │   ├── celery.py
│   │   ├── settings.py
│   │   ├── urls.py
│   │   └── wsgi.py
│   ├── tests/
│   │   ├── audio/
│   │   │   ├── __init__.py
│   │   │   ├── conftest.py
│   │   │   ├── test_cue.py
│   │   │   ├── test_encoding.py
│   │   │   ├── test_names.py
│   │   │   ├── test_split.py
│   │   │   ├── test_tags.py
│   │   │   └── test_writer.py
│   │   ├── audit/
│   │   │   ├── __init__.py
│   │   │   ├── test_journal.py
│   │   │   └── test_journal_api.py
│   │   ├── catalog/
│   │   │   ├── __init__.py
│   │   │   ├── test_album_edit_api.py
│   │   │   ├── test_albums_api.py
│   │   │   ├── test_artist_delete.py
│   │   │   ├── test_artist_merge.py
│   │   │   ├── test_artists.py
│   │   │   ├── test_artists_api.py
│   │   │   ├── test_files.py
│   │   │   ├── test_genres_api.py
│   │   │   ├── test_keys.py
│   │   │   ├── test_layout.py
│   │   │   ├── test_lms_tasks.py
│   │   │   ├── test_models.py
│   │   │   ├── test_quality.py
│   │   │   ├── test_sync_task.py
│   │   │   ├── test_tagging.py
│   │   │   ├── test_track_edit_api.py
│   │   │   ├── test_tracks_api.py
│   │   │   ├── test_trash.py
│   │   │   └── test_trash_api.py
│   │   ├── core/
│   │   │   ├── __init__.py
│   │   │   ├── test_files.py
│   │   │   ├── test_locks.py
│   │   │   ├── test_permissions.py
│   │   │   ├── test_service_settings.py
│   │   │   └── test_settings_api.py
│   │   ├── fixtures/
│   │   │   └── musicbrainz/
│   │   │       ├── release_risk_jp.json
│   │   │       ├── search_catno_tocp_65272.json
│   │   │       └── search_risk.json
│   │   ├── intake/
│   │   │   ├── __init__.py
│   │   │   ├── test_accept.py
│   │   │   ├── test_adding.py
│   │   │   ├── test_analysis.py
│   │   │   ├── test_api.py
│   │   │   ├── test_api_covers.py
│   │   │   ├── test_api_musicbrainz.py
│   │   │   ├── test_api_workflow.py
│   │   │   ├── test_artists.py
│   │   │   ├── test_chosen.py
│   │   │   ├── test_collection.py
│   │   │   ├── test_covers.py
│   │   │   ├── test_images.py
│   │   │   ├── test_incoming.py
│   │   │   ├── test_models.py
│   │   │   ├── test_releases.py
│   │   │   ├── test_reparse_reject.py
│   │   │   ├── test_scanner.py
│   │   │   ├── test_selection.py
│   │   │   ├── test_tagging.py
│   │   │   ├── test_target.py
│   │   │   ├── test_tasks.py
│   │   │   ├── test_trash.py
│   │   │   └── test_workflow.py
│   │   ├── integrations/
│   │   │   ├── __init__.py
│   │   │   ├── test_coverart.py
│   │   │   ├── test_lms.py
│   │   │   └── test_musicbrainz.py
│   │   ├── reports/
│   │   │   ├── __init__.py
│   │   │   ├── test_api.py
│   │   │   └── test_models.py
│   │   ├── users/
│   │   │   ├── __init__.py
│   │   │   ├── test_auth.py
│   │   │   ├── test_roles.py
│   │   │   ├── test_tasks.py
│   │   │   └── test_users_api.py
│   │   ├── __init__.py
│   │   ├── audio_files.py
│   │   ├── conftest.py
│   │   ├── factories.py
│   │   ├── images.py
│   │   ├── test_admin.py
│   │   ├── test_api_base.py
│   │   ├── test_api_docs.py
│   │   └── test_smoke.py
│   ├── Dockerfile
│   ├── manage.py
│   ├── pyproject.toml
│   ├── readme_gen.py
│   └── uv.lock
├── deploy/
│   └── nginx/
│       └── default.conf
├── docs/
│   └── api/
├── frontend/
├── coverage.txt
├── docker-compose.yml
└── README.md
```

</details>
<!-- СЕКЦИЯ_AUTO_STRUCTURE: КОНЕЦ -->

<div id="линтеры"></div>

### 🔍 Линтеры и форматирование

`ruff` проверяет и форматирует код, `mypy` проверяет типы. Все команды — из `backend/`:

```bash
cd backend
uv run ruff check .          # линтинг
uv run ruff check --fix .    # автоисправление
uv run ruff format .         # форматирование
uv run mypy .                # проверка типов
uv run python manage.py spectacular --validate --fail-on-warn > /dev/null  # схема OpenAPI
```

Ruff и mypy запускаются перед каждым коммитом через pre-commit:

```bash
uv run --project backend pre-commit install         # установить хуки
uv run --project backend pre-commit run --all-files  # проверить все файлы вручную
```

<div id="тесты"></div>

### 🧪 Тесты

Тестам нужны PostgreSQL и ffmpeg (без него часть тестов пропускается), Redis не нужен. Пользователю базы нужно право на создание БД для тестовой базы: `ALTER USER "<пользователь>" CREATEDB;`. MusicBrainz, Cover Art Archive и LMS в тестах подменяются (`respx`), аудиофайлы для тестов собираются на лету.

```bash
cd backend
uv run pytest                 # тесты
uv run pytest --cov           # тесты с покрытием, порог — 75 %
uv run python readme_gen.py   # тесты, отчёт в coverage.txt и обновление разделов README
```

<!-- СЕКЦИЯ_AUTO_TEST: СТАРТ -->
<details>
<summary>📊 Результаты тестов и покрытие (развёрнуть)</summary>

### 📊 Результаты тестов

```
2103 passed
```

### 📈 Покрытие

```text
Name                               Stmts   Miss Branch BrPart  Cover   Missing
------------------------------------------------------------------------------
apps/__init__.py                       0      0      0      0   100%
apps/audio/__init__.py                 0      0      0      0   100%
apps/audio/cue.py                    219      0     80      0   100%
apps/audio/encoding.py                50      0     14      0   100%
apps/audio/names.py                  227      0     76      0   100%
apps/audio/split.py                   86      0     28      0   100%
apps/audio/tags.py                   167      0     68      0   100%
apps/audio/writer.py                 173      0     58      0   100%
apps/audit/__init__.py                 0      0      0      0   100%
apps/audit/admin.py                   32      0      2      0   100%
apps/audit/apps.py                     4      0      0      0   100%
apps/audit/filters.py                 16      0      0      0   100%
apps/audit/journal.py                 14      0      2      0   100%
apps/audit/models.py                  45      0      0      0   100%
apps/audit/serializers.py             23      0      2      0   100%
apps/audit/urls.py                     5      0      0      0   100%
apps/audit/views.py                   18      0      0      0   100%
apps/catalog/__init__.py               0      0      0      0   100%
apps/catalog/admin.py                 48      0      0      0   100%
apps/catalog/apps.py                   4      0      0      0   100%
apps/catalog/artists.py               38      0      6      0   100%
apps/catalog/files.py                 70      0     24      0   100%
apps/catalog/filters.py               21      0      0      0   100%
apps/catalog/genres.py                 7      0      2      0   100%
apps/catalog/keys.py                   9      0      0      0   100%
apps/catalog/layout.py               126      0     40      0   100%
apps/catalog/models.py               170      0     18      0   100%
apps/catalog/quality.py               32      0      2      0   100%
apps/catalog/serializers.py          188      0     34      0   100%
apps/catalog/tagging.py               17      0      2      0   100%
apps/catalog/tasks.py                 79      0     20      0   100%
apps/catalog/trash.py                124      0     24      0   100%
apps/catalog/urls.py                   8      0      0      0   100%
apps/catalog/views.py                238      0     36      0   100%
apps/core/__init__.py                  0      0      0      0   100%
apps/core/admin.py                    22      0      0      0   100%
apps/core/apps.py                      4      0      0      0   100%
apps/core/files.py                    84      0     22      0   100%
apps/core/filters.py                   5      0      0      0   100%
apps/core/locks.py                    15      0      2      0   100%
apps/core/models.py                   82      0     12      0   100%
apps/core/openapi.py                   8      0      0      0   100%
apps/core/pagination.py                6      0      0      0   100%
apps/core/permissions.py              20      0      2      0   100%
apps/core/serializers.py              45      0      4      0   100%
apps/core/urls.py                      3      0      0      0   100%
apps/core/views.py                    41      0      2      0   100%
apps/intake/__init__.py                0      0      0      0   100%
apps/intake/adding.py                451      0    150      0   100%
apps/intake/admin.py                  45      0      0      0   100%
apps/intake/analysis.py              510      0    158      0   100%
apps/intake/apps.py                    4      0      0      0   100%
apps/intake/artists.py                73      0     26      0   100%
apps/intake/chosen.py                 31      0      2      0   100%
apps/intake/collection.py             35      0      6      0   100%
apps/intake/covers.py                137      0     42      0   100%
apps/intake/filters.py                14      0      0      0   100%
apps/intake/images.py                 67      0     22      0   100%
apps/intake/incoming.py              165      0     42      0   100%
apps/intake/issues.py                 37      0      0      0   100%
apps/intake/models.py                149      0      4      0   100%
apps/intake/releases.py              134      0     28      0   100%
apps/intake/scanner.py                97      0     22      0   100%
apps/intake/selection.py             193      0     80      0   100%
apps/intake/serializers.py           292      0     74      0   100%
apps/intake/tagging.py                10      0      0      0   100%
apps/intake/target.py                 78      0     20      0   100%
apps/intake/tasks.py                  90      0     14      0   100%
apps/intake/trash.py                  61      0     14      0   100%
apps/intake/urls.py                    6      0      0      0   100%
apps/intake/views.py                 213      0     18      0   100%
apps/intake/workflow.py              203      0     90      0   100%
apps/integrations/__init__.py          0      0      0      0   100%
apps/integrations/coverart.py         42      0     10      0   100%
apps/integrations/lms.py              25      0      4      0   100%
apps/integrations/musicbrainz.py     134      0     34      0   100%
apps/reports/__init__.py               0      0      0      0   100%
apps/reports/admin.py                 10      0      0      0   100%
apps/reports/apps.py                   4      0      0      0   100%
apps/reports/filters.py               12      0      0      0   100%
apps/reports/models.py                28      0      0      0   100%
apps/reports/serializers.py           39      0      2      0   100%
apps/reports/urls.py                   5      0      0      0   100%
apps/reports/views.py                 86      0     12      0   100%
apps/users/__init__.py                 0      0      0      0   100%
apps/users/admin.py                    4      0      0      0   100%
apps/users/apps.py                     4      0      0      0   100%
apps/users/filters.py                  9      0      0      0   100%
apps/users/models.py                   6      0      0      0   100%
apps/users/roles.py                   14      0      0      0   100%
apps/users/serializers.py            126      0     12      0   100%
apps/users/services.py                17      0      4      0   100%
apps/users/tasks.py                    5      0      0      0   100%
apps/users/tokens.py                   9      0      0      0   100%
apps/users/urls.py                     6      0      0      0   100%
apps/users/views.py                  179      0      6      0   100%
config/__init__.py                     2      0      0      0   100%
config/celery.py                       6      0      0      0   100%
config/settings.py                    43      0      0      0   100%
config/urls.py                         5      0      0      0   100%
------------------------------------------------------------------------------
TOTAL                               6508      0   1478      0   100%
```

> 📄 Отчёт покрытия также сохранён в [`coverage.txt`](coverage.txt)


</details>
<!-- СЕКЦИЯ_AUTO_TEST: КОНЕЦ -->

<div id="документация-по-коду"></div>

### 📚 Документация по коду

Таблица ниже собрана из docstring модулей `backend/apps` и `backend/config`, подробные страницы — в [`docs/api`](docs/api). Её, структуру проекта и результаты тестов обновляет `readme_gen.py`.

<!-- СЕКЦИЯ_AUTO_API: СТАРТ -->
<details>
<summary>📚 Документация по коду (развёрнуть)</summary>

*Этот раздел генерируется автоматически из docstring.*

| Модуль | Функция/Класс | Краткое описание |
|--------|---------------|------------------|
| [**`apps/audio/cue.py`**](docs/api/apps/audio/cue.md) | | |
| | [📦 CueError](docs/api/apps/audio/cue.md#CueError) | CUE нельзя использовать: он испорчен или не сходится с файлами. |
| | [📦 CueTrack](docs/api/apps/audio/cue.md#CueTrack) | Трек из CUE. |
| | [⚙️ CueTrack.start_ms](docs/api/apps/audio/cue.md#CueTrack-start_ms) | Начало трека в миллисекундах. |
| | [⚙️ CueTrack.pregap_ms](docs/api/apps/audio/cue.md#CueTrack-pregap_ms) | Начало паузы перед треком в миллисекундах. |
| | [📦 CueFile](docs/api/apps/audio/cue.md#CueFile) | Аудиофайл из строки `FILE` и треки внутри него. |
| | [📦 CueSheet](docs/api/apps/audio/cue.md#CueSheet) | Разобранный CUE. |
| | [⚙️ CueSheet.tracks](docs/api/apps/audio/cue.md#CueSheet-tracks) | Все треки по порядку, из всех файлов. |
| | [📦 CueMatch](docs/api/apps/audio/cue.md#CueMatch) | Какой файл папки стоит за каждой строкой `FILE`. |
| | [📦 ChosenCue](docs/api/apps/audio/cue.md#ChosenCue) | CUE, по которому режется альбом. |
| | [📦 CueChoice](docs/api/apps/audio/cue.md#CueChoice) | Что получилось из всех CUE одной папки. |
| | [📦 TrackSpan](docs/api/apps/audio/cue.md#TrackSpan) | Трек образа: в каком файле и с какого по какой кадр. |
| | [⚙️ TrackSpan.start_ms](docs/api/apps/audio/cue.md#TrackSpan-start_ms) | Начало трека в миллисекундах. |
| | [⚙️ TrackSpan.end_ms](docs/api/apps/audio/cue.md#TrackSpan-end_ms) | Конец трека в миллисекундах. |
| | [🔧 parse_cue](docs/api/apps/audio/cue.md#parse_cue) | Разбирает текст CUE. |
| | [🔧 read_cue](docs/api/apps/audio/cue.md#read_cue) | Читает CUE с диска в любой из привычных кодировок. |
| | [🔧 match_files](docs/api/apps/audio/cue.md#match_files) | Находит в папке файлы, на которые ссылаются строки `FILE`. |
| | [🔧 choose_cue](docs/api/apps/audio/cue.md#choose_cue) | Выбирает из CUE папки те, по которым можно резать альбом. |
| | [🔧 track_spans](docs/api/apps/audio/cue.md#track_spans) | Границы треков: трек длится до начала следующего в том же файле. |
| | [🔧 to_frames](docs/api/apps/audio/cue.md#to_frames) | Время CUE в кадрах от начала файла: 03:47:51 → 17 076. |
| | [🔧 frames_to_ms](docs/api/apps/audio/cue.md#frames_to_ms) | Кадры CUE в миллисекунды, с округлением: 17 076 → 227 680. |
| | [🔧 frames_to_samples](docs/api/apps/audio/cue.md#frames_to_samples) | Кадры CUE в номер сэмпла: на 44,1 кГц кадр — ровно 588 сэмплов. |
| | [🔧 to_ms](docs/api/apps/audio/cue.md#to_ms) | Время CUE в миллисекундах: 03:47:51 → 227 680. |
| [**`apps/audio/encoding.py`**](docs/api/apps/audio/encoding.md) | | |
| | [🔧 detect_mojibake](docs/api/apps/audio/encoding.md#detect_mojibake) | Определяет, в какой кодировке на самом деле записаны строки. |
| | [🔧 fix](docs/api/apps/audio/encoding.md#fix) | Исправляет строку, если она испорчена, и оставляет как есть, если нет. |
| | [🔧 decode_bytes](docs/api/apps/audio/encoding.md#decode_bytes) | Раскодирует текстовый файл (например, CUE) в неизвестной кодировке. |
| [**`apps/audio/names.py`**](docs/api/apps/audio/names.md) | | |
| | [📦 NamePattern](docs/api/apps/audio/names.md#NamePattern) | Шаблон имени и его достоверность. |
| | [📦 QualityMarker](docs/api/apps/audio/names.md#QualityMarker) | Пометка качества из имени: что заявлено, чтобы сверить с файлами. |
| | [📦 FolderName](docs/api/apps/audio/names.md#FolderName) | Что удалось понять из имени папки альбома. |
| | [📦 ArtistFolderName](docs/api/apps/audio/names.md#ArtistFolderName) | Имя папки исполнителя: `Sirenia [restored]` → «Sirenia» и издание «restored». |
| | [📦 FileName](docs/api/apps/audio/names.md#FileName) | Что удалось понять из имени аудиофайла (без расширения). |
| | [🔧 parse_folder_name](docs/api/apps/audio/names.md#parse_folder_name) | Разбирает имя папки альбома. |
| | [🔧 parse_artist_folder](docs/api/apps/audio/names.md#parse_artist_folder) | Разбирает имя папки исполнителя: хвосты в скобках — это издание, а не имя. |
| | [🔧 parse_file_name](docs/api/apps/audio/names.md#parse_file_name) | Разбирает имя аудиофайла без расширения. |
| | [🔧 parse_quality](docs/api/apps/audio/names.md#parse_quality) | Разбирает пометку качества: «24Bit-96kHz», «DSD256», «MP3 320», «FLAC». |
| [**`apps/audio/split.py`**](docs/api/apps/audio/split.md) | | |
| | [📦 SplitError](docs/api/apps/audio/split.md#SplitError) | Образ нарезать не удалось; сообщение — для человека. |
| | [📦 Cut](docs/api/apps/audio/split.md#Cut) | Один трек, который нужно вырезать из образа. |
| | [🔧 cut_image](docs/api/apps/audio/split.md#cut_image) | Режет образ на FLAC-треки той же частоты и разрядности и сверяет каждый с образом. |
| [**`apps/audio/tags.py`**](docs/api/apps/audio/tags.md) | | |
| | [📦 AudioReadError](docs/api/apps/audio/tags.md#AudioReadError) | Файл не удалось прочитать как аудио. |
| | [📦 AudioFile](docs/api/apps/audio/tags.md#AudioFile) | Аудиофайл: технические свойства и теги. |
| | [⚙️ AudioFile.first](docs/api/apps/audio/tags.md#AudioFile-first) | Первое значение тега или пустая строка. |
| | [🔧 read_audio](docs/api/apps/audio/tags.md#read_audio) | Читает аудиофайл. |
| | [🔧 read_picture](docs/api/apps/audio/tags.md#read_picture) | Читает обложку из тегов файла: отмеченную как лицевую, а если её нет — первую. |
| | [🔧 open_audio](docs/api/apps/audio/tags.md#open_audio) | Открывает файл и определяет формат по содержимому, а не по расширению. |
| | [🔧 normalize](docs/api/apps/audio/tags.md#normalize) | Сводит пары «ключ, значение» к словарю с едиными ключами. |
| | [🔧 split_number](docs/api/apps/audio/tags.md#split_number) | Разбирает номер трека или диска: «3/12» → (3, 12), «03» → (3, None). |
| | [🔧 raw_tags](docs/api/apps/audio/tags.md#raw_tags) | Теги файла как пары «ключ, значение» и признак встроенной обложки. |
| [**`apps/audio/writer.py`**](docs/api/apps/audio/writer.md) | | |
| | [📦 TagWriteError](docs/api/apps/audio/writer.md#TagWriteError) | Теги записать не удалось; сообщение — для человека. |
| | [📦 Names](docs/api/apps/audio/writer.md#Names) | Как один тег называется в каждом семействе форматов; пусто — там такого тега нет. |
| | [📦 TagValues](docs/api/apps/audio/writer.md#TagValues) | Свои теги трека. Пустая строка или None — тега в файле быть не должно. |
| | [🔧 write_tags](docs/api/apps/audio/writer.md#write_tags) | Записывает свои теги в файл и сбрасывает остальные, кроме белого списка. |
| [**`apps/audit/admin.py`**](docs/api/apps/audit/admin.md) | | |
| | [📦 JournalEntryAdmin](docs/api/apps/audit/admin.md#JournalEntryAdmin) | Журнал только читается: записи не добавляются и не правятся вручную. |
| | [⚙️ JournalEntryAdmin.target](docs/api/apps/audit/admin.md#JournalEntryAdmin-target) | Имя объекта со ссылкой на его страницу в Admin, если такая есть. |
| [**`apps/audit/apps.py`**](docs/api/apps/audit/apps.md) | | |
| | [📦 AuditConfig](docs/api/apps/audit/apps.md#AuditConfig) | Журнал действий пользователей и фоновых задач. |
| [**`apps/audit/filters.py`**](docs/api/apps/audit/filters.md) | | |
| | [📦 JournalFilter](docs/api/apps/audit/filters.md#JournalFilter) | Фильтры журнала: кто, что, когда и с каким объектом. |
| | [⚙️ JournalFilter.filter_object_type](docs/api/apps/audit/filters.md#JournalFilter-filter_object_type) | Тип объекта в записи `приложение.модель`, как в ответе API. |
| [**`apps/audit/journal.py`**](docs/api/apps/audit/journal.md) | | |
| | [🔧 record](docs/api/apps/audit/journal.md#record) | Добавляет запись в журнал. |
| [**`apps/audit/models.py`**](docs/api/apps/audit/models.md) | | |
| | [📦 JournalAction](docs/api/apps/audit/models.md#JournalAction) | Что произошло. |
| | [📦 JournalEntry](docs/api/apps/audit/models.md#JournalEntry) | Запись журнала действий. |
| [**`apps/audit/serializers.py`**](docs/api/apps/audit/serializers.md) | | |
| | [📦 JournalUserSerializer](docs/api/apps/audit/serializers.md#JournalUserSerializer) | Кто сделал: ID и логин. |
| | [📦 JournalTargetSerializer](docs/api/apps/audit/serializers.md#JournalTargetSerializer) | Объект действия: по типу и ID фронтенд строит ссылку, имя — снимок на момент действия. |
| | [📦 JournalEntrySerializer](docs/api/apps/audit/serializers.md#JournalEntrySerializer) | Запись журнала. |
| | [⚙️ JournalEntrySerializer.get_target](docs/api/apps/audit/serializers.md#JournalEntrySerializer-get_target) | Объект действия или None, если действие ни к чему не привязано. |
| [**`apps/catalog/apps.py`**](docs/api/apps/catalog/apps.md) | | |
| | [📦 CatalogConfig](docs/api/apps/catalog/apps.md#CatalogConfig) | Исполнители, альбомы и треки коллекции, корзина. |
| [**`apps/catalog/artists.py`**](docs/api/apps/catalog/artists.md) | | |
| | [🔧 artist_album_ids](docs/api/apps/catalog/artists.md#artist_album_ids) | Альбомы исполнителя, которые не в корзине: их файлам нужны новые теги. |
| | [🔧 add_alias](docs/api/apps/catalog/artists.md#add_alias) | Запоминает написание как псевдоним исполнителя: по нему разбор и дальше его узнает. |
| | [🔧 replace_display](docs/api/apps/catalog/artists.md#replace_display) | Меняет исполнителя трека, записанного строкой, с `old_name` на `new_name`. |
| | [🔧 rename_artist](docs/api/apps/catalog/artists.md#rename_artist) | Подтягивает словарь и треки за новым именем исполнителя. |
| | [🔧 merge_problems](docs/api/apps/catalog/artists.md#merge_problems) | Что мешает слить исполнителя с эталоном: проверяется до записи в базу. |
| | [🔧 merge_artists](docs/api/apps/catalog/artists.md#merge_artists) | Переносит всё, что принадлежит исполнителю, на эталон и удаляет исполнителя. |
| [**`apps/catalog/files.py`**](docs/api/apps/catalog/files.md) | | |
| | [🔧 album_layout](docs/api/apps/catalog/files.md#album_layout) | Куда по шаблону из настроек ляжет альбом. |
| | [🔧 layout_problems](docs/api/apps/catalog/files.md#layout_problems) | Что мешает уложить альбом по шаблону: ошибка шаблона или занятая папка. |
| | [🔧 relayout_album](docs/api/apps/catalog/files.md#relayout_album) | Приводит папку и файлы альбома на диске к раскладке из базы. |
| [**`apps/catalog/filters.py`**](docs/api/apps/catalog/filters.md) | | |
| | [📦 AlbumFilter](docs/api/apps/catalog/filters.md#AlbumFilter) | Фильтры альбомов: исполнитель, жанр, год и формат файлов. |
| | [⚙️ AlbumFilter.filter_audio_format](docs/api/apps/catalog/filters.md#AlbumFilter-filter_audio_format) | Альбомы с треками нужного формата. |
| | [📦 TrackFilter](docs/api/apps/catalog/filters.md#TrackFilter) | Фильтры треков: альбом, исполнитель трека, жанр и формат. |
| [**`apps/catalog/genres.py`**](docs/api/apps/catalog/genres.md) | | |
| | [🔧 known_genres](docs/api/apps/catalog/genres.md#known_genres) | Жанры коллекции: написание без учёта регистра → как оно уже записано. |
| [**`apps/catalog/keys.py`**](docs/api/apps/catalog/keys.md) | | |
| | [🔧 artist_key](docs/api/apps/catalog/keys.md#artist_key) | Ключ для сравнения имён: «The Beatles» и «BEATLES» → «beatles». |
| [**`apps/catalog/layout.py`**](docs/api/apps/catalog/layout.md) | | |
| | [📦 LayoutError](docs/api/apps/catalog/layout.md#LayoutError) | Раскладку построить нельзя; сообщение — для человека. |
| | [📦 AlbumValues](docs/api/apps/catalog/layout.md#AlbumValues) | Значения альбома для подстановки в шаблон; пустое значение — подстановки нет. |
| | [📦 TrackValues](docs/api/apps/catalog/layout.md#TrackValues) | Трек для раскладки. |
| | [📦 Layout](docs/api/apps/catalog/layout.md#Layout) | Куда ляжет альбом. |
| | [🔧 build_layout](docs/api/apps/catalog/layout.md#build_layout) | Строит пути альбома и его треков по шаблону папок. |
| [**`apps/catalog/models.py`**](docs/api/apps/catalog/models.md) | | |
| | [🔧 trigram_index](docs/api/apps/catalog/models.md#trigram_index) | Триграммный индекс по полю без учёта регистра — для поиска похожих имён. |
| | [📦 TrashQuerySet](docs/api/apps/catalog/models.md#TrashQuerySet) | Отбор записей по отметке удаления в корзину. |
| | [⚙️ TrashQuerySet.active](docs/api/apps/catalog/models.md#TrashQuerySet-active) | Записи, которые не в корзине. |
| | [⚙️ TrashQuerySet.trashed](docs/api/apps/catalog/models.md#TrashQuerySet-trashed) | Записи в корзине. |
| | [📦 AudioFormat](docs/api/apps/catalog/models.md#AudioFormat) | Поддерживаемые форматы аудиофайлов. Подпись идёт и в запись качества: «WV 24-96». |
| | [🔧 quality_label](docs/api/apps/catalog/models.md#quality_label) | Качество в записи для имени папки: «FLAC 16-44», «DSD64», «MP3 320». |
| | [📦 AudioProperties](docs/api/apps/catalog/models.md#AudioProperties) | Технические свойства аудиофайла: общие для трека коллекции и файла кандидата. |
| | [⚙️ AudioProperties.quality](docs/api/apps/catalog/models.md#AudioProperties-quality) | Качество файла: «FLAC 24-96», «DSD64», «MP3 320». |
| | [⚙️ AudioProperties.duration](docs/api/apps/catalog/models.md#AudioProperties-duration) | Длительность для человека: «3:25», «1:02:07». |
| | [📦 Artist](docs/api/apps/catalog/models.md#Artist) | Исполнитель — эталонная запись словаря. |
| | [⚙️ Artist.save](docs/api/apps/catalog/models.md#Artist-save) | Сохраняет исполнителя, пересчитывая ключ имени. |
| | [📦 ArtistAlias](docs/api/apps/catalog/models.md#ArtistAlias) | Другое написание имени исполнителя, которое разбор сразу узнаёт. |
| | [⚙️ ArtistAlias.save](docs/api/apps/catalog/models.md#ArtistAlias-save) | Сохраняет псевдоним, пересчитывая ключ имени. |
| | [📦 Album](docs/api/apps/catalog/models.md#Album) | Альбом в коллекции. |
| | [📦 Track](docs/api/apps/catalog/models.md#Track) | Трек альбома в коллекции. |
| | [📦 TrackArtist](docs/api/apps/catalog/models.md#TrackArtist) | Исполнитель трека с порядком: «A feat. B» — не то же, что «B feat. A». |
| [**`apps/catalog/quality.py`**](docs/api/apps/catalog/quality.md) | | |
| | [📦 QualityItem](docs/api/apps/catalog/quality.md#QualityItem) | Файл, у которого можно узнать качество: аудиофайл, трек кандидата или трек коллекции. |
| | [⚙️ QualityItem.format](docs/api/apps/catalog/quality.md#QualityItem-format) | Формат файла. |
| | [⚙️ QualityItem.sample_rate](docs/api/apps/catalog/quality.md#QualityItem-sample_rate) | Частота дискретизации, Гц. |
| | [⚙️ QualityItem.bit_depth](docs/api/apps/catalog/quality.md#QualityItem-bit_depth) | Разрядность; None у DSD и форматов со сжатием. |
| | [⚙️ QualityItem.bitrate](docs/api/apps/catalog/quality.md#QualityItem-bitrate) | Битрейт, кбит/с, — только у форматов со сжатием. |
| | [📦 FileQuality](docs/api/apps/catalog/quality.md#FileQuality) | Свойства файла, которого ещё нет: каким он станет после обработки. |
| | [📦 AlbumQuality](docs/api/apps/catalog/quality.md#AlbumQuality) | Качество альбома. |
| | [🔧 album_quality](docs/api/apps/catalog/quality.md#album_quality) | Качество альбома: берётся самый частый вид, у lossy — средний битрейт. |
| [**`apps/catalog/serializers.py`**](docs/api/apps/catalog/serializers.md) | | |
| | [📦 AlbumArtistSerializer](docs/api/apps/catalog/serializers.md#AlbumArtistSerializer) | Исполнитель альбома: ID, имя и уточнение для одноимённых. |
| | [📦 AddedBySerializer](docs/api/apps/catalog/serializers.md#AddedBySerializer) | Пользователь, который добавил альбом: ID и логин. |
| | [📦 AlbumRefSerializer](docs/api/apps/catalog/serializers.md#AlbumRefSerializer) | Альбом, к которому относится трек. |
| | [📦 AlbumSerializer](docs/api/apps/catalog/serializers.md#AlbumSerializer) | Альбом в списке медиатеки. |
| | [📦 DiscTrackSerializer](docs/api/apps/catalog/serializers.md#DiscTrackSerializer) | Трек на диске альбома. |
| | [📦 DiscSerializer](docs/api/apps/catalog/serializers.md#DiscSerializer) | Диск альбома с треками по порядку. |
| | [📦 AlbumDetailSerializer](docs/api/apps/catalog/serializers.md#AlbumDetailSerializer) | Карточка альбома: издание, место в коллекции и треки по дискам. |
| | [⚙️ AlbumDetailSerializer.get_discs](docs/api/apps/catalog/serializers.md#AlbumDetailSerializer-get_discs) | Треки альбома, разложенные по дискам. |
| | [📦 TrackSerializer](docs/api/apps/catalog/serializers.md#TrackSerializer) | Трек в общем списке: с альбомом и номером диска. |
| | [🔧 changed_fields](docs/api/apps/catalog/serializers.md#changed_fields) | Поля из правки, значение которых отличается от сохранённого. |
| | [📦 AlbumUpdateSerializer](docs/api/apps/catalog/serializers.md#AlbumUpdateSerializer) | Правка альбома; в ответ отдаётся карточка альбома. |
| | [⚙️ AlbumUpdateSerializer.validate_country](docs/api/apps/catalog/serializers.md#AlbumUpdateSerializer-validate_country) | Код страны — в верхнем регистре. |
| | [⚙️ AlbumUpdateSerializer.validate](docs/api/apps/catalog/serializers.md#AlbumUpdateSerializer-validate) | Проверяет, что такого альбома в коллекции ещё нет, а папка по шаблону свободна. |
| | [📦 TrackUpdateSerializer](docs/api/apps/catalog/serializers.md#TrackUpdateSerializer) | Правка трека; в ответ отдаётся трек. |
| | [⚙️ TrackUpdateSerializer.validate](docs/api/apps/catalog/serializers.md#TrackUpdateSerializer-validate) | Проверяет, что позиция (диск и номер) свободна и папка альбома по шаблону не занята. |
| | [📦 ArtistSerializer](docs/api/apps/catalog/serializers.md#ArtistSerializer) | Исполнитель в списке словаря. |
| | [📦 ArtistAliasSerializer](docs/api/apps/catalog/serializers.md#ArtistAliasSerializer) | Псевдоним исполнителя: другое написание его имени. |
| | [📦 ArtistAlbumSerializer](docs/api/apps/catalog/serializers.md#ArtistAlbumSerializer) | Альбом исполнителя в его карточке. |
| | [📦 ArtistDetailSerializer](docs/api/apps/catalog/serializers.md#ArtistDetailSerializer) | Карточка исполнителя: псевдонимы и альбомы, которые не в корзине. |
| | [📦 ArtistWriteSerializer](docs/api/apps/catalog/serializers.md#ArtistWriteSerializer) | Добавление и правка исполнителя; в ответ отдаётся карточка. |
| | [⚙️ ArtistWriteSerializer.validate](docs/api/apps/catalog/serializers.md#ArtistWriteSerializer-validate) | Проверяет, что такого исполнителя ещё нет, а папки его альбомов по шаблону свободны. |
| | [📦 ArtistMergeSerializer](docs/api/apps/catalog/serializers.md#ArtistMergeSerializer) | Слияние исполнителя с эталоном; исполнитель — это `instance`. |
| | [⚙️ ArtistMergeSerializer.validate_into](docs/api/apps/catalog/serializers.md#ArtistMergeSerializer-validate_into) | Исполнителя нельзя слить с ним самим. |
| | [⚙️ ArtistMergeSerializer.validate](docs/api/apps/catalog/serializers.md#ArtistMergeSerializer-validate) | Проверяет, что у эталона нет таких же альбомов, а папки по шаблону свободны. |
| | [📦 TrashUserSerializer](docs/api/apps/catalog/serializers.md#TrashUserSerializer) | Пользователь, который убрал альбом или отклонил кандидата: ID и логин. |
| | [📦 TrashedAlbumSerializer](docs/api/apps/catalog/serializers.md#TrashedAlbumSerializer) | Альбом в перечне корзины. |
| | [📦 RejectedInTrashSerializer](docs/api/apps/catalog/serializers.md#RejectedInTrashSerializer) | Отклонённый кандидат с папкой в корзине. |
| | [📦 TrashContentsSerializer](docs/api/apps/catalog/serializers.md#TrashContentsSerializer) | Перечень корзины: альбомы и отклонённые кандидаты, новые сверху. |
| | [📦 TrashPurgeSerializer](docs/api/apps/catalog/serializers.md#TrashPurgeSerializer) | Что очистить: ID из перечня корзины. Оба списка обязательны, но могут быть пустыми. |
| | [📦 TrashPurgeResultSerializer](docs/api/apps/catalog/serializers.md#TrashPurgeResultSerializer) | Сколько удалено при очистке корзины. |
| [**`apps/catalog/tagging.py`**](docs/api/apps/catalog/tagging.md) | | |
| | [🔧 album_tags](docs/api/apps/catalog/tagging.md#album_tags) | Собирает теги каждого трека альбома. |
| [**`apps/catalog/tasks.py`**](docs/api/apps/catalog/tasks.md) | | |
| | [🔧 request_lms_rescan](docs/api/apps/catalog/tasks.md#request_lms_rescan) | Просит LMS обновить библиотеку: чуть позже и одним запуском на все просьбы. |
| | [🔧 rescan_lms](docs/api/apps/catalog/tasks.md#rescan_lms) | Запускает в LMS сканирование изменений; о результате пишет в журнал. |
| | [🔧 sync_album_files](docs/api/apps/catalog/tasks.md#sync_album_files) | Приводит папку и файлы альбома к записям в базе: имена по шаблону и теги. |
| [**`apps/catalog/trash.py`**](docs/api/apps/catalog/trash.md) | | |
| | [📦 TrashError](docs/api/apps/catalog/trash.md#TrashError) | Действие с корзиной отказано; текст исключения — причина для человека. |
| | [🔧 reason](docs/api/apps/catalog/trash.md#reason) | Причина сбоя с файлами для сообщения человеку, без точки на конце. |
| | [🔧 trash_album](docs/api/apps/catalog/trash.md#trash_album) | Переносит альбом в корзину: папка уезжает в `Trash/collection/`, запись остаётся. |
| | [🔧 delete_artist](docs/api/apps/catalog/trash.md#delete_artist) | Убирает исполнителя из словаря. |
| | [🔧 restore_album](docs/api/apps/catalog/trash.md#restore_album) | Возвращает альбом из корзины на прежнее место в коллекции. |
| | [🔧 trash_contents](docs/api/apps/catalog/trash.md#trash_contents) | Что лежит в корзине: альбомы и отклонённые кандидаты, новые сверху. |
| | [🔧 purge](docs/api/apps/catalog/trash.md#purge) | Окончательно удаляет из корзины только то, что человек выбрал в перечне. |
| [**`apps/catalog/views.py`**](docs/api/apps/catalog/views.md) | | |
| | [⚙️ GenreListView.get](docs/api/apps/catalog/views.md#GenreListView-get) | Отдаёт жанры коллекции. |
| | [⚙️ AlbumViewSet.cover](docs/api/apps/catalog/views.md#AlbumViewSet-cover) | Отдаёт обложку альбома из его папки. |
| | [⚙️ AlbumViewSet.trash](docs/api/apps/catalog/views.md#AlbumViewSet-trash) | Переносит альбом в корзину. |
| | [⚙️ AlbumViewSet.restore](docs/api/apps/catalog/views.md#AlbumViewSet-restore) | Возвращает альбом из корзины в коллекцию. |
| | [⚙️ ArtistViewSet.destroy](docs/api/apps/catalog/views.md#ArtistViewSet-destroy) | Удаляет исполнителя, а его альбомы отправляет в корзину. |
| | [⚙️ ArtistViewSet.merge](docs/api/apps/catalog/views.md#ArtistViewSet-merge) | Сливает исполнителя с эталоном. |
| | [⚙️ TrashView.get](docs/api/apps/catalog/views.md#TrashView-get) | Отдаёт перечень корзины. |
| | [⚙️ TrashPurgeView.post](docs/api/apps/catalog/views.md#TrashPurgeView-post) | Очищает корзину от выбранного. |
| [**`apps/core/admin.py`**](docs/api/apps/core/admin.md) | | |
| | [📦 ServiceSettingsAdmin](docs/api/apps/core/admin.md#ServiceSettingsAdmin) | Настройки открываются сразу формой, без списка из одной строки. |
| [**`apps/core/apps.py`**](docs/api/apps/core/apps.md) | | |
| | [📦 CoreConfig](docs/api/apps/core/apps.md#CoreConfig) | Настройки сервиса и общий код приложений. |
| [**`apps/core/files.py`**](docs/api/apps/core/files.md) | | |
| | [📦 NotEnoughSpaceError](docs/api/apps/core/files.md#NotEnoughSpaceError) | На диске не хватает места для переноса. |
| | [🔧 is_service_name](docs/api/apps/core/files.md#is_service_name) | Служебный файл или папка — DSM, скрытое, Thumbs.db: такое не читается. |
| | [🔧 move](docs/api/apps/core/files.md#move) | Переименование; копирование — только если назначение на другом томе. |
| | [🔧 tree_size](docs/api/apps/core/files.md#tree_size) | Размер файла или всех файлов в дереве папок, в байтах. |
| | [🔧 free_name](docs/api/apps/core/files.md#free_name) | Свободное имя: занято — к имени добавляются дата и время. |
| | [🔧 remove_empty_parents](docs/api/apps/core/files.md#remove_empty_parents) | Удаляет папки выше `path`, где остались только служебные файлы DSM и скрытые. |
| | [🔧 safe_name](docs/api/apps/core/files.md#safe_name) | Делает из строки имя файла или папки, годное для коллекции. |
| | [🔧 replace_unsafe](docs/api/apps/core/files.md#replace_unsafe) | Заменяет запрещённые символы на `_`, остальное не трогает. |
| | [🔧 check_free_space](docs/api/apps/core/files.md#check_free_space) | Проверяет, что на томе с `path` хватит места: нужное плюс запас в 10 %. |
| [**`apps/core/filters.py`**](docs/api/apps/core/filters.md) | | |
| | [📦 SearchFilter](docs/api/apps/core/filters.md#SearchFilter) | Поиск `?search=`: несколько слов должны найтись все. |
| | [📦 OrderingFilter](docs/api/apps/core/filters.md#OrderingFilter) | Сортировка `?ordering=`. |
| [**`apps/core/locks.py`**](docs/api/apps/core/locks.md) | | |
| | [🔧 cache_lock](docs/api/apps/core/locks.md#cache_lock) | Берёт блокировку по ключу на время блока. |
| | [🔧 collection_lock](docs/api/apps/core/locks.md#collection_lock) | Блокировка «одна работа с файлами коллекции за раз». |
| [**`apps/core/models.py`**](docs/api/apps/core/models.md) | | |
| | [📦 TimeStampedModel](docs/api/apps/core/models.md#TimeStampedModel) | Абстрактная модель с датами создания и последнего изменения. |
| | [📦 CaseStyle](docs/api/apps/core/models.md#CaseStyle) | Как приводить регистр в именах новых исполнителей и названиях. |
| | [🔧 validate_folder_template](docs/api/apps/core/models.md#validate_folder_template) | Проверяет шаблон раскладки файлов по папкам коллекции. |
| | [📦 ServiceSettings](docs/api/apps/core/models.md#ServiceSettings) | Настройки сервиса, которые владелец меняет без перезапуска. |
| | [⚙️ ServiceSettings.clean](docs/api/apps/core/models.md#ServiceSettings-clean) | Проверяет, что папки заданы абсолютными путями и не совпадают. |
| | [⚙️ ServiceSettings.load](docs/api/apps/core/models.md#ServiceSettings-load) | Возвращает настройки, при первом обращении создаёт их со значениями по умолчанию. |
| [**`apps/core/openapi.py`**](docs/api/apps/core/openapi.md) | | |
| | [🔧 forbidden](docs/api/apps/core/openapi.md#forbidden) | 403 без права: DRF отвечает стандартным текстом, а описание говорит, какого права нет. |
| | [🔧 field_errors](docs/api/apps/core/openapi.md#field_errors) | Ошибки проверки: ключ — поле, значение — список сообщений. |
| [**`apps/core/pagination.py`**](docs/api/apps/core/pagination.md) | | |
| | [📦 PageNumberPagination](docs/api/apps/core/pagination.md#PageNumberPagination) | Постраничный вывод: 50 записей по умолчанию, клиент может попросить до 200. |
| [**`apps/core/permissions.py`**](docs/api/apps/core/permissions.md) | | |
| | [📦 ModelPermissions](docs/api/apps/core/permissions.md#ModelPermissions) | Права на модель вьюсета, включая чтение. |
| | [📦 HasPermissions](docs/api/apps/core/permissions.md#HasPermissions) | Права для вью без модели: список задаётся атрибутом `required_permissions`. |
| [**`apps/core/serializers.py`**](docs/api/apps/core/serializers.md) | | |
| | [📦 FolderStateSerializer](docs/api/apps/core/serializers.md#FolderStateSerializer) | Есть ли папка на диске и можно ли в неё писать. |
| | [📦 FoldersSerializer](docs/api/apps/core/serializers.md#FoldersSerializer) | Состояние всех четырёх папок. |
| | [🔧 folder_state](docs/api/apps/core/serializers.md#folder_state) | Состояние папки: том на NAS может быть ещё не смонтирован, это не ошибка. |
| | [📦 ServiceSettingsSerializer](docs/api/apps/core/serializers.md#ServiceSettingsSerializer) | Настройки сервиса и состояние папок на диске. |
| | [⚙️ ServiceSettingsSerializer.get_folders](docs/api/apps/core/serializers.md#ServiceSettingsSerializer-get_folders) | Состояние каждой папки из настроек. |
| [**`apps/intake/adding.py`**](docs/api/apps/intake/adding.md) | | |
| | [📦 AddingError](docs/api/apps/intake/adding.md#AddingError) | Добавить альбом нельзя; сообщение — для человека. |
| | [🔧 add_candidate](docs/api/apps/intake/adding.md#add_candidate) | Добавляет принятого кандидата в коллекцию или откатывает всё, если не вышло. |
| [**`apps/intake/analysis.py`**](docs/api/apps/intake/analysis.md) | | |
| | [🔧 run_analysis](docs/api/apps/intake/analysis.md#run_analysis) | Разбирает кандидата, если он ждёт разбора, и пишет итог в журнал. |
| | [🔧 reset_stuck](docs/api/apps/intake/analysis.md#reset_stuck) | Возвращает в очередь кандидатов, чей разбор оборвался вместе с воркером. |
| [**`apps/intake/apps.py`**](docs/api/apps/intake/apps.md) | | |
| | [📦 IntakeConfig](docs/api/apps/intake/apps.md#IntakeConfig) | Сканирование Incoming, разбор кандидатов и добавление альбомов в коллекцию. |
| [**`apps/intake/artists.py`**](docs/api/apps/intake/artists.md) | | |
| | [📦 DictionaryMatch](docs/api/apps/intake/artists.md#DictionaryMatch) | Что нашлось в словаре по ключу имени. |
| | [📦 SimilarArtist](docs/api/apps/intake/artists.md#SimilarArtist) | Исполнитель из словаря, похожий на имя кандидата. |
| | [🔧 find_in_dictionary](docs/api/apps/intake/artists.md#find_in_dictionary) | Ищет эталон исполнителя по ключу имени среди эталонов и псевдонимов. |
| | [🔧 find_similar_artists](docs/api/apps/intake/artists.md#find_similar_artists) | Исполнители словаря, похожие на имя: тот же ключ или близкое написание. |
| | [🔧 style_artist](docs/api/apps/intake/artists.md#style_artist) | Приводит имя нового исполнителя к стилю регистра из настроек. |
| | [🔧 style_title](docs/api/apps/intake/artists.md#style_title) | Приводит название альбома или трека к стилю — только явно испорченное. |
| [**`apps/intake/chosen.py`**](docs/api/apps/intake/chosen.md) | | |
| | [📦 ChosenTrack](docs/api/apps/intake/chosen.md#ChosenTrack) | Трек кандидата с итоговыми значениями полей. |
| | [📦 ChosenAlbum](docs/api/apps/intake/chosen.md#ChosenAlbum) | Альбом кандидата с итоговыми значениями полей. |
| | [⚙️ ChosenAlbum.has_names](docs/api/apps/intake/chosen.md#ChosenAlbum-has_names) | Есть исполнитель, название альбома и название каждого трека. |
| | [🔧 chosen_album](docs/api/apps/intake/chosen.md#chosen_album) | Собирает итоговые значения кандидата. |
| | [🔧 file_value](docs/api/apps/intake/chosen.md#file_value) | Значение поля «как в файле»: первое непустое среди вариантов этого поля. |
| [**`apps/intake/collection.py`**](docs/api/apps/intake/collection.md) | | |
| | [📦 CollectionAlbum](docs/api/apps/intake/collection.md#CollectionAlbum) | Альбом коллекции, похожий на кандидата. |
| | [🔧 collection_albums](docs/api/apps/intake/collection.md#collection_albums) | Альбомы коллекции, похожие на кандидата, — по отмеченным исполнителю и альбому. |
| | [🔧 albums_like](docs/api/apps/intake/collection.md#albums_like) | Альбомы коллекции этого исполнителя с похожим названием. |
| [**`apps/intake/covers.py`**](docs/api/apps/intake/covers.md) | | |
| | [📦 CoverError](docs/api/apps/intake/covers.md#CoverError) | Обложку не удалось получить или обработать; сообщение — для человека. |
| | [🔧 find_folder_covers](docs/api/apps/intake/covers.md#find_folder_covers) | Картинки в папках альбома, в том числе в подпапках со сканами. |
| | [🔧 find_embedded_covers](docs/api/apps/intake/covers.md#find_embedded_covers) | Картинки в тегах треков; одинаковые, как у всех треков альбома, — один вариант. |
| | [🔧 archive_cover](docs/api/apps/intake/covers.md#archive_cover) | Вариант из Cover Art Archive; кандидата и отметку ему ставит тот, кто сохраняет. |
| | [🔧 save_covers](docs/api/apps/intake/covers.md#save_covers) | Заменяет варианты обложки найденными и отмечает одну из них. |
| | [🔧 replace_archive](docs/api/apps/intake/covers.md#replace_archive) | Меняет обложку Cover Art Archive на обложку нового издания и отмечает заново. |
| | [🔧 preview_jpeg](docs/api/apps/intake/covers.md#preview_jpeg) | Уменьшенная копия обложки для показа: JPEG не больше 500 px. |
| | [🔧 cover_jpeg](docs/api/apps/intake/covers.md#cover_jpeg) | JPEG выбранной обложки: JPEG остаётся как есть, остальное перекодируется. |
| | [🔧 embedded_copy](docs/api/apps/intake/covers.md#embedded_copy) | Копия обложки для записи в теги треков: JPEG не больше 1000 px по длинной стороне. |
| [**`apps/intake/filters.py`**](docs/api/apps/intake/filters.md) | | |
| | [📦 CandidateFilter](docs/api/apps/intake/filters.md#CandidateFilter) | Фильтры очереди: статус, верхняя папка, похожий альбом, кто и когда взял. |
| | [⚙️ CandidateFilter.filter_has_duplicate](docs/api/apps/intake/filters.md#CandidateFilter-filter_has_duplicate) | Кандидаты, у которых нашёлся (или не нашёлся) похожий альбом. |
| [**`apps/intake/images.py`**](docs/api/apps/intake/images.md) | | |
| | [📦 ImageError](docs/api/apps/intake/images.md#ImageError) | CUE образа пропал или не сходится с кандидатом; сообщение — для человека. |
| | [📦 ImagePart](docs/api/apps/intake/images.md#ImagePart) | Кусок образа, из которого получается трек кандидата. |
| | [🔧 image_cuts](docs/api/apps/intake/images.md#image_cuts) | Находит для треков образов их границы в CUE. |
| [**`apps/intake/incoming.py`**](docs/api/apps/intake/incoming.md) | | |
| | [📦 FileStat](docs/api/apps/intake/incoming.md#FileStat) | Файл в Incoming: путь относительно Incoming и то, что входит в отпечаток. |
| | [📦 AlbumFolder](docs/api/apps/intake/incoming.md#AlbumFolder) | Найденная папка альбома — будущий кандидат. |
| | [⚙️ AlbumFolder.source](docs/api/apps/intake/incoming.md#AlbumFolder-source) | Верхняя папка в Incoming — по ней группируются альбомы одной дискографии. |
| | [⚙️ AlbumFolder.fingerprint](docs/api/apps/intake/incoming.md#AlbumFolder-fingerprint) | Хеш списка файлов с размерами и временем изменения. |
| | [⚙️ AlbumFolder.changed_at](docs/api/apps/intake/incoming.md#AlbumFolder-changed_at) | Когда в альбоме последний раз что-то менялось (время Unix). |
| | [📦 WalkProblem](docs/api/apps/intake/incoming.md#WalkProblem) | Папка или файл, которые не удалось прочитать. |
| | [🔧 walk](docs/api/apps/intake/incoming.md#walk) | Находит в Incoming папки альбомов. |
| | [🔧 find_album](docs/api/apps/intake/incoming.md#find_album) | Находит заново одну папку альбома — для разбора кандидата. |
| [**`apps/intake/issues.py`**](docs/api/apps/intake/issues.md) | | |
| | [📦 IssueLevel](docs/api/apps/intake/issues.md#IssueLevel) | Ошибка не даёт разобрать кандидата, предупреждение — нет. |
| | [📦 IssueCode](docs/api/apps/intake/issues.md#IssueCode) | Коды ошибок и предупреждений разбора. |
| | [📦 Issue](docs/api/apps/intake/issues.md#Issue) | Одна ошибка или предупреждение разбора. |
| | [🔧 error](docs/api/apps/intake/issues.md#error) | Ошибка: кандидат не разбирается, пока её не устранят. |
| | [🔧 warning](docs/api/apps/intake/issues.md#warning) | Предупреждение: разбор продолжается, но принимающему стоит посмотреть. |
| | [🔧 has_errors](docs/api/apps/intake/issues.md#has_errors) | Есть ли среди записей хоть одна ошибка. |
| [**`apps/intake/models.py`**](docs/api/apps/intake/models.md) | | |
| | [📦 CandidateStatus](docs/api/apps/intake/models.md#CandidateStatus) | Этапы, через которые проходит кандидат. |
| | [🔧 as_is_key](docs/api/apps/intake/models.md#as_is_key) | Ключ поля «как в файле»: поле альбома — «album», трека — «track_title@1-03». |
| | [🔧 parse_as_is_key](docs/api/apps/intake/models.md#parse_as_is_key) | Обратно к полю и позиции трека (диск, номер); у поля альбома позиции нет. |
| | [📦 DuplicateDecision](docs/api/apps/intake/models.md#DuplicateDecision) | Что делать, если такой альбом уже есть в коллекции или в очереди. |
| | [📦 Candidate](docs/api/apps/intake/models.md#Candidate) | Папка в Incoming, которая ждёт решения: принять в коллекцию или отклонить. |
| | [📦 CandidateTrack](docs/api/apps/intake/models.md#CandidateTrack) | Трек кандидата. У образа с CUE несколько треков ссылаются на один файл. |
| | [📦 CoverSource](docs/api/apps/intake/models.md#CoverSource) | Откуда взят вариант обложки. |
| | [📦 CandidateCover](docs/api/apps/intake/models.md#CandidateCover) | Вариант обложки альбома, который нашёл разбор. Отмечен из них не больше одного. |
| | [⚙️ CandidateCover.key](docs/api/apps/intake/models.md#CandidateCover-key) | Как вариант записывается в `Candidate.cover_choice`: «folder:cover.jpg». |
| | [📦 ProposalField](docs/api/apps/intake/models.md#ProposalField) | Поля, по которым разбор предлагает значения. |
| | [📦 ProposalSource](docs/api/apps/intake/models.md#ProposalSource) | Откуда взято предложенное значение. |
| | [📦 Proposal](docs/api/apps/intake/models.md#Proposal) | Вариант значения поля от одного источника. |
| [**`apps/intake/releases.py`**](docs/api/apps/intake/releases.md) | | |
| | [📦 Marking](docs/api/apps/intake/releases.md#Marking) | Какое издание отмечено и почему. |
| | [📦 Lookup](docs/api/apps/intake/releases.md#Lookup) | Что нашлось в MusicBrainz для кандидата. |
| | [⚙️ Lookup.exact](docs/api/apps/intake/releases.md#Lookup-exact) | Издание найдено по номеру или выбрано человеком: его поля издания можно отмечать. |
| | [🔧 look_up](docs/api/apps/intake/releases.md#look_up) | Ищет издания альбома, отмечает подходящее и получает его подробности. |
| | [🔧 look_up_chosen](docs/api/apps/intake/releases.md#look_up_chosen) | Как `look_up`, но издание уже выбрал человек — оно и остаётся отмеченным. |
| | [🔧 mark_release](docs/api/apps/intake/releases.md#mark_release) | Отмечает издание по каталожному номеру или по числу треков. |
| | [🔧 release_values](docs/api/apps/intake/releases.md#release_values) | Что издание предлагает для полей альбома и названий треков. |
| | [🔧 edition_text](docs/api/apps/intake/releases.md#edition_text) | Издание одной строкой: «1999, Capitol Records, JP, TOCP-65272». |
| | [🔧 reselect_release](docs/api/apps/intake/releases.md#reselect_release) | Пересобирает предложения MusicBrainz по изданию, которое выбрал человек. |
| | [🔧 choose_release](docs/api/apps/intake/releases.md#choose_release) | Принимающий выбирает издание MusicBrainz — из найденных или из своего поиска. |
| | [🔧 release_variant](docs/api/apps/intake/releases.md#release_variant) | Издание в том виде, в каком варианты изданий лежат у кандидата. |
| | [🔧 release_of](docs/api/apps/intake/releases.md#release_of) | Издание как вариант для выбора — по его подробностям, без поиска. |
| | [🔧 search_title](docs/api/apps/intake/releases.md#search_title) | Название для поиска — без хвостов в скобках: «Risk (1999 Toshiba, Japan)» → «Risk». |
| [**`apps/intake/scanner.py`**](docs/api/apps/intake/scanner.md) | | |
| | [📦 Outcome](docs/api/apps/intake/scanner.md#Outcome) | Что произошло с папкой альбома при сканировании. |
| | [📦 ScanSummary](docs/api/apps/intake/scanner.md#ScanSummary) | Итоги сканирования — для журнала и ответа API. |
| | [⚙️ ScanSummary.count](docs/api/apps/intake/scanner.md#ScanSummary-count) | Учитывает одну папку. |
| | [⚙️ ScanSummary.message](docs/api/apps/intake/scanner.md#ScanSummary-message) | Итоги одной строкой для журнала. |
| | [🔧 scan](docs/api/apps/intake/scanner.md#scan) | Обходит Incoming и приводит кандидатов в соответствие с папками. |
| [**`apps/intake/selection.py`**](docs/api/apps/intake/selection.md) | | |
| | [📦 FieldChoice](docs/api/apps/intake/selection.md#FieldChoice) | Выбор по одному полю альбома или трека. |
| | [📦 ArtistChoice](docs/api/apps/intake/selection.md#ArtistChoice) | Исполнитель: существующий эталон или новое имя; пусто — не выбран. |
| | [📦 CoverChoice](docs/api/apps/intake/selection.md#CoverChoice) | Обложка: один из вариантов кандидата; пусто — без обложки. |
| | [📦 DuplicateChoice](docs/api/apps/intake/selection.md#DuplicateChoice) | Решение по похожему альбому коллекции; пустое решение — не выбрано. |
| | [📦 Selection](docs/api/apps/intake/selection.md#Selection) | Набор выбора. None у исполнителя, обложки и решения — «не менять». |
| | [📦 Change](docs/api/apps/intake/selection.md#Change) | Одно изменение — одна запись журнала. |
| | [🔧 save_selection](docs/api/apps/intake/selection.md#save_selection) | Сохраняет набор выбора и пишет в журнал каждое изменение. |
| | [🔧 duplicate_problem](docs/api/apps/intake/selection.md#duplicate_problem) | Почему решение по похожему альбому нельзя выполнить; None — можно. |
| | [🔧 edition_after](docs/api/apps/intake/selection.md#edition_after) | Каким будет издание кандидата после сохранения набора. |
| [**`apps/intake/serializers.py`**](docs/api/apps/intake/serializers.md) | | |
| | [📦 ScanSummarySerializer](docs/api/apps/intake/serializers.md#ScanSummarySerializer) | Итоги одного сканирования. |
| | [📦 ScanStateSerializer](docs/api/apps/intake/serializers.md#ScanStateSerializer) | Состояние сканирования Incoming. |
| | [📦 IssueSerializer](docs/api/apps/intake/serializers.md#IssueSerializer) | Ошибка или предупреждение разбора. |
| | [📦 UserRefSerializer](docs/api/apps/intake/serializers.md#UserRefSerializer) | Пользователь: ID и логин. |
| | [📦 ArtistRefSerializer](docs/api/apps/intake/serializers.md#ArtistRefSerializer) | Исполнитель словаря: ID, имя и уточнение для одноимённых. |
| | [📦 ReturnSerializer](docs/api/apps/intake/serializers.md#ReturnSerializer) | Возврат кандидата в очередь. |
| | [📦 RejectSerializer](docs/api/apps/intake/serializers.md#RejectSerializer) | Отклонение кандидата. |
| | [📦 ReleaseChoiceSerializer](docs/api/apps/intake/serializers.md#ReleaseChoiceSerializer) | Выбор издания MusicBrainz. |
| | [📦 MusicBrainzSearchSerializer](docs/api/apps/intake/serializers.md#MusicBrainzSearchSerializer) | Свой запрос к MusicBrainz, когда разбор не нашёл нужное издание. |
| | [⚙️ MusicBrainzSearchSerializer.validate](docs/api/apps/intake/serializers.md#MusicBrainzSearchSerializer-validate) | Без альбома и каталожного номера искать нечего: по одному исполнителю — сотни. |
| | [📦 FieldChoiceSerializer](docs/api/apps/intake/serializers.md#FieldChoiceSerializer) | Выбор по одному полю: вариант, своё значение или «как в файле». |
| | [⚙️ FieldChoiceSerializer.validate](docs/api/apps/intake/serializers.md#FieldChoiceSerializer-validate) | Ровно один способ выбора; трек — только у полей трека; своё значение корректно. |
| | [📦 ArtistChoiceSerializer](docs/api/apps/intake/serializers.md#ArtistChoiceSerializer) | Исполнитель альбома: существующий эталон или новый. |
| | [⚙️ ArtistChoiceSerializer.validate](docs/api/apps/intake/serializers.md#ArtistChoiceSerializer-validate) | Либо существующий исполнитель, либо новое имя. |
| | [📦 DuplicateChoiceSerializer](docs/api/apps/intake/serializers.md#DuplicateChoiceSerializer) | Решение по альбому, который уже есть в коллекции. |
| | [⚙️ DuplicateChoiceSerializer.validate](docs/api/apps/intake/serializers.md#DuplicateChoiceSerializer-validate) | Для всех решений, кроме отклонения, нужен альбом. |
| | [📦 SelectionSerializer](docs/api/apps/intake/serializers.md#SelectionSerializer) | Набор выбора принимающего. Чего в наборе нет, то остаётся как было. |
| | [⚙️ SelectionSerializer.validate_fields](docs/api/apps/intake/serializers.md#SelectionSerializer-validate_fields) | Треки и варианты должны принадлежать этому кандидату и этому полю. |
| | [⚙️ SelectionSerializer.validate_artist](docs/api/apps/intake/serializers.md#SelectionSerializer-validate_artist) | Существующий — активный эталон; новый — не путается с одноимёнными. |
| | [⚙️ SelectionSerializer.validate_cover](docs/api/apps/intake/serializers.md#SelectionSerializer-validate_cover) | Обложка — один из вариантов этого кандидата. |
| | [⚙️ SelectionSerializer.validate_duplicate](docs/api/apps/intake/serializers.md#SelectionSerializer-validate_duplicate) | Альбом решения — из коллекции, не из корзины. |
| | [⚙️ SelectionSerializer.validate](docs/api/apps/intake/serializers.md#SelectionSerializer-validate) | «Рядом» и «дополнить» не должны столкнуться с тем, что уже лежит в коллекции. |
| | [⚙️ SelectionSerializer.selection](docs/api/apps/intake/serializers.md#SelectionSerializer-selection) | Проверенный набор для сохранения. |
| | [📦 CandidateSerializer](docs/api/apps/intake/serializers.md#CandidateSerializer) | Кандидат в очереди Входящих. |
| | [⚙️ CandidateSerializer.get_error_count](docs/api/apps/intake/serializers.md#CandidateSerializer-get_error_count) | Сколько ошибок разбора. |
| | [⚙️ CandidateSerializer.get_warning_count](docs/api/apps/intake/serializers.md#CandidateSerializer-get_warning_count) | Сколько предупреждений разбора. |
| | [📦 ProposalSerializer](docs/api/apps/intake/serializers.md#ProposalSerializer) | Вариант значения поля от одного источника. |
| | [📦 CandidateTrackSerializer](docs/api/apps/intake/serializers.md#CandidateTrackSerializer) | Трек кандидата с вариантами его полей. |
| | [📦 ReleaseVariantSerializer](docs/api/apps/intake/serializers.md#ReleaseVariantSerializer) | Издание альбома из MusicBrainz — вариант для выбора. |
| | [📦 SimilarArtistSerializer](docs/api/apps/intake/serializers.md#SimilarArtistSerializer) | Исполнитель словаря, похожий на исполнителя кандидата. |
| | [📦 CollectionAlbumSerializer](docs/api/apps/intake/serializers.md#CollectionAlbumSerializer) | Альбом коллекции, похожий на кандидата: другое издание или тот же альбом. |
| | [📦 CandidateCoverSerializer](docs/api/apps/intake/serializers.md#CandidateCoverSerializer) | Вариант обложки альбома. |
| | [⚙️ CandidateCoverSerializer.get_preview_url](docs/api/apps/intake/serializers.md#CandidateCoverSerializer-get_preview_url) | Адрес картинки для показа. |
| | [📦 CandidateDetailSerializer](docs/api/apps/intake/serializers.md#CandidateDetailSerializer) | Карточка кандидата: всё, что нужно принимающему для решения. |
| | [⚙️ CandidateDetailSerializer.get_proposals](docs/api/apps/intake/serializers.md#CandidateDetailSerializer-get_proposals) | Варианты полей альбома; варианты полей трека — внутри треков. |
| | [⚙️ CandidateDetailSerializer.get_similar_artists](docs/api/apps/intake/serializers.md#CandidateDetailSerializer-get_similar_artists) | Исполнители словаря, похожие на отмеченного исполнителя кандидата. |
| | [⚙️ CandidateDetailSerializer.get_collection_albums](docs/api/apps/intake/serializers.md#CandidateDetailSerializer-get_collection_albums) | Альбомы этого исполнителя в коллекции: все издания и качества. |
| | [⚙️ CandidateDetailSerializer.get_target_path](docs/api/apps/intake/serializers.md#CandidateDetailSerializer-get_target_path) | Папка альбома в коллекции; только у открытого кандидата, пока её можно построить. |
| [**`apps/intake/tagging.py`**](docs/api/apps/intake/tagging.md) | | |
| | [🔧 track_tags](docs/api/apps/intake/tagging.md#track_tags) | Собирает теги каждого трека кандидата. |
| [**`apps/intake/target.py`**](docs/api/apps/intake/target.md) | | |
| | [📦 Target](docs/api/apps/intake/target.md#Target) | Куда ляжет кандидат. |
| | [🔧 image_problem](docs/api/apps/intake/target.md#image_problem) | Почему образ с CUE нельзя нарезать; None — образов нет или они нарезаются. |
| | [🔧 candidate_target](docs/api/apps/intake/target.md#candidate_target) | Строит раскладку кандидата и проверяет, свободно ли место. |
| | [🔧 expected_quality](docs/api/apps/intake/target.md#expected_quality) | Качество альбома, каким оно будет в коллекции: образ с CUE после нарезки — FLAC. |
| [**`apps/intake/tasks.py`**](docs/api/apps/intake/tasks.md) | | |
| | [🔧 scan_lock](docs/api/apps/intake/tasks.md#scan_lock) | Блокировка «одно сканирование за раз»; отдаёт True, если удалось её взять. |
| | [🔧 is_scan_running](docs/api/apps/intake/tasks.md#is_scan_running) | Идёт ли сейчас сканирование. |
| | [🔧 last_scan_started](docs/api/apps/intake/tasks.md#last_scan_started) | Когда последний раз начиналось сканирование. |
| | [🔧 last_scan_result](docs/api/apps/intake/tasks.md#last_scan_result) | Итог последнего сканирования: когда закончилось и что нашло. |
| | [🔧 scan_incoming](docs/api/apps/intake/tasks.md#scan_incoming) | Сканирует Incoming. `user_id` — кто запустил; None — расписание. |
| | [🔧 queue_analysis](docs/api/apps/intake/tasks.md#queue_analysis) | Ставит в очередь разбор всех кандидатов, которые его ждут. |
| | [🔧 analyze_candidate](docs/api/apps/intake/tasks.md#analyze_candidate) | Разбирает одного кандидата. |
| | [🔧 move_rejected](docs/api/apps/intake/tasks.md#move_rejected) | Переносит папку отклонённого кандидата в корзину. |
| | [🔧 add_to_collection](docs/api/apps/intake/tasks.md#add_to_collection) | Добавляет принятый альбом в коллекцию: бэкап, нарезка, теги, перенос, записи в базе. |
| | [🔧 scan_tick](docs/api/apps/intake/tasks.md#scan_tick) | Запускает сканирование, если по расписанию из настроек подошло время. |
| [**`apps/intake/trash.py`**](docs/api/apps/intake/trash.md) | | |
| | [🔧 move_to_trash](docs/api/apps/intake/trash.md#move_to_trash) | Переносит файлы кандидата из Incoming в `Trash/rejected/`. |
| | [🔧 move_album_to_trash](docs/api/apps/intake/trash.md#move_album_to_trash) | Переносит папку альбома из коллекции в `Trash/collection/`. |
| [**`apps/intake/views.py`**](docs/api/apps/intake/views.md) | | |
| | [⚙️ ScanView.required_permissions](docs/api/apps/intake/views.md#ScanView-required_permissions) | Смотреть состояние может любой, кто видит Входящие, запускать — Пополнение. |
| | [⚙️ ScanView.get](docs/api/apps/intake/views.md#ScanView-get) | Отдаёт состояние сканирования. |
| | [⚙️ ScanView.post](docs/api/apps/intake/views.md#ScanView-post) | Ставит сканирование в очередь, если оно ещё не идёт. |
| | [⚙️ CandidateViewSet.take](docs/api/apps/intake/views.md#CandidateViewSet-take) | Берёт кандидата в работу. |
| | [⚙️ CandidateViewSet.return_](docs/api/apps/intake/views.md#CandidateViewSet-return_) | Возвращает кандидата в очередь. |
| | [⚙️ CandidateViewSet.selection](docs/api/apps/intake/views.md#CandidateViewSet-selection) | Сохраняет набор выбора. |
| | [⚙️ CandidateViewSet.musicbrainz_release](docs/api/apps/intake/views.md#CandidateViewSet-musicbrainz_release) | Выбирает издание MusicBrainz. |
| | [⚙️ CandidateViewSet.musicbrainz_search](docs/api/apps/intake/views.md#CandidateViewSet-musicbrainz_search) | Ищет издания в MusicBrainz по запросу принимающего. |
| | [⚙️ CandidateViewSet.reparse](docs/api/apps/intake/views.md#CandidateViewSet-reparse) | Отправляет кандидата на повторный разбор. |
| | [⚙️ CandidateViewSet.reject](docs/api/apps/intake/views.md#CandidateViewSet-reject) | Отклоняет кандидата. |
| | [⚙️ CandidateViewSet.accept](docs/api/apps/intake/views.md#CandidateViewSet-accept) | Сохраняет итоговый набор и подтверждает кандидата. |
| | [⚙️ CandidateViewSet.history](docs/api/apps/intake/views.md#CandidateViewSet-history) | Отдаёт записи журнала по кандидату. |
| | [⚙️ CandidateViewSet.cover](docs/api/apps/intake/views.md#CandidateViewSet-cover) | Отдаёт картинку варианта обложки. |
| [**`apps/intake/workflow.py`**](docs/api/apps/intake/workflow.md) | | |
| | [📦 TransitionError](docs/api/apps/intake/workflow.md#TransitionError) | Переход невозможен; сообщение — для человека. |
| | [📦 WrongStatusError](docs/api/apps/intake/workflow.md#WrongStatusError) | Кандидат не в том статусе: его уже взяли, вернули или закрыли. |
| | [📦 NotAllowedError](docs/api/apps/intake/workflow.md#NotAllowedError) | Нет права или кандидат в работе у другого человека. |
| | [📦 NotReadyError](docs/api/apps/intake/workflow.md#NotReadyError) | Подтверждать рано: чего-то не хватает. API отдаёт это как 400 по полям. |
| | [🔧 take](docs/api/apps/intake/workflow.md#take) | Берёт кандидата в работу: пока он у этого человека, другие его не правят. |
| | [🔧 return_to_queue](docs/api/apps/intake/workflow.md#return_to_queue) | Возвращает кандидата из работы в очередь. |
| | [🔧 ensure_editable](docs/api/apps/intake/workflow.md#ensure_editable) | Проверяет, что человек может править кандидата: он в работе и именно у него. |
| | [🔧 reparse](docs/api/apps/intake/workflow.md#reparse) | Отправляет кандидата на повторный разбор. |
| | [🔧 reject](docs/api/apps/intake/workflow.md#reject) | Отклоняет кандидата; его папка уходит из Incoming в корзину. |
| | [🔧 accept](docs/api/apps/intake/workflow.md#accept) | Подтверждает кандидата: альбом ставится в очередь на добавление в коллекцию. |
| | [🔧 finish_adding](docs/api/apps/intake/workflow.md#finish_adding) | Альбом добавлен в коллекцию: кандидат становится принятым. |
| | [🔧 fail_adding](docs/api/apps/intake/workflow.md#fail_adding) | Добавление не удалось: кандидат возвращается к тому, кто его подтвердил. |
| [**`apps/integrations/coverart.py`**](docs/api/apps/integrations/coverart.md) | | |
| | [📦 CoverArtError](docs/api/apps/integrations/coverart.md#CoverArtError) | Cover Art Archive недоступен или ответил непонятно; сообщение — для человека. |
| | [📦 CoverArt](docs/api/apps/integrations/coverart.md#CoverArt) | Передняя обложка издания. |
| | [🔧 front_cover](docs/api/apps/integrations/coverart.md#front_cover) | Находит переднюю обложку издания. |
| | [🔧 download](docs/api/apps/integrations/coverart.md#download) | Скачивает картинку обложки. |
| [**`apps/integrations/lms.py`**](docs/api/apps/integrations/lms.md) | | |
| | [📦 LmsError](docs/api/apps/integrations/lms.md#LmsError) | LMS недоступен или ответил не так; сообщение — для человека, с адресом сервера. |
| | [🔧 is_scanning](docs/api/apps/integrations/lms.md#is_scanning) | Идёт ли сейчас сканирование библиотеки. |
| | [🔧 start_rescan](docs/api/apps/integrations/lms.md#start_rescan) | Запускает сканирование изменений в библиотеке. |
| [**`apps/integrations/musicbrainz.py`**](docs/api/apps/integrations/musicbrainz.md) | | |
| | [📦 MusicBrainzError](docs/api/apps/integrations/musicbrainz.md#MusicBrainzError) | MusicBrainz выключен, недоступен или ответил ошибкой. |
| | [📦 ReleaseNotFoundError](docs/api/apps/integrations/musicbrainz.md#ReleaseNotFoundError) | Релиза с таким MBID в MusicBrainz нет: ошибка в запросе, а не в сервисе. |
| | [📦 Release](docs/api/apps/integrations/musicbrainz.md#Release) | Издание альбома из поиска — один из вариантов для выбора. |
| | [📦 ReleaseTrack](docs/api/apps/integrations/musicbrainz.md#ReleaseTrack) | Трек релиза. |
| | [📦 ReleaseDetails](docs/api/apps/integrations/musicbrainz.md#ReleaseDetails) | Подробности релиза для предложений по полям. |
| | [🔧 search_releases](docs/api/apps/integrations/musicbrainz.md#search_releases) | Ищет издания альбома. |
| | [🔧 get_release](docs/api/apps/integrations/musicbrainz.md#get_release) | Получает релиз с треками, группой релиза, лейблом и жанрами. |
| | [🔧 user_agent](docs/api/apps/integrations/musicbrainz.md#user_agent) | Как мы представляемся внешним сервисам: программа, версия и контакт. |
| [**`apps/reports/apps.py`**](docs/api/apps/reports/apps.md) | | |
| | [📦 ReportsConfig](docs/api/apps/reports/apps.md#ReportsConfig) | Сообщения пользователей об ошибках в альбомах и треках. |
| [**`apps/reports/filters.py`**](docs/api/apps/reports/filters.md) | | |
| | [📦 ReportFilter](docs/api/apps/reports/filters.md#ReportFilter) | Фильтры сообщений: этап разбора, альбом и автор. |
| | [⚙️ ReportFilter.filter_album](docs/api/apps/reports/filters.md#ReportFilter-filter_album) | Сообщения об альбоме и о любом его треке. |
| [**`apps/reports/models.py`**](docs/api/apps/reports/models.md) | | |
| | [📦 ReportStatus](docs/api/apps/reports/models.md#ReportStatus) | Этапы разбора сообщения об ошибке. |
| | [📦 Report](docs/api/apps/reports/models.md#Report) | Сообщение об ошибке в альбоме или треке от пользователя без права правки. |
| [**`apps/reports/serializers.py`**](docs/api/apps/reports/serializers.md) | | |
| | [📦 ReportUserSerializer](docs/api/apps/reports/serializers.md#ReportUserSerializer) | Пользователь: ID и логин. |
| | [📦 ReportAlbumSerializer](docs/api/apps/reports/serializers.md#ReportAlbumSerializer) | Альбом, о котором сообщение: ID, название и имя исполнителя. |
| | [📦 ReportTrackSerializer](docs/api/apps/reports/serializers.md#ReportTrackSerializer) | Трек, о котором сообщение: ID, название и альбом, в котором он лежит. |
| | [📦 ReportSerializer](docs/api/apps/reports/serializers.md#ReportSerializer) | Сообщение об ошибке. |
| | [📦 ReportCreateSerializer](docs/api/apps/reports/serializers.md#ReportCreateSerializer) | Новое сообщение об ошибке: что не так и в чём именно. |
| | [⚙️ ReportCreateSerializer.validate](docs/api/apps/reports/serializers.md#ReportCreateSerializer-validate) | Сообщение бывает об альбоме или о треке, но не об обоих сразу. |
| | [📦 ReportResolveSerializer](docs/api/apps/reports/serializers.md#ReportResolveSerializer) | Закрытие сообщения: что решили и почему. |
| [**`apps/reports/views.py`**](docs/api/apps/reports/views.md) | | |
| | [⚙️ ReportViewSet.create](docs/api/apps/reports/views.md#ReportViewSet-create) | Создаёт сообщение от имени текущего пользователя. |
| | [⚙️ ReportViewSet.take](docs/api/apps/reports/views.md#ReportViewSet-take) | Берёт сообщение в работу. |
| | [⚙️ ReportViewSet.resolve](docs/api/apps/reports/views.md#ReportViewSet-resolve) | Закрывает сообщение: исправлено или отклонено. |
| [**`apps/users/apps.py`**](docs/api/apps/users/apps.md) | | |
| | [📦 UsersConfig](docs/api/apps/users/apps.md#UsersConfig) | Пользователи, роли и дополнительные права. |
| [**`apps/users/filters.py`**](docs/api/apps/users/filters.md) | | |
| | [📦 UserFilter](docs/api/apps/users/filters.md#UserFilter) | Фильтры списка пользователей. |
| [**`apps/users/models.py`**](docs/api/apps/users/models.md) | | |
| | [📦 User](docs/api/apps/users/models.md#User) | Пользователь сервиса — член семьи с доступом к коллекции. |
| [**`apps/users/roles.py`**](docs/api/apps/users/roles.md) | | |
| | [📦 Role](docs/api/apps/users/roles.md#Role) | Названия групп-ролей. |
| [**`apps/users/serializers.py`**](docs/api/apps/users/serializers.md) | | |
| | [🔧 check_password_strength](docs/api/apps/users/serializers.md#check_password_strength) | Проверяет пароль валидаторами Django и отдаёт ошибки в виде, понятном DRF. |
| | [📦 TokenPairSerializer](docs/api/apps/users/serializers.md#TokenPairSerializer) | Ответ на вход и смену пароля — только для схемы API. |
| | [📦 LogoutSerializer](docs/api/apps/users/serializers.md#LogoutSerializer) | Выход: какой refresh-токен отозвать. |
| | [⚙️ LogoutSerializer.validate_refresh](docs/api/apps/users/serializers.md#LogoutSerializer-validate_refresh) | Проверяет, что токен действующий и принадлежит вошедшему пользователю. |
| | [📦 ProfileSerializer](docs/api/apps/users/serializers.md#ProfileSerializer) | Профиль вошедшего пользователя. |
| | [⚙️ ProfileSerializer.get_roles](docs/api/apps/users/serializers.md#ProfileSerializer-get_roles) | Названия групп-ролей. |
| | [⚙️ ProfileSerializer.get_permissions](docs/api/apps/users/serializers.md#ProfileSerializer-get_permissions) | Права роли и дополнительные права вместе. |
| | [📦 PasswordChangeSerializer](docs/api/apps/users/serializers.md#PasswordChangeSerializer) | Смена своего пароля. |
| | [⚙️ PasswordChangeSerializer.validate_old_password](docs/api/apps/users/serializers.md#PasswordChangeSerializer-validate_old_password) | Старый пароль должен подходить. |
| | [🔧 grantable_permissions](docs/api/apps/users/serializers.md#grantable_permissions) | Права, которые можно выдать пользователю дополнительно. |
| | [🔧 permission_code](docs/api/apps/users/serializers.md#permission_code) | Право в записи `приложение.код`, как в `user.has_perm()`. |
| | [📦 PermissionCodeField](docs/api/apps/users/serializers.md#PermissionCodeField) | Право в API — строка `catalog.trash_album`, а не номер записи. |
| | [📦 UserSerializer](docs/api/apps/users/serializers.md#UserSerializer) | Пользователь глазами владельца: роли, дополнительные права, блокировка. |
| | [⚙️ UserSerializer.validate_password](docs/api/apps/users/serializers.md#UserSerializer-validate_password) | Пароль нового пользователя проверяется теми же правилами, что и при смене. |
| | [📦 RoleSerializer](docs/api/apps/users/serializers.md#RoleSerializer) | Роль и её права. |
| | [📦 PermissionSerializer](docs/api/apps/users/serializers.md#PermissionSerializer) | Право, которое можно выдать дополнительно. |
| | [⚙️ PermissionSerializer.get_code](docs/api/apps/users/serializers.md#PermissionSerializer-get_code) | Право в записи `приложение.код`. |
| | [📦 SetPasswordSerializer](docs/api/apps/users/serializers.md#SetPasswordSerializer) | Новый пароль, который задаёт владелец. |
| | [⚙️ SetPasswordSerializer.validate_password](docs/api/apps/users/serializers.md#SetPasswordSerializer-validate_password) | Пароль проверяется теми же правилами, что и при смене. |
| [**`apps/users/services.py`**](docs/api/apps/users/services.md) | | |
| | [🔧 is_owner](docs/api/apps/users/services.md#is_owner) | Состоит ли пользователь в роли «Владелец». |
| | [🔧 is_last_active_owner](docs/api/apps/users/services.md#is_last_active_owner) | Последний ли это активный владелец: без него сервисом некому управлять. |
| | [🔧 sync_staff_flag](docs/api/apps/users/services.md#sync_staff_flag) | Вход в Django Admin — у владельцев и суперпользователей. |
| | [🔧 snapshot](docs/api/apps/users/services.md#snapshot) | То, что владелец может поменять у пользователя, — для журнала «было/стало». |
| [**`apps/users/tasks.py`**](docs/api/apps/users/tasks.md) | | |
| | [🔧 flush_expired_tokens](docs/api/apps/users/tasks.md#flush_expired_tokens) | Удаляет из базы просроченные refresh-токены и их отметки об отзыве. |
| [**`apps/users/tokens.py`**](docs/api/apps/users/tokens.md) | | |
| | [🔧 revoke_all_tokens](docs/api/apps/users/tokens.md#revoke_all_tokens) | Отзывает все выданные пользователю refresh-токены. |
| | [🔧 issue_tokens](docs/api/apps/users/tokens.md#issue_tokens) | Выдаёт новую пару токенов, как при входе. |
| [**`apps/users/views.py`**](docs/api/apps/users/views.md) | | |
| | [🔧 current_user](docs/api/apps/users/views.md#current_user) | Вошедший пользователь. Вью с `IsAuthenticated` сюда анонима не пустят. |
| | [🔧 client_address](docs/api/apps/users/views.md#client_address) | Адрес клиента для журнала. |
| | [⚙️ LogoutView.post](docs/api/apps/users/views.md#LogoutView-post) | Отзывает переданный refresh-токен. |
| | [⚙️ PasswordChangeView.post](docs/api/apps/users/views.md#PasswordChangeView-post) | Меняет пароль и перевыпускает токены. |
| | [⚙️ UserViewSet.block](docs/api/apps/users/views.md#UserViewSet-block) | Блокирует пользователя. |
| | [⚙️ UserViewSet.unblock](docs/api/apps/users/views.md#UserViewSet-unblock) | Снимает блокировку. |
| | [⚙️ UserViewSet.set_password](docs/api/apps/users/views.md#UserViewSet-set_password) | Задаёт пароль пользователю. |

> 📘 **Полная документация** доступна в папке [`docs/api`](docs/api).

</details>
<!-- СЕКЦИЯ_AUTO_API: КОНЕЦ -->

<div id="to-do"></div>

## To do

- [x] Организация проекта: uv, Ruff, mypy, pre-commit, GitHub Actions
- [x] Модели и база данных PostgreSQL
- [x] Вход по JWT, роли и права, журнал действий
- [x] Настройки сервиса
- [x] Сканирование Incoming и разбор: теги, CUE, кодировки, имена, MusicBrainz
- [x] Приёмка: очередь, взятие в работу, выбор, подтверждение, отклонение, история
- [x] Добавление в коллекцию: бэкап, нарезка образов, теги, обложка, раскладка по шаблону, LMS
- [x] Медиатека, исполнители, корзина, сообщения об ошибках
- [x] Docker Compose для NAS, образ в GHCR
- [x] README, Swagger и Redoc, отчёт о покрытии
- [ ] Предварительное прослушивание при приёмке (Nginx, X-Accel-Redirect)
- [ ] Веб-интерфейс на Vue 3
- [ ] Установка на NAS и подключение к LMS
- [ ] Сравнение двух изданий альбома при решении о дубликате

<div id="команда-проекта"></div>

## Команда проекта

- Matvey Bakirov — [mabakirov@gmail.com](mailto:mabakirov@gmail.com) — Back-End Engineer
