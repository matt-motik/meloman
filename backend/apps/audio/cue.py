"""Разбор CUE: альбом одним файлом (или несколькими) и время начала каждого трека.

Формат простой, поэтому разбор свой. Читаем только то, что нужно приёмке:
`PERFORMER`, `TITLE`, `REM DATE`, `REM GENRE`, `REM DISCNUMBER`, `CATALOG`,
`FILE`, `TRACK nn AUDIO` и `INDEX`. Остальное (`FLAGS`, `ISRC`, `REM COMMENT`,
мусорные строки) пропускается — скачанные CUE редко бывают чистыми.

Время в CUE — `мм:сс:кк`, где кк — кадры компакт-диска, 75 в секунде.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from apps.audio.encoding import decode_bytes

FRAMES_PER_SECOND = 75

_COMMAND = re.compile(r"^\s*(?P<command>[A-Za-z]+)\s*(?P<rest>.*?)\s*$")
_FILE = re.compile(r'^(?:"(?P<quoted>[^"]*)"|(?P<plain>.+?))(?:\s+(?P<type>[A-Za-z0-9]+))?$')
_TRACK = re.compile(r"^(?P<number>\d{1,2})\s+(?P<type>\S+)$")
_INDEX = re.compile(r"^(?P<number>\d{1,2})\s+(?P<min>\d{1,3}):(?P<sec>\d{2}):(?P<frame>\d{2})$")
_REM = re.compile(r"^(?P<name>[A-Za-z]+)\s+(?P<value>.*)$")


class CueError(ValueError):
    """CUE нельзя использовать: он испорчен или не сходится с файлами."""


@dataclass
class CueTrack:
    """Трек из CUE.

    Attributes:
        number: Номер трека.
        title: Название.
        performer: Исполнитель трека, если указан.
        start_ms: Начало трека (`INDEX 01`), мс от начала файла.
        pregap_ms: Начало паузы перед треком (`INDEX 00`), если есть.
    """

    number: int
    title: str = ""
    performer: str = ""
    start_ms: int | None = None
    pregap_ms: int | None = None


@dataclass
class CueFile:
    """Аудиофайл из строки `FILE` и треки внутри него."""

    name: str
    tracks: list[CueTrack] = field(default_factory=list)


@dataclass
class CueSheet:
    """Разобранный CUE."""

    performer: str = ""
    title: str = ""
    date: str = ""
    genre: str = ""
    disc_number: int | None = None
    catalog: str = ""
    files: list[CueFile] = field(default_factory=list)

    @property
    def tracks(self) -> list[CueTrack]:
        """Все треки по порядку, из всех файлов."""
        return [track for cue_file in self.files for track in cue_file.tracks]


@dataclass
class CueMatch:
    """Какой файл папки стоит за каждой строкой `FILE`.

    Attributes:
        files: Имя из `FILE` → имя аудиофайла в папке.
        missing: Имена из `FILE`, которым файла не нашлось.
    """

    files: dict[str, str] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)


@dataclass
class ChosenCue:
    """CUE, по которому режется альбом."""

    name: str
    sheet: CueSheet
    match: CueMatch
    encoding: str


@dataclass
class CueChoice:
    """Что получилось из всех CUE одной папки.

    Attributes:
        chosen: CUE, которые подходят к аудиофайлам; у каждого свои файлы.
        warnings: Почему остальные CUE не используются.
        errors: CUE подходит, но использовать его нельзя (не хватает файлов).
    """

    chosen: list[ChosenCue] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass
class TrackSpan:
    """Трек образа: в каком файле и с какой по какую миллисекунду."""

    audio: str
    number: int
    title: str
    performer: str
    start_ms: int
    end_ms: int


def parse_cue(text: str) -> CueSheet:
    """Разбирает текст CUE.

    Args:
        text: Содержимое CUE, уже раскодированное.

    Returns:
        Альбомные поля, файлы и треки.

    Raises:
        CueError: В CUE нет треков или в важной строке ошибка.
    """
    sheet = CueSheet()
    current_file: CueFile | None = None
    track: CueTrack | None = None
    # Дорожка с данными (MODE1 на CD Extra) — не аудио, её строки пропускаем.
    in_data_track = False

    for line_number, line in enumerate(text.lstrip("﻿").splitlines(), 1):
        match = _COMMAND.match(line)
        if not match:
            continue
        command = match["command"].upper()
        rest = match["rest"]

        if command == "FILE":
            file_match = _FILE.match(rest)
            if not file_match:
                raise CueError(f"Строка {line_number}: у FILE нет имени файла.")
            current_file = CueFile(file_match["quoted"] or file_match["plain"] or "")
            sheet.files.append(current_file)
            track = None
        elif command == "TRACK":
            track_match = _TRACK.match(rest)
            if not track_match:
                raise CueError(f"Строка {line_number}: не разобран номер трека «{rest}».")
            if current_file is None:
                raise CueError(f"Строка {line_number}: TRACK раньше, чем FILE.")
            in_data_track = track_match["type"].upper() != "AUDIO"
            if in_data_track:
                track = None
                continue
            track = CueTrack(int(track_match["number"]))
            current_file.tracks.append(track)
        elif command == "INDEX":
            if in_data_track:
                continue
            _apply_index(track, rest, line_number)
        elif command in ("TITLE", "PERFORMER"):
            value = _unquote(rest)
            target = track if track is not None else sheet
            setattr(target, command.lower(), value)
        elif command == "CATALOG" and track is None:
            sheet.catalog = _unquote(rest)
        elif command == "REM" and track is None:
            _apply_rem(sheet, rest)

    if not sheet.tracks:
        raise CueError("В CUE нет ни одного аудиотрека.")
    return sheet


def read_cue(path: Path) -> tuple[CueSheet, str]:
    """Читает CUE с диска в любой из привычных кодировок.

    Args:
        path: Путь к файлу CUE.

    Returns:
        Разобранный CUE и кодировка, в которой он оказался.

    Raises:
        CueError: Файл не прочитать или не разобрать.
    """
    try:
        data = path.read_bytes()
    except OSError as e:
        raise CueError(f"Не удалось прочитать «{path.name}»: {e.strerror}") from e
    text, encoding = decode_bytes(data)
    return parse_cue(text), encoding


def match_files(sheet: CueSheet, audio_names: list[str]) -> CueMatch:
    """Находит в папке файлы, на которые ссылаются строки `FILE`.

    В CUE часто стоит `album.wav`, а рядом лежит `album.flac` или `Album.ape`:
    файлы сжали после того, как CUE был записан. Поэтому имена сравниваются
    без учёта регистра и расширения. Если в CUE один файл, а в папке ровно
    один аудиофайл, они считаются парой при любых именах.

    Args:
        sheet: Разобранный CUE.
        audio_names: Имена аудиофайлов в той же папке.

    Returns:
        Найденные пары и имена, которым файла не нашлось.
    """
    result = CueMatch()
    if len(sheet.files) == 1 and len(audio_names) == 1:
        result.files[sheet.files[0].name] = audio_names[0]
        return result
    by_name = {name.casefold(): name for name in audio_names}
    by_stem = {_stem(name): name for name in audio_names}
    for cue_file in sheet.files:
        found = by_name.get(cue_file.name.casefold()) or by_stem.get(_stem(cue_file.name))
        if found:
            result.files[cue_file.name] = found
        else:
            result.missing.append(cue_file.name)
    return result


def choose_cue(cue_paths: list[Path], audio_names: list[str]) -> CueChoice:
    """Выбирает из CUE папки те, по которым можно резать альбом.

    Бывает, что CUE несколько: по одному на диск, копии в разных кодировках,
    устаревший `.cue~` от уже нарезанного образа. Берутся CUE, которые
    разобрались и нашли все свои файлы. Из копий, указывающих на одни и те же
    файлы, остаётся одна — та, что раскодировалась без потерь.

    Args:
        cue_paths: Файлы CUE в папке.
        audio_names: Имена аудиофайлов в той же папке.

    Returns:
        Выбранные CUE, предупреждения и ошибки.
    """
    choice = CueChoice()
    candidates: list[ChosenCue] = []
    for path in sorted(cue_paths):
        try:
            sheet, encoding = read_cue(path)
        except CueError as e:
            choice.warnings.append(f"CUE «{path.name}» не используется: {e}")
            continue
        match = match_files(sheet, audio_names)
        if not match.files:
            missing = ", ".join(f"«{name}»" for name in match.missing)
            choice.warnings.append(
                f"CUE «{path.name}» ссылается на {missing}, такого файла в папке нет — "
                "CUE не используется."
            )
        elif match.missing:
            missing = ", ".join(f"«{name}»" for name in match.missing)
            choice.errors.append(f"Для CUE «{path.name}» не хватает файлов: {missing}.")
        else:
            candidates.append(ChosenCue(path.name, sheet, match, encoding))

    seen: dict[frozenset[str], ChosenCue] = {}
    for cue in sorted(candidates, key=_damage):
        targets = frozenset(cue.match.files.values())
        if targets in seen:
            choice.warnings.append(
                f"CUE «{cue.name}» повторяет «{seen[targets].name}» и не используется."
            )
            continue
        seen[targets] = cue
        choice.chosen.append(cue)
    choice.chosen.sort(key=lambda cue: cue.name)
    return choice


def track_spans(sheet: CueSheet, match: CueMatch, durations: dict[str, int]) -> list[TrackSpan]:
    """Границы треков: трек длится до начала следующего в том же файле.

    Пауза перед треком (`INDEX 00`) остаётся в конце предыдущего, как при
    обычной нарезке образа, — так ничего из записи не теряется.

    Args:
        sheet: Разобранный CUE.
        match: Сопоставление строк `FILE` с файлами папки.
        durations: Длительность каждого аудиофайла в миллисекундах.

    Returns:
        Треки по порядку с файлом и границами.

    Raises:
        CueError: Номера не по порядку, у трека нет начала или оно за концом файла.
    """
    spans: list[TrackSpan] = []
    previous_number = 0
    for cue_file in sheet.files:
        audio = match.files.get(cue_file.name)
        if audio is None:
            raise CueError(f"Для «{cue_file.name}» нет аудиофайла.")
        length = durations.get(audio)
        if length is None:
            raise CueError(f"Неизвестна длительность «{audio}».")
        starts: list[int] = []
        for track in cue_file.tracks:
            if track.number <= previous_number:
                raise CueError(f"Трек {track.number:02} идёт не по порядку.")
            previous_number = track.number
            if track.start_ms is None:
                raise CueError(f"У трека {track.number:02} нет INDEX 01 — неизвестно начало.")
            if track.start_ms >= length:
                raise CueError(f"Трек {track.number:02} начинается за пределами файла «{audio}».")
            if starts and track.start_ms <= starts[-1]:
                raise CueError(f"Трек {track.number:02} начинается раньше предыдущего.")
            starts.append(track.start_ms)
        ends = [*starts[1:], length]
        spans.extend(
            TrackSpan(audio, track.number, track.title, track.performer, start, end)
            for track, start, end in zip(cue_file.tracks, starts, ends, strict=True)
        )
    return spans


def to_ms(minutes: int, seconds: int, frames: int) -> int:
    """Время CUE в миллисекундах: 03:47:51 → 227 680."""
    return round((minutes * 60 + seconds + frames / FRAMES_PER_SECOND) * 1000)


def _apply_index(track: CueTrack | None, rest: str, line_number: int) -> None:
    match = _INDEX.match(rest)
    if not match:
        raise CueError(f"Строка {line_number}: не разобрано время «{rest}».")
    if track is None:
        raise CueError(f"Строка {line_number}: INDEX вне трека.")
    seconds, frames = int(match["sec"]), int(match["frame"])
    if seconds >= 60 or frames >= FRAMES_PER_SECOND:
        raise CueError(f"Строка {line_number}: неверное время «{rest}».")
    position = to_ms(int(match["min"]), seconds, frames)
    number = int(match["number"])
    if number == 0:
        track.pregap_ms = position
    elif number == 1:
        track.start_ms = position


def _apply_rem(sheet: CueSheet, rest: str) -> None:
    match = _REM.match(rest)
    if not match:
        return
    name, value = match["name"].upper(), _unquote(match["value"])
    if name == "DATE":
        sheet.date = value
    elif name == "GENRE":
        sheet.genre = value
    elif name == "DISCNUMBER" and value.isdigit():
        sheet.disc_number = int(value)


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value.startswith('"') and value.endswith('"'):
        return value[1:-1].strip()
    return value.strip('"').strip()


def _stem(name: str) -> str:
    # Разделитель путей в CUE бывает виндовым: «CD1\album.wav».
    return PurePosixPath(name.replace("\\", "/")).stem.casefold()


def _damage(cue: ChosenCue) -> tuple[int, bool, bool, str]:
    """Чем меньше, тем лучше копия CUE.

    Лучше та, где нет «�», что не `.cue~` и что в Юникоде: там кодировка
    известна точно, а cp1251 или koi8-r угаданы по статистике.
    """
    text = " ".join([cue.sheet.performer, cue.sheet.title, *(t.title for t in cue.sheet.tracks)])
    guessed = not cue.encoding.startswith("utf")
    return text.count("�"), cue.name.endswith("~"), guessed, cue.name
