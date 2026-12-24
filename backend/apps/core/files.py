"""Операции с файлами и папками, общие для всего сервиса.

Перенос между папками, свободные и безопасные имена, проверка места на диске.
Коллекция лежит на NAS и открыта по SMB, поэтому в именах не должно быть
символов, которых не примет Windows.
"""

import errno
import re
import shutil
import unicodedata
from pathlib import Path

SKIPPED_DIRS = frozenset({"@eadir", "#recycle", "#snapshot"})
SKIPPED_FILES = frozenset({"thumbs.db", "desktop.ini"})

# Символы, которые нельзя в имени на SMB-шаре, и управляющие символы.
_UNSAFE_CHARS = re.compile(r'[/\\:*?"<>|\x00-\x1f\x7f-\x9f]')
# Расширение, которое нужно сохранить при обрезке: `.flac`, `.jpg`. Точка внутри
# названия («Dr. Dre») расширением не считается — после неё идёт пробел.
_EXTENSION = re.compile(r"\.[^.\s]{1,10}$")
_RESERVE_PERCENT = 10
_GIB = 1024**3


class NotEnoughSpaceError(OSError):
    """На диске не хватает места для переноса."""


def is_service_name(name: str) -> bool:
    """Служебный файл или папка — DSM, скрытое, Thumbs.db: такое не читается."""
    lowered = name.lower()
    return name.startswith(".") or lowered in SKIPPED_DIRS or lowered in SKIPPED_FILES


def move(source: Path, destination: Path) -> None:
    """Переименование; копирование — только если назначение на другом томе.

    `shutil.move` копирует при любой неудаче переименования — и при «нет прав»
    тоже: файлы уезжают на новое место, а удалить исходные он уже не может.
    Получается полуперенос, поэтому копирование разрешено только для другого тома.

    Копия сверяется с оригиналом по числу файлов и общему размеру, и только
    после этого оригинал удаляется: сбой на полпути не должен стоить файлов.

    Args:
        source: Файл или папка, которые переносятся.
        destination: Новый путь, ещё не занятый; родительская папка уже должна быть.

    Raises:
        FileExistsError: Назначение уже занято — ничего не тронуто.
        OSError: Переименование не удалось не из-за другого тома, копирование
            оборвалось или копия не совпала с оригиналом. Оригинал при этом
            остаётся на месте, недоделанная копия убирается.
    """
    # `rename` без предупреждения заменяет файл и пустую папку, а недоделанную копию
    # пришлось бы удалять вместе с чужими файлами. Поэтому занятое назначение не изменяется.
    if destination.exists():
        raise FileExistsError(errno.EEXIST, "Назначение уже занято", str(destination))
    try:
        source.rename(destination)
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
        _copy_and_remove(source, destination)


def _copy_and_remove(source: Path, destination: Path) -> None:
    try:
        if source.is_dir():
            shutil.copytree(source, destination)
        else:
            shutil.copy2(source, destination)
        _verify_copy(source, destination)
    except OSError:
        _remove(destination)
        raise
    _remove(source)


def _verify_copy(source: Path, copy: Path) -> None:
    expected, actual = _measure(source), _measure(copy)
    if expected != actual:
        raise OSError(
            f"Копия «{copy.name}» не совпадает с оригиналом: файлов {actual[0]} из "
            f"{expected[0]}, байт {actual[1]} из {expected[1]}. Оригинал оставлен на месте."
        )


def _remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def _measure(path: Path) -> tuple[int, int]:
    """Сколько в файле или дереве папок файлов и сколько в них байт."""
    files = [path] if path.is_file() else [p for p in path.rglob("*") if p.is_file()]
    return len(files), sum(f.stat().st_size for f in files)


def tree_size(path: Path) -> int:
    """Размер файла или всех файлов в дереве папок, в байтах."""
    return _measure(path)[1]


def free_name(path: Path, stamp: str) -> Path:
    """Свободное имя: занято — к имени добавляются дата и время.

    Метка дописывается к имени целиком, поэтому подходит для папок: у файла она
    оказалась бы после расширения.

    Args:
        path: Желаемый путь.
        stamp: Метка вида `2026-12-18 10-00-00`; ставится в скобках после имени.

    Returns:
        Сам `path`, если он свободен, иначе путь с меткой и, если и такой занят, с номером.
    """
    if not path.exists():
        return path
    stamped = path if path.name.endswith(f"({stamp})") else path.with_name(f"{path.name} ({stamp})")
    # Два переноса в одну секунду маловероятны, но имя должно быть свободным и в этом случае.
    candidate, number = stamped, 2
    while candidate.exists():
        candidate = stamped.with_name(f"{stamped.name} {number}")
        number += 1
    return candidate


def remove_empty_parents(path: Path, root: Path) -> None:
    """Удаляет папки выше `path`, где остались только служебные файлы DSM и скрытые.

    Поднимается вверх, пока не встретит папку с чем-то ещё; сам `root` не трогает.

    Args:
        path: Файл или папка, которых уже нет на месте.
        root: Папка, выше которой подниматься нельзя.
    """
    parent = path.parent
    while parent != root and parent.is_relative_to(root):
        if any(not is_service_name(entry.name) for entry in parent.iterdir()):
            return
        shutil.rmtree(parent)
        parent = parent.parent


def safe_name(name: str, *, max_bytes: int = 255) -> str:
    """Делает из строки имя файла или папки, годное для коллекции.

    Запрещённые на SMB символы и управляющие заменяются на `_` — как в уже
    существующей коллекции («Chopin_ Complete Edition»). Пробелы и точки по краям
    убираются: Windows не откроет имя с точкой или пробелом на конце, а точка в начале
    прячет файл. Слишком длинное имя укорачивается, расширение остаётся.

    Args:
        name: Исходное имя — один компонент пути, без папок.
        max_bytes: Предельная длина имени в байтах UTF-8; на ext4 и Btrfs это 255.

    Returns:
        Имя в нормализованном виде NFC; `_`, если от исходного ничего не осталось.
    """
    cleaned = replace_unsafe(name).strip(" .")
    if len(cleaned.encode()) > max_bytes:
        cleaned = _truncate(cleaned, max_bytes)
    return cleaned or "_"


def replace_unsafe(text: str) -> str:
    """Заменяет запрещённые символы на `_`, остальное не трогает.

    Нужна, когда текст — лишь часть имени, например название альбома внутри имени
    папки: точка или пробел на краю такого текста безвредны, а `safe_name` их бы отрезал.

    Args:
        text: Любой текст; косые черты внутри него тоже заменяются, подпапок не возникает.

    Returns:
        Текст в нормализованном виде NFC.
    """
    return _UNSAFE_CHARS.sub("_", unicodedata.normalize("NFC", text))


def _truncate(name: str, max_bytes: int) -> str:
    match = _EXTENSION.search(name)
    extension = match.group() if match else ""
    stem = name.removesuffix(extension).encode()
    room = max(max_bytes - len(extension.encode()), 0)
    # Обрезка по байтам может разрезать букву пополам — недописанный хвост отбрасывается.
    return stem[:room].decode(errors="ignore").rstrip(" .") + extension


def check_free_space(path: Path, needed: int) -> None:
    """Проверяет, что на томе с `path` хватит места: нужное плюс запас в 10 %.

    Запас нужен, потому что размер файлов — не то же, что занятое ими место,
    а заполненный под завязку том NAS перестаёт нормально работать.

    Args:
        path: Куда будут писать; может ещё не существовать — смотрится ближайшая
            существующая родительская папка.
        needed: Сколько байт нужно записать.

    Raises:
        NotEnoughSpaceError: Места меньше, чем нужно с запасом.
    """
    existing = next(p for p in (path, *path.parents) if p.exists())
    free = shutil.disk_usage(existing).free
    required = needed + needed * _RESERVE_PERCENT // 100
    if free < required:
        raise NotEnoughSpaceError(
            f"Не хватает места: нужно {_gb(required)} ГБ с запасом {_RESERVE_PERCENT} %, "
            f"свободно {_gb(free)} ГБ."
        )


def _gb(size: int) -> str:
    return f"{size / _GIB:.1f}".replace(".", ",")
