"""Раскладка альбома по папкам коллекции по шаблону владельца.

Подстановка без значения пропадает вместе со скобками вокруг неё и пробелом перед
ними, а повисший на краю имени разделитель отбрасывается. Шаблон
`{year} - {album} ({edition}) [{quality}]` для альбома без года и издания даёт
`Help! [FLAC 16-44]`. Чистится сам шаблон, а не готовая строка: название вроде
«Help! ()» или «- Remix -» остаётся как есть.

Модуль не знает про базу и файловую систему: на входе строки и числа, на выходе пути.
"""

import string
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

from apps.core.files import replace_unsafe, safe_name

# Часть пути зависит от трека, если в ней есть хоть одна из этих подстановок.
_TRACK_FIELDS = frozenset({"disc", "track", "title"})
_SEPARATORS = " -_–—"
_BRACKETS = {"(": ")", "[": "]"}
# Подсказка, что необходимо заполнить, если часть пути получилась пустой.
_HINTS = {
    "artist": "исполнителя",
    "album": "название альбома",
    "year": "год",
    "edition": "издание",
    "quality": "качество",
    "genre": "жанр",
    "disc": "номер диска",
    "track": "номер трека",
    "title": "название трека",
}
_FORMATTER = string.Formatter()


class LayoutError(Exception):
    """Раскладку построить нельзя; сообщение — для человека."""


@dataclass(frozen=True)
class AlbumValues:
    """Значения альбома для подстановки в шаблон; пустое значение — подстановки нет."""

    artist: str = ""
    album: str = ""
    year: int | None = None
    edition: str = ""
    quality: str = ""
    genre: str = ""


@dataclass(frozen=True)
class TrackValues:
    """Трек для раскладки.

    Attributes:
        disc: Номер диска.
        number: Номер трека; None, если его нет.
        title: Название.
        extension: Расширение файла с точкой: «.flac», «.m4a».
    """

    disc: int
    number: int | None
    title: str
    extension: str


@dataclass(frozen=True)
class Layout:
    """Куда ляжет альбом.

    Attributes:
        album_folder: Папка альбома относительно коллекции.
        files: Путь каждого трека относительно коллекции, в порядке треков на входе.
    """

    album_folder: PurePosixPath
    files: list[PurePosixPath]


@dataclass(frozen=True)
class _Field:
    name: str
    spec: str
    conversion: str | None


@dataclass(frozen=True)
class _Component:
    """Одна часть пути в шаблоне.

    Attributes:
        source: Как часть записана в шаблоне.
        literals: Текст между подстановками; на один элемент больше, чем подстановок.
        fields: Подстановки по порядку.
    """

    source: str
    literals: list[str]
    fields: list[_Field]

    @property
    def per_track(self) -> bool:
        return any(field.name in _TRACK_FIELDS for field in self.fields)


def build_layout(
    template: str,
    album: AlbumValues,
    tracks: Sequence[TrackValues],
    *,
    disc_folders: bool,
    album_folder: PurePosixPath | None = None,
) -> Layout:
    """Строит пути альбома и его треков по шаблону папок.

    Папка альбома — первые части пути шаблона, в которых нет подстановок трека
    ({disc}, {track}, {title}); последняя часть — имя файла. Что между ними — подпапки
    треков, например `CD{disc}`.

    Args:
        template: Шаблон вида `{artist}/{year} - {album}/{track:02} - {title}`.
        album: Значения альбома.
        tracks: Треки.
        disc_folders: Класть диски в подпапки `CD1`, `CD2`, если в шаблоне нет {disc}.
        album_folder: Готовая папка альбома — когда альбом дополняет существующий и его
            папку по шаблону строить не нужно.

    Returns:
        Папка альбома и путь каждого трека.

    Raises:
        LayoutError: Шаблон не разбирается, в нём нет папки альбома или имени файла,
            часть пути получилась пустой или два трека легли в один файл.
    """
    *folders, name = _parse(template)
    if not name.source:
        raise LayoutError("Шаблон папок не должен заканчиваться на «/»: в конце нужно имя файла.")
    split = next((i for i, part in enumerate(folders) if part.per_track), len(folders))
    track_folders = folders[split:]
    values = _album_values(album)

    if album_folder is None:
        names = [_folder_name(part, values, "") for part in folders[:split]]
        if not any(names):
            raise LayoutError(
                "В шаблоне папок нет папки альбома: всё лежало бы прямо в коллекции. "
                "Начните шаблон, например, с {artist}/{album}/."
            )
        album_folder = PurePosixPath(*(name for name in names if name))

    has_disc = any(field.name == "disc" for part in (*folders, name) for field in part.fields)
    files: list[PurePosixPath] = []
    for track in tracks:
        label = _track_label(track)
        track_values = {**values, "disc": track.disc, "track": track.number, "title": track.title}
        parts = [_folder_name(part, track_values, label) for part in track_folders]
        if disc_folders and not has_disc:
            parts.insert(0, f"CD{track.disc}")
        # Сначала имя без расширения: от «...» ничего не остаётся, и вместе с расширением
        # получился бы скрытый файл «.flac».
        stem = safe_name(_render(name, track_values, label))
        file_name = safe_name(stem + track.extension)
        files.append(album_folder.joinpath(*(part for part in parts if part), file_name))

    _check_unique(files)
    return Layout(album_folder, files)


def _parse(template: str) -> list[_Component]:
    parts = []
    # Разделение по «/» до разбора: слэш в шаблоне делит путь, а в значении подстановки — нет.
    for source in template.split("/"):
        literals = [""]
        fields = []
        try:
            for literal, name, spec, conversion in _FORMATTER.parse(source):
                literals[-1] += literal
                if name is not None:
                    fields.append(_Field(name, spec or "", conversion))
                    literals.append("")
        except ValueError as error:
            raise LayoutError(f"Шаблон папок не разбирается: {error}.") from error
        parts.append(_Component(source, literals, fields))
    return parts


def _album_values(album: AlbumValues) -> dict[str, object]:
    return {
        "artist": album.artist,
        "album": album.album,
        "year": album.year,
        "edition": album.edition,
        "quality": album.quality,
        "genre": album.genre,
    }


def _folder_name(part: _Component, values: dict[str, object], label: str) -> str:
    """Имя папки; пустая строка, если часть пути в шаблоне пуста (двойной слэш)."""
    text = _render(part, values, label)
    return safe_name(text) if text else ""


def _render(part: _Component, values: dict[str, object], label: str) -> str:
    """Собирает часть пути из шаблона и значений.

    Raises:
        LayoutError: В части есть подстановки, и все они без значения.
    """
    texts = [_text(field, values[field.name]) for field in part.fields]
    if part.fields and not any(texts):
        raise LayoutError(_empty_message(part, label))
    pieces = [part.literals[0]]
    for i, text in enumerate(texts):
        after = part.literals[i + 1]
        if text:
            pieces += [text, after]
            continue
        before = pieces[-1]
        closing = _BRACKETS.get(before[-1:])
        if closing and after.startswith(closing):
            # Скобки вокруг пустого места уходят вместе с пробелом перед ними.
            before, after = before[:-1].removesuffix(" "), after[1:]
        pieces[-1] = _glue(before, after)
    filled = [i for i, text in enumerate(texts) if text]
    if filled and filled[0] > 0:
        pieces[0] = pieces[0].lstrip(_SEPARATORS)
    if filled and filled[-1] < len(texts) - 1:
        pieces[-1] = pieces[-1].rstrip(_SEPARATORS)
    return "".join(pieces)


def _text(field: _Field, raw: object) -> str:
    """Значение подстановки в виде, который можно вставить в имя; пустое — без значения."""
    if isinstance(raw, str):
        raw = raw.strip()
    if raw is None or raw == "":
        return ""
    text = format(_FORMATTER.convert_field(raw, field.conversion), field.spec)
    return replace_unsafe(text).strip()


def _glue(left: str, right: str) -> str:
    """Склеивает текст по обе стороны пропавшей подстановки без двойных разделителей.

    Двойной пробел схлопывается; из « - » и « - » остаётся один, а пробел
    уступает дефису.
    """
    left_run = left[len(left.rstrip(_SEPARATORS)) :]
    right_run = right[: len(right) - len(right.lstrip(_SEPARATORS))]
    if not left_run or not right_run:
        return left + right
    if left_run.strip() or not right_run.strip():
        return left + right.removeprefix(right_run)
    return left.removesuffix(left_run) + right


def _empty_message(part: _Component, label: str) -> str:
    hints = list(dict.fromkeys(_HINTS[field.name] for field in part.fields))
    ask = f"укажите {hints[0]}" if len(hints) == 1 else f"укажите хотя бы одно: {', '.join(hints)}"
    prefix = f"{label}: в" if label else "В"
    return f"{prefix} шаблоне папок часть пути «{part.source}» получается пустой — {ask}."


def _track_label(track: TrackValues) -> str:
    number = f"{track.number:02}" if track.number else "??"
    return f"Трек {track.disc}-{number}"


def _check_unique(files: list[PurePosixPath]) -> None:
    seen: dict[str, PurePosixPath] = {}
    for path in files:
        # SMB не различает регистр: «Track.flac» и «track.flac» там один файл.
        key = str(path).casefold()
        if key in seen:
            raise LayoutError(
                f"Два трека ложатся в один файл «{path}» — проверьте номера и названия треков."
            )
        seen[key] = path
