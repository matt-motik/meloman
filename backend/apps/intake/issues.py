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
    COVERART_UNAVAILABLE = "coverart_unavailable"
    COVER_MISSING = "cover_missing"
    ANALYSIS_FAILED = "analysis_failed"
    ANALYSIS_INTERRUPTED = "analysis_interrupted"
    ADDING_FAILED = "adding_failed"


# Что значит каждый код — для документации API и подсказок во фронтенде.
ISSUE_DESCRIPTIONS = {
    IssueCode.LOOSE_TRACKS: "Треки лежат прямо в Incoming, без папки альбома.",
    IssueCode.UNSUPPORTED_FORMAT: "В папке только файлы неподдерживаемого формата (WMA, MPC…).",
    IssueCode.UNSUPPORTED_FILES: (
        "Рядом с нормальными файлами лежат неподдерживаемые — в альбом не войдут."
    ),
    IssueCode.ARCHIVE: "В папке архив, он не распаковывается.",
    IssueCode.SINGLE_DISC: (
        "Папка похожа на один диск многодискового альбома, других дисков рядом нет."
    ),
    IssueCode.FOLDER_CHANGED: (
        "Содержимое папки изменилось после разбора кандидата, взятого в работу."
    ),
    IssueCode.FOLDER_MISSING: "Папки кандидата больше нет в Incoming.",
    IssueCode.UNREADABLE_FILE: "Файл повреждён или это не аудио.",
    IssueCode.NO_AUDIO: "Ни один аудиофайл не удалось прочитать.",
    IssueCode.CUE_ERROR: "CUE испорчен или в папке не хватает файлов для него.",
    IssueCode.CUE_IGNORED: "CUE не используется: устаревший, повторяет другой или не разобрался.",
    IssueCode.ENCODING_FIXED: "Теги были в старой кодировке (cp1251 и т. п.) и исправлены.",
    IssueCode.MIXED_ALBUMS: "В одной папке файлы разных альбомов.",
    IssueCode.MIXED_QUALITY: "Треки разного качества.",
    IssueCode.QUALITY_MISMATCH: "Пометка качества в имени папки не совпадает с файлами.",
    IssueCode.AMBIGUOUS_ARTIST: "В словаре несколько исполнителей с таким именем — нужен выбор.",
    IssueCode.MUSICBRAINZ_UNAVAILABLE: "MusicBrainz не ответил, варианты собраны без него.",
    IssueCode.CATALOG_NUMBER_MISMATCH: (
        "Каталожный номер указывает на издание с другим числом треков — "
        "возможно, номер взят от другого издания."
    ),
    IssueCode.COVERART_UNAVAILABLE: "Cover Art Archive не ответил, обложка издания не добавлена.",
    IssueCode.COVER_MISSING: "Выбранной обложки больше нет — отмечена другая или никакая.",
    IssueCode.ANALYSIS_FAILED: "Разбор упал с ошибкой — подробности в логе сервиса.",
    IssueCode.ANALYSIS_INTERRUPTED: "Разбор не успел закончиться и был прерван.",
    IssueCode.ADDING_FAILED: (
        "Альбом не удалось добавить в коллекцию — причина в сообщении; "
        "поправьте и подтвердите снова."
    ),
}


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
