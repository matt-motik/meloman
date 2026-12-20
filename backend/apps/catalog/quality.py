"""Качество альбома по его файлам: самое частое и, для lossy, средний битрейт.

Одна и та же оценка нужна в двух местах: разбору, который смотрит на файлы
кандидата, и раскладке, которая заранее считает качество будущих файлов.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from apps.catalog.models import quality_label


class QualityItem(Protocol):
    """Файл, у которого можно узнать качество: аудиофайл, трек кандидата или трек коллекции."""

    @property
    def format(self) -> str:
        """Формат файла."""
        ...

    @property
    def sample_rate(self) -> int:
        """Частота дискретизации, Гц."""
        ...

    @property
    def bit_depth(self) -> int | None:
        """Разрядность; None у DSD и форматов со сжатием."""
        ...

    @property
    def bitrate(self) -> int | None:
        """Битрейт, кбит/с, — только у форматов со сжатием."""
        ...


@dataclass(frozen=True)
class FileQuality:
    """Свойства файла, которого ещё нет: каким он станет после обработки."""

    format: str
    sample_rate: int
    bit_depth: int | None
    bitrate: int | None = None


@dataclass(frozen=True)
class AlbumQuality:
    """Качество альбома.

    Attributes:
        label: Запись для имени папки: «FLAC 16-44», «MP3 320».
        kinds: Все встретившиеся виды качества без битрейта, по алфавиту; больше одного —
            треки разного качества.
        sample: Файл, по которому определено качество: первый из самого частого вида.
    """

    label: str
    kinds: tuple[str, ...]
    sample: QualityItem


def album_quality(items: Sequence[QualityItem]) -> AlbumQuality | None:
    """Качество альбома: берётся самый частый вид, у lossy — средний битрейт.

    Args:
        items: Файлы альбома.

    Returns:
        Качество или None, если файлов нет.
    """
    if not items:
        return None
    # Битрейт у AAC и Opus плавает от трека к треку — виды сравниваются без него.
    kinds = Counter(_kind(item) for item in items)
    kind = kinds.most_common(1)[0][0]
    same = [item for item in items if _kind(item) == kind]
    sample = same[0]
    bitrates = [item.bitrate for item in same if item.bitrate]
    average = round(sum(bitrates) / len(bitrates)) if bitrates else None
    label = quality_label(sample.format, sample.sample_rate, sample.bit_depth, average)
    return AlbumQuality(label, tuple(sorted(kinds)), sample)


def _kind(item: QualityItem) -> str:
    """Качество файла без битрейта: «FLAC 16-44», «AAC»."""
    return quality_label(item.format, item.sample_rate, item.bit_depth, None)
