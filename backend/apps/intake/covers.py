"""Обложки кандидата: что нашёл разбор и какая из них отмечена.

Вариантов три: картинка в папке альбома, картинка в тегах трека и обложка издания
из Cover Art Archive. Разбор только отмечает подходящую, выбирает человек, и его
выбор переживает повторный разбор.

Отмечается так: картинка в корне папки с именем `cover`, `folder` или `front`,
иначе самая большая в корне, иначе самая большая из тегов, иначе обложка из архива.
Если отмеченная картинка мельче 500 px, а в архиве обложка есть, берётся она.

При добавлении в коллекцию отмеченная обложка ложится в папку альбома как `cover.jpg`;
всё, что не JPEG, перекодируется.
"""

import io
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from PIL import Image

from apps.audio.tags import AudioReadError, read_picture
from apps.core.models import ServiceSettings
from apps.intake.incoming import AlbumFolder
from apps.intake.issues import Issue, IssueCode, warning
from apps.intake.models import NO_COVER, Candidate, CandidateCover, CoverSource
from apps.integrations.coverart import CoverArt, CoverArtError, download

IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff"})
# Имена файлов обложки, лучшее первым.
FRONT_NAMES = ("cover", "folder", "front")
# Картинка мельче этого по длинной стороне для обложки мала.
MIN_SIDE = 500
PREVIEW_SIDE = 500
# Миниатюра обложки альбома в сетке медиатеки.
THUMB_SIDE = 300
# Имя обложки в папке альбома.
COVER_FILE = "cover.jpg"
# Обложка в тегах треков не больше этого по длинной стороне: иначе каждый трек
# тащит на себе картинку в несколько мегабайт.
EMBED_SIDE = 1000
JPEG_QUALITY = 95


class CoverError(Exception):
    """Обложку не удалось получить или обработать; сообщение — для человека."""


def find_folder_covers(root: Path, album: AlbumFolder) -> list[CandidateCover]:
    """Картинки в папках альбома, в том числе в подпапках со сканами.

    Args:
        root: Папка Incoming.
        album: Папка альбома.

    Returns:
        Варианты по алфавиту путей; файлы, которые не открываются как картинки, пропущены.
    """
    found = []
    for file in sorted(album.files, key=lambda f: f.path):
        if PurePosixPath(file.path).suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        if size := _size(root / file.path):
            found.append(
                CandidateCover(
                    source=CoverSource.FOLDER,
                    path=file.path,
                    width=size[0],
                    height=size[1],
                    file_size=file.size,
                )
            )
    return found


def find_embedded_covers(root: Path, tracks: list[str]) -> list[CandidateCover]:
    """Картинки в тегах треков; одинаковые, как у всех треков альбома, — один вариант.

    Args:
        root: Папка Incoming.
        tracks: Файлы, в которых есть картинка.

    Returns:
        Варианты; путь — первый файл с такой картинкой.
    """
    found = []
    seen: set[bytes] = set()
    for path in tracks:
        data = read_picture(root / path)
        if data is None or data in seen:
            continue
        seen.add(data)
        if size := _size(io.BytesIO(data)):
            found.append(
                CandidateCover(
                    source=CoverSource.EMBEDDED,
                    path=path,
                    width=size[0],
                    height=size[1],
                    file_size=len(data),
                )
            )
    return found


def archive_cover(found: CoverArt) -> CandidateCover:
    """Вариант из Cover Art Archive; кандидата и отметку ему ставит тот, кто сохраняет."""
    return CandidateCover(
        source=CoverSource.COVERARTARCHIVE, url=found.url, preview_url=found.preview_url
    )


def save_covers(candidate: Candidate, found: list[CandidateCover]) -> Issue | None:
    """Заменяет варианты обложки найденными и отмечает одну из них.

    Args:
        candidate: Кандидат; его `cover_choice` меняется, сохраняет его вызывающий.
        found: Варианты, которые нашёл разбор.

    Returns:
        Предупреждение, если выбранной человеком обложки больше нет — например,
        файл удалили. Иначе None.
    """
    candidate.covers.all().delete()
    for cover in found:
        cover.candidate = candidate
    CandidateCover.objects.bulk_create(found)
    if lost := _mark(candidate):
        return warning(
            IssueCode.COVER_MISSING,
            "Выбранной обложки больше нет среди найденных — проверьте, какая отмечена.",
            lost.partition(":")[2],
        )
    return None


def replace_archive(candidate: Candidate, found: CoverArt | None) -> None:
    """Меняет обложку Cover Art Archive на обложку нового издания и отмечает заново.

    Args:
        candidate: Кандидат; его `cover_choice` может измениться, сохраняет его вызывающий.
        found: Обложка нового издания или None, если у него обложки нет.
    """
    candidate.covers.filter(source=CoverSource.COVERARTARCHIVE).delete()
    if found is not None:
        candidate.covers.add(archive_cover(found), bulk=False)
    _mark(candidate)


def preview_file(cover: CandidateCover) -> Path:
    """Файл, из которого делается превью: картинка в папке или трек с картинкой в тегах."""
    return Path(ServiceSettings.load().incoming_path) / cover.path


def preview_jpeg(cover: CandidateCover) -> bytes | None:
    """Уменьшенная копия обложки для показа: JPEG не больше 500 px.

    Args:
        cover: Вариант из папки альбома или из тегов трека.

    Returns:
        Байты JPEG или None, если файла нет или картинка не читается.
    """
    file = preview_file(cover)
    try:
        if cover.source == CoverSource.EMBEDDED:
            data = read_picture(file)
            if data is None:
                return None
            return shrink_jpeg(io.BytesIO(data), PREVIEW_SIDE)
        return shrink_jpeg(file, PREVIEW_SIDE)
    except OSError, AudioReadError:
        return None


def shrink_jpeg(source: Path | BinaryIO, side: int) -> bytes:
    """Копия картинки в JPEG, которая влезает в квадрат `side` px; мелкую не увеличивает.

    JPEG при этом декодируется сразу в уменьшенном виде (`thumbnail()` просит об этом
    у Pillow сам), поэтому миниатюру из большой обложки можно делать на каждый запрос.

    Args:
        source: Файл или поток с картинкой.
        side: Наибольшая сторона, px.

    Returns:
        Байты JPEG.

    Raises:
        OSError: Картинка не открывается или обрезана.
    """
    with Image.open(source) as image:
        image.thumbnail((side, side))
        out = io.BytesIO()
        image.convert("RGB").save(out, "JPEG")
    return out.getvalue()


def cover_jpeg(cover: CandidateCover, root: Path) -> bytes:
    """JPEG выбранной обложки: JPEG остаётся как есть, остальное перекодируется.

    Args:
        cover: Выбранный вариант.
        root: Папка, где лежат исходные файлы кандидата: Incoming или бэкап.

    Returns:
        Байты JPEG.

    Raises:
        CoverError: Cover Art Archive не отдал картинку или она не открывается.
        AudioReadError: Трек с картинкой в тегах не читается.
        OSError: Файла с картинкой нет.
    """
    data = _original(cover, root)
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format == "JPEG":
                return data
            out = io.BytesIO()
            image.convert("RGB").save(out, "JPEG", quality=JPEG_QUALITY)
    except OSError as e:
        name = cover.path or "Cover Art Archive"
        raise CoverError(f"Обложка «{name}» не открывается как картинка — выберите другую.") from e
    return out.getvalue()


def embedded_copy(jpeg: bytes) -> bytes:
    """Копия обложки для записи в теги треков: JPEG не больше 1000 px по длинной стороне.

    Картинку, которая и так не больше, не трогают: каждое сжатие портит её.

    Args:
        jpeg: Обложка из `cover_jpeg`.

    Returns:
        Байты JPEG.

    Raises:
        CoverError: Картинку не удалось уменьшить.
    """
    try:
        with Image.open(io.BytesIO(jpeg)) as image:
            if max(image.size) <= EMBED_SIDE:
                return jpeg
            image.thumbnail((EMBED_SIDE, EMBED_SIDE))
            out = io.BytesIO()
            image.convert("RGB").save(out, "JPEG", quality=JPEG_QUALITY)
    except OSError as e:
        raise CoverError(f"Не удалось уменьшить обложку для записи в файлы: {e}") from e
    return out.getvalue()


def _original(cover: CandidateCover, root: Path) -> bytes:
    """Картинка как она есть: в файле, в тегах трека или в архиве."""
    if cover.source == CoverSource.COVERARTARCHIVE:
        try:
            return download(cover.url)
        except CoverArtError as e:
            raise CoverError(f"{e} Выберите другую обложку или подтвердите позже.") from e
    if cover.source == CoverSource.EMBEDDED:
        # Если картинки в файле уже нет, дальше она просто не откроется.
        return read_picture(root / cover.path) or b""
    return (root / cover.path).read_bytes()


def _mark(candidate: Candidate) -> str:
    """Отмечает обложку: выбор человека, а без него — по правилам.

    Returns:
        Выбор человека, которого среди вариантов больше нет (он сброшен), иначе пусто.
    """
    covers = list(candidate.covers.all())
    choice = candidate.cover_choice
    chosen = next((cover for cover in covers if cover.key == choice), None)
    lost = choice if choice not in ("", NO_COVER) and chosen is None else ""
    if lost:
        candidate.cover_choice = ""
    marked = None if choice == NO_COVER else chosen or _auto(covers, candidate.path)
    candidate.covers.update(is_selected=False)
    if marked is not None:
        CandidateCover.objects.filter(pk=marked.pk).update(is_selected=True)
    return lost


def _auto(covers: list[CandidateCover], album_path: str) -> CandidateCover | None:
    """Обложка по правилам, когда человек ничего не выбрал."""
    archive = next((c for c in covers if c.source == CoverSource.COVERARTARCHIVE), None)
    local = _best_local(covers, album_path)
    if local is not None and (archive is None or _longest_side(local) >= MIN_SIDE):
        return local
    return archive


def _best_local(covers: list[CandidateCover], album_path: str) -> CandidateCover | None:
    root = PurePosixPath(album_path)
    images = [
        c for c in covers if c.source == CoverSource.FOLDER and PurePosixPath(c.path).parent == root
    ]
    for name in FRONT_NAMES:
        for image in images:
            if PurePosixPath(image.path).stem.casefold() == name:
                return image
    pool = images or [c for c in covers if c.source == CoverSource.EMBEDDED]
    return max(pool, key=_area, default=None)


def _area(cover: CandidateCover) -> int:
    return (cover.width or 0) * (cover.height or 0)


def _longest_side(cover: CandidateCover) -> int:
    return max(cover.width or 0, cover.height or 0)


def _size(source: Path | BinaryIO) -> tuple[int, int] | None:
    """Ширина и высота картинки по заголовку; None, если это не картинка."""
    try:
        with Image.open(source) as image:
            return image.size
    except OSError:
        return None
