"""Ошибки и предупреждения разбора — то, что лежит в `Candidate.parse_errors`.

Каждая запись — словарь с уровнем, кодом, сообщением для человека и путём файла
или папки. По коду фронтенд подбирает подсказку, сообщение показывается как есть.
"""

from enum import StrEnum
from typing import TypedDict


class IssueLevel(StrEnum):
    """Ошибка не даёт разобрать кандидата, предупреждение — нет."""

    ERROR = "error"
    WARNING = "warning"


class IssueCode(StrEnum):
    """Коды ошибок и предупреждений разбора."""

    LOOSE_TRACKS = "loose_tracks"
    UNSUPPORTED_FORMAT = "unsupported_format"
    UNSUPPORTED_FILES = "unsupported_files"
    ARCHIVE = "archive"
    SINGLE_DISC = "single_disc"
    FOLDER_CHANGED = "folder_changed"
    FOLDER_MISSING = "folder_missing"
    UNREADABLE_FILE = "unreadable_file"
    NO_AUDIO = "no_audio"
    CUE_ERROR = "cue_error"
    CUE_IGNORED = "cue_ignored"
    ENCODING_FIXED = "encoding_fixed"
    MIXED_ALBUMS = "mixed_albums"
    MIXED_QUALITY = "mixed_quality"
    QUALITY_MISMATCH = "quality_mismatch"
    AMBIGUOUS_ARTIST = "ambiguous_artist"
    MUSICBRAINZ_UNAVAILABLE = "musicbrainz_unavailable"
    CATALOG_NUMBER_MISMATCH = "catalog_number_mismatch"
    ANALYSIS_FAILED = "analysis_failed"
    ANALYSIS_INTERRUPTED = "analysis_interrupted"


class Issue(TypedDict):
    """Одна ошибка или предупреждение разбора."""

    level: str
    code: str
    message: str
    path: str


def error(code: IssueCode, message: str, path: str = "") -> Issue:
    """Ошибка: кандидат не разбирается, пока её не устранят."""
    return Issue(level=IssueLevel.ERROR, code=code, message=message, path=path)


def warning(code: IssueCode, message: str, path: str = "") -> Issue:
    """Предупреждение: разбор продолжается, но принимающему стоит посмотреть."""
    return Issue(level=IssueLevel.WARNING, code=code, message=message, path=path)


def has_errors(issues: list[Issue]) -> bool:
    """Есть ли среди записей хоть одна ошибка."""
    return any(issue["level"] == IssueLevel.ERROR for issue in issues)
