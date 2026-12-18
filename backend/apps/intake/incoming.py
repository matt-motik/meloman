"""Обход папки Incoming: какие папки становятся кандидатами.

Здесь только файловая система — база и журнал в `scanner.py`. Правила:

- папка альбома — та, где аудио лежит прямо в ней или в подпапках дисков
  (`CD1`, `Disc 2`, `Диск 1`); подпапки без аудио (сканы, обложки) — часть альбома;
- соседние папки `… CD1`, `… CD2` в одной родительской — один альбом;
- папка без аудио, но с подпапками, где оно есть, — контейнер (дискография),
  каждая найденная внутри папка альбома — отдельный кандидат;
- аудио прямо в корне Incoming — кандидат-ошибка «треки без папки»;
- служебные папки DSM, скрытые файлы и символические ссылки не читаются.
"""

import hashlib
import logging
import os
import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from apps.intake.issues import Issue, IssueCode, error, warning

logger = logging.getLogger(__name__)

AUDIO_EXTENSIONS = frozenset(
    {".flac", ".m4a", ".mp3", ".ogg", ".opus", ".wav", ".aif", ".aiff", ".ape", ".wv"}
    | {".dsf", ".dff"}
)
UNSUPPORTED_AUDIO_EXTENSIONS = frozenset(
    {".wma", ".mpc", ".tta", ".tak", ".ofr", ".shn", ".mka", ".ac3", ".dts"}
)
ARCHIVE_EXTENSIONS = frozenset({".zip", ".rar", ".7z"})
# Недокачанные файлы торрент-клиентов и браузеров: папка ещё пишется.
PARTIAL_EXTENSIONS = frozenset({".part", ".!qb", ".!ut", ".crdownload"})
SKIPPED_DIRS = frozenset({"@eadir", "#recycle", "#snapshot"})
SKIPPED_FILES = frozenset({"thumbs.db", "desktop.ini"})

_DISC = r"[(\[]?(?:cd|disc|disk|диск)[\s._-]*(?P<number>\d{1,2})[)\]]?"
DISC_FOLDER_RE = re.compile(rf"^{_DISC}$", re.IGNORECASE)
DISC_SIBLING_RE = re.compile(rf"^(?P<base>.*?\S)[\s._-]*{_DISC}$", re.IGNORECASE)


@dataclass(frozen=True)
class FileStat:
    """Файл в Incoming: путь относительно Incoming и то, что входит в отпечаток."""

    path: str
    size: int
    mtime_ns: int
    changed_at: float


@dataclass
class AlbumFolder:
    """Найденная папка альбома — будущий кандидат.

    Attributes:
        path: Папка относительно Incoming; у склеенных дисков — папка первого диска.
        folders: Все папки альбома: сама папка и папки дисков.
        discs: Номер диска по его папке; пусто, если дисков-папок нет.
        audio: Поддерживаемые аудиофайлы.
        files: Все файлы альбома — по ним считаются отпечаток и время изменения.
        issues: Ошибки и предупреждения, найденные при обходе.
        has_partial: Есть недокачанные файлы.
    """

    path: str
    folders: list[str]
    discs: dict[str, int] = field(default_factory=dict)
    audio: list[str] = field(default_factory=list)
    files: list[FileStat] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    has_partial: bool = False

    @property
    def source(self) -> str:
        """Верхняя папка в Incoming — по ней группируются альбомы одной дискографии."""
        return PurePosixPath(self.path).parts[0] if self.path else ""

    @property
    def fingerprint(self) -> str:
        """Хеш списка файлов с размерами и временем изменения."""
        lines = sorted(f"{f.path}\t{f.size}\t{f.mtime_ns}" for f in self.files)
        return hashlib.sha256("\n".join(lines).encode()).hexdigest()

    @property
    def changed_at(self) -> float:
        """Когда в альбоме последний раз что-то менялось (время Unix)."""
        return max((f.changed_at for f in self.files), default=0.0)


@dataclass
class WalkProblem:
    """Папка или файл, которые не удалось прочитать."""

    path: str
    message: str


@dataclass
class _Dir:
    path: str
    name: str
    files: list[FileStat]
    dirs: list[_Dir]

    def direct_audio(self) -> list[FileStat]:
        return [f for f in self.files if _is_audio(f.path)]

    def has_audio(self) -> bool:
        return bool(self.direct_audio()) or any(d.has_audio() for d in self.dirs)

    def all_files(self) -> Iterator[FileStat]:
        yield from self.files
        for d in self.dirs:
            yield from d.all_files()


def walk(root: Path) -> tuple[list[AlbumFolder], list[WalkProblem]]:
    """Находит в Incoming папки альбомов.

    Args:
        root: Папка Incoming.

    Returns:
        Папки альбомов по алфавиту и то, что прочитать не удалось.
    """
    problems: list[WalkProblem] = []
    tree = _read_dir(root, "", problems)
    albums: list[AlbumFolder] = []
    if tree.direct_audio():
        albums.append(_loose_tracks(tree))
    for child in tree.dirs:
        _collect(child, albums)
    return sorted(_glue_sibling_discs(albums), key=lambda a: a.path), problems


def find_album(root: Path, path: str) -> AlbumFolder | None:
    """Находит заново одну папку альбома — для разбора кандидата.

    Читается не вся Incoming, а только родительская папка кандидата: этого
    хватает, чтобы собрать и соседние папки дисков.

    Args:
        root: Папка Incoming.
        path: Путь кандидата относительно Incoming.

    Returns:
        Папка альбома или None, если её больше нет.
    """
    parent = PurePosixPath(path).parent.as_posix() if path else "."
    if parent == ".":
        albums, _ = walk(root)
    else:
        albums = []
        _collect(_read_dir(root / parent, parent, []), albums)
        albums = _glue_sibling_discs(albums)
    return next((album for album in albums if album.path == path), None)


def _read_dir(path: Path, rel: str, problems: list[WalkProblem]) -> _Dir:
    files: list[FileStat] = []
    dirs: list[_Dir] = []
    try:
        entries = sorted(os.scandir(path), key=lambda e: e.name)
    except OSError as e:
        problems.append(WalkProblem(rel, f"Не удалось прочитать папку: {e.strerror}"))
        entries = []
    for entry in entries:
        child = f"{rel}/{entry.name}" if rel else entry.name
        if is_service_name(entry.name):
            continue
        if not _is_utf8(entry.name):
            problems.append(WalkProblem(_printable(child), "Имя не в UTF-8 — переименуйте"))
            continue
        try:
            if entry.is_dir(follow_symlinks=False):
                dirs.append(_read_dir(Path(entry.path), child, problems))
            elif entry.is_file(follow_symlinks=False):
                st = entry.stat(follow_symlinks=False)
                # ctime меняется и тогда, когда копирование сохраняет старое mtime.
                changed_at = max(st.st_mtime, st.st_ctime)
                files.append(FileStat(child, st.st_size, st.st_mtime_ns, changed_at))
        except OSError as e:
            problems.append(WalkProblem(child, f"Не удалось прочитать: {e.strerror}"))
    return _Dir(rel, PurePosixPath(rel).name, files, dirs)


def _collect(d: _Dir, albums: list[AlbumFolder]) -> None:
    discs: list[_Dir] = []
    others: list[_Dir] = []
    for s in d.dirs:
        (discs if DISC_FOLDER_RE.match(s.name) and s.direct_audio() else others).append(s)
    if d.direct_audio() or discs:
        # Подпапки без аудио (сканы, обложки) входят в альбом, с аудио — свои альбомы.
        extras = [s for s in others if not s.has_audio()]
        albums.append(_album(d, discs, extras))
        nested = [s for s in others if s.has_audio()]
    else:
        nested = d.dirs
    for s in nested:
        _collect(s, albums)


def _album(d: _Dir, discs: list[_Dir], extras: list[_Dir]) -> AlbumFolder:
    files = list(d.files)
    for s in [*discs, *extras]:
        files.extend(s.all_files())
    disc_numbers = {s.path: _disc_number(DISC_FOLDER_RE, s.name) for s in discs}
    return _finish(AlbumFolder(d.path, [d.path, *disc_numbers], disc_numbers, files=files))


def _loose_tracks(root: _Dir) -> AlbumFolder:
    album = _finish(AlbumFolder("", [""], files=list(root.files)))
    album.issues.insert(
        0,
        error(
            IssueCode.LOOSE_TRACKS,
            "Треки лежат прямо в Incoming — разложите их по папкам альбомов.",
        ),
    )
    return album


def _finish(album: AlbumFolder) -> AlbumFolder:
    """Раскладывает файлы альбома: аудио, неподдерживаемое, архивы, недокачанное."""
    album.audio = sorted(f.path for f in album.files if _suffix(f.path) in AUDIO_EXTENSIONS)
    album.has_partial = any(_suffix(f.path) in PARTIAL_EXTENSIONS for f in album.files)
    unsupported = sorted(
        {_suffix(f.path) for f in album.files if _suffix(f.path) in UNSUPPORTED_AUDIO_EXTENSIONS}
    )
    if unsupported and not album.audio:
        formats = ", ".join(ext[1:].upper() for ext in unsupported)
        album.issues.append(
            error(
                IssueCode.UNSUPPORTED_FORMAT,
                f"Формат {formats} не поддерживается — сконвертируйте, например, во FLAC.",
                album.path,
            )
        )
    elif unsupported:
        formats = ", ".join(ext[1:].upper() for ext in unsupported)
        album.issues.append(
            warning(
                IssueCode.UNSUPPORTED_FILES,
                f"Файлы {formats} не поддерживаются и в альбом не войдут.",
                album.path,
            )
        )
    for f in album.files:
        if _suffix(f.path) in ARCHIVE_EXTENSIONS:
            album.issues.append(
                warning(IssueCode.ARCHIVE, "Архив не распаковывается автоматически.", f.path)
            )
    return album


def _glue_sibling_discs(albums: list[AlbumFolder]) -> list[AlbumFolder]:
    """Склеивает соседние папки `… CD1`, `… CD2` в один альбом."""
    groups: dict[tuple[str, str], list[tuple[int, AlbumFolder]]] = defaultdict(list)
    result: list[AlbumFolder] = []
    for album in albums:
        name = PurePosixPath(album.path)
        match = DISC_SIBLING_RE.match(name.name) if album.path and not album.discs else None
        if match:
            key = (str(name.parent), match["base"].casefold())
            groups[key].append((int(match["number"]), album))
        else:
            result.append(album)
    for parts in groups.values():
        parts.sort(key=lambda part: (part[0], part[1].path))
        if len(parts) == 1:
            album = parts[0][1]
            album.issues.append(
                warning(
                    IssueCode.SINGLE_DISC,
                    "Похоже на часть многодискового альбома, других дисков рядом нет.",
                    album.path,
                )
            )
            result.append(album)
        else:
            result.append(_merge(parts))
    return result


def _merge(parts: list[tuple[int, AlbumFolder]]) -> AlbumFolder:
    first = parts[0][1]
    merged = AlbumFolder(
        first.path,
        [album.path for _, album in parts],
        {album.path: number for number, album in parts},
        files=[f for _, album in parts for f in album.files],
    )
    return _finish(merged)


def _disc_number(pattern: re.Pattern[str], name: str) -> int:
    match = pattern.match(name)
    return int(match["number"]) if match else 1


def is_service_name(name: str) -> bool:
    """Служебный файл или папка — DSM, скрытое, Thumbs.db: такое не читается."""
    lowered = name.lower()
    return name.startswith(".") or lowered in SKIPPED_DIRS or lowered in SKIPPED_FILES


def _suffix(path: str) -> str:
    return PurePosixPath(path).suffix.lower()


def _is_audio(path: str) -> bool:
    suffix = _suffix(path)
    return suffix in AUDIO_EXTENSIONS or suffix in UNSUPPORTED_AUDIO_EXTENSIONS


def _is_utf8(name: str) -> bool:
    # Имена не в UTF-8 Python отдаёт с «суррогатами», в базу такие не записать.
    try:
        name.encode()
    except UnicodeEncodeError:
        return False
    return True


def _printable(path: str) -> str:
    return path.encode(errors="surrogateescape").decode(errors="replace")
