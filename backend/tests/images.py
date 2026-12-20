"""Картинки для тестов: крошечные, собираются Pillow на лету."""

import io
from pathlib import Path

from PIL import Image

DEFAULT_COLOR = (200, 30, 30)


def image_bytes(
    width: int = 32,
    height: int = 32,
    kind: str = "JPEG",
    color: tuple[int, int, int] = DEFAULT_COLOR,
) -> bytes:
    """Картинка заданного размера и цвета; от цвета зависят байты — так различаются картинки."""
    out = io.BytesIO()
    Image.new("RGB", (width, height), color).save(out, kind)
    return out.getvalue()


def make_image(
    path: Path,
    width: int = 32,
    height: int = 32,
    color: tuple[int, int, int] = DEFAULT_COLOR,
) -> Path:
    """Картинка в файле; формат — по расширению."""
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (width, height), color).save(path)
    return path
