"""Обложка альбома в коллекции: файл и подписанные ссылки на него."""

from pathlib import Path

from rest_framework.request import Request

from apps.catalog.models import Album
from apps.core.models import ServiceSettings
from apps.core.pictures import picture_url
from apps.intake.covers import COVER_FILE


def cover_file(album: Album) -> Path | None:
    """`cover.jpg` в папке альбома; пусто, если у альбома нет обложки или файл пропал."""
    if not album.has_cover:
        return None
    file = Path(ServiceSettings.load().collection_path) / album.path / COVER_FILE
    return file if file.is_file() else None


def cover_link(request: Request, album: Album, route: str) -> str | None:
    """Ссылка на обложку (`album-cover`) или миниатюру (`album-thumb`); пусто без обложки."""
    file = cover_file(album)
    if file is None:
        return None
    return picture_url(request, route, {"pk": album.pk}, file)
