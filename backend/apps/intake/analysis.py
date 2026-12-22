"""Разбор кандидата: файлы, теги, CUE, имена и предложения по каждому полю.

Разбор ничего не решает за человека. По каждому полю он собирает варианты из
всех источников — тегов, CUE, имени папки и файла, словаря исполнителей — с
достоверностью и отмечает самый надёжный. Принимающий видит все и выбирает.

Порядок разбора:

1. Найти папку кандидата заново и прочитать аудиофайлы.
2. Определить кодировку тегов по всему альбому и исправить «кракозябры».
3. Собрать треки: по одному на файл или на трек CUE.
4. Собрать варианты полей альбома и треков, в том числе из MusicBrainz.
5. Собрать варианты обложки: картинки папки и тегов, обложка издания из Cover Art Archive.
6. Сохранить треки, предложения, обложки и итог — одной транзакцией.

Шаги 1–5 только читают: файлы, сеть и немного базы. Транзакция открывается
лишь на запись, чтобы не держать её, пока идёт чтение диска и ответы MusicBrainz.
"""

import logging
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.audio.cue import CueError, CueSheet, TrackSpan, choose_cue, track_spans
from apps.audio.encoding import detect_mojibake, fix
from apps.audio.names import (
    COUNTRIES,
    FOLDER_CONFIDENCE,
    ArtistFolderName,
    FolderName,
    QualityMarker,
    parse_artist_folder,
    parse_file_name,
    parse_folder_name,
)
from apps.audio.tags import AudioFile, AudioReadError, read_audio, split_number
from apps.audit.journal import record
from apps.audit.models import JournalAction
from apps.catalog.genres import known_genres
from apps.catalog.models import DSD_FORMATS, AudioFormat
from apps.catalog.quality import QualityItem, album_quality
from apps.core.models import ServiceSettings
from apps.intake.artists import artist_key, find_in_dictionary, style_artist, style_title
from apps.intake.collection import albums_like
from apps.intake.covers import (
    archive_cover,
    find_embedded_covers,
    find_folder_covers,
    save_covers,
)
from apps.intake.incoming import DISC_SIBLING_RE, AlbumFolder, find_album
from apps.intake.issues import Issue, IssueCode, IssueLevel, error, has_errors, warning
from apps.intake.models import (
    Candidate,
    CandidateCover,
    CandidateStatus,
    CandidateTrack,
    Proposal,
    ProposalField,
    ProposalSource,
    parse_as_is_key,
)
from apps.intake.releases import EDITION_FIELDS, look_up, look_up_chosen, release_values
from apps.integrations.coverart import CoverArtError, front_cover
from apps.integrations.musicbrainz import MusicBrainzError

logger = logging.getLogger(__name__)

DICTIONARY_CONFIDENCE = 95
CUE_CONFIDENCE = 85
TAG_CONFIDENCE = 80
# Сборник по тегам перебивает исполнителя, который просто чаще других среди треков.
COMPILATION_CONFIDENCE = TAG_CONFIDENCE + 5
VARIOUS_ARTISTS = "Various Artists"
# Так сборники подписывают в имени папки: «VA - Autour de Nina (2014)».
_VARIOUS_KEYS = frozenset({"va", "v.a.", "v/a", "various", "various artists"})
# Текст, который пришлось перекодировать, мог исправиться не до конца.
ENCODING_PENALTY = 10
AGREEMENT_BONUS = 5
MAX_CONFIDENCE = 99
# При равной достоверности отмечается более надёжный источник.
SOURCE_PRIORITY = [
    ProposalSource.USER,
    ProposalSource.DICTIONARY,
    ProposalSource.MUSICBRAINZ,
    ProposalSource.CUE,
    ProposalSource.TAG,
    ProposalSource.FOLDER,
    ProposalSource.FILENAME,
]

# После стольких неудачных разборов подряд кандидат ждёт изменения папки.
MAX_ATTEMPTS = 2
# Разбор дольше этого считается оборвавшимся вместе с воркером.
STUCK_AFTER = timedelta(minutes=10)

_YEAR = re.compile(r"(?:19|20)\d{2}")
_FORMAT_WORDS = {
    "flac": {AudioFormat.FLAC},
    "alac": {AudioFormat.ALAC},
    "aac": {AudioFormat.AAC},
    "mp3": {AudioFormat.MP3},
    "ogg": {AudioFormat.VORBIS},
    "opus": {AudioFormat.OPUS},
    "wv": {AudioFormat.WAVPACK},
    "ape": {AudioFormat.APE},
    "wav": {AudioFormat.WAV},
    "aiff": {AudioFormat.AIFF},
    "dsf": DSD_FORMATS,
    "dff": DSD_FORMATS,
    "dsd": DSD_FORMATS,
    "sacd": DSD_FORMATS,
}


@dataclass
class _File:
    """Прочитанный аудиофайл и его теги после исправления кодировки."""

    path: str
    audio: AudioFile
    tags: dict[str, list[str]] = field(default_factory=dict)
    fixed: set[str] = field(default_factory=set)

    def tag(self, key: str) -> str:
        values = self.tags.get(key)
        return values[0] if values else ""

    def raw(self, key: str) -> str:
        return self.audio.first(key)


@dataclass
class _Track:
    """Будущий трек кандидата: целый файл или трек образа с CUE."""

    file: _File
    disc: int
    number: int | None
    span: TrackSpan | None = None
    cue_guessed: bool = False


@dataclass
class _Variant:
    """Вариант значения поля от одного источника.

    `selectable=False` — вариант только предлагается, отмечать его нельзя.
    """

    field: str
    source: str
    value: str
    original: str
    confidence: int
    track: int | None = None
    selectable: bool = True


@dataclass
class _KeptRelease:
    """Издание MusicBrainz, которое выбрал человек, и список найденных до разбора."""

    id: str
    releases: list[dict[str, Any]]


@dataclass
class _Analysis:
    """Всё, что разбор узнал о кандидате, до сохранения."""

    album: AlbumFolder
    style: str
    issues: list[Issue]
    kept_release: _KeptRelease | None = None
    files: list[_File] = field(default_factory=list)
    tracks: list[_Track] = field(default_factory=list)
    sheets: list[tuple[CueSheet, bool]] = field(default_factory=list)
    variants: list[_Variant] = field(default_factory=list)
    current: dict[tuple[str, int | None], str] = field(default_factory=dict)
    known_keys: set[str] = field(default_factory=set)
    quality: str = ""
    releases: list[dict[str, Any]] = field(default_factory=list)
    release_id: str | None = None
    release_chosen: bool = False
    covers: list[CandidateCover] = field(default_factory=list)
    genres: dict[str, str] = field(default_factory=dict)
    similar_album_id: int | None = None

    def genre(self, text: str) -> str:
        """Жанр в написании, которое уже есть в коллекции: «rock» → «Rock»."""
        value = text.strip()
        return self.genres.get(value.casefold(), value)

    def add(
        self,
        field_name: str,
        source: str,
        value: str,
        confidence: int,
        *,
        track: int | None = None,
        original: str = "",
        selectable: bool = True,
    ) -> None:
        value = value.strip()
        if value:
            self.variants.append(
                _Variant(
                    field_name, source, value, original or value, confidence, track, selectable
                )
            )


def run_analysis(candidate_id: int) -> bool:
    """Разбирает кандидата, если он ждёт разбора, и пишет итог в журнал.

    Переход в «анализ» — условным обновлением: два воркера не разберут одного
    кандидата дважды. Дальше две фазы. Сбор читает файлы и ходит в MusicBrainz —
    это секунды, и транзакцию на это время не держим. Сохранение — в транзакции
    и только если кандидат всё ещё в «анализе»: если за время сбора его
    отклонили или папка изменилась, свежий итог старое решение не затрёт.
    Исключение на любой фазе не роняет задачу: кандидат получает «ошибку
    разбора» и счётчик неудач.

    Args:
        candidate_id: ID кандидата.

    Returns:
        Был ли разбор (False, если кандидат уже не в статусе «новый»).
    """
    started = Candidate.objects.filter(pk=candidate_id, status=CandidateStatus.NEW).update(
        status=CandidateStatus.ANALYZING, updated_at=timezone.now()
    )
    if not started:
        return False
    current = Candidate.objects.get(pk=candidate_id)
    try:
        analysis = _collect(current.path, _kept_release(current))
        candidate = _store(candidate_id, analysis)
    except Exception as e:
        logger.exception("Разбор кандидата %s прерван", candidate_id)
        _fail(candidate_id, interrupted=isinstance(e, SoftTimeLimitExceeded))
        return True

    if candidate is None:
        logger.info("Кандидат %s изменился во время разбора — итог не записан", candidate_id)
    elif has_errors(candidate.parse_errors):
        first = next(i for i in candidate.parse_errors if i["level"] == IssueLevel.ERROR)
        record(JournalAction.CANDIDATE_PARSE_FAILED, target=candidate, message=first["message"])
    else:
        warnings = sum(i["level"] == IssueLevel.WARNING for i in candidate.parse_errors)
        record(
            JournalAction.CANDIDATE_PARSED,
            target=candidate,
            message=f"Разобран: достоверность {candidate.confidence} %, предупреждений {warnings}.",
        )
    return True


def reset_stuck() -> None:
    """Возвращает в очередь кандидатов, чей разбор оборвался вместе с воркером.

    Если разбор обрывается раз за разом, кандидат получает ошибку и больше
    сам не разбирается — пока папка не изменится или его не разберут вручную.
    """
    stuck = Candidate.objects.filter(
        status=CandidateStatus.ANALYZING, updated_at__lt=timezone.now() - STUCK_AFTER
    )
    for candidate in stuck:
        candidate.analysis_attempts += 1
        if candidate.analysis_attempts >= MAX_ATTEMPTS:
            candidate.status = _finished_status(candidate, has_error=True)
            candidate.parse_errors = [_interrupted(candidate.path)]
        else:
            candidate.status = CandidateStatus.NEW
        candidate.save(update_fields=["analysis_attempts", "status", "parse_errors", "updated_at"])


def _kept_release(candidate: Candidate) -> _KeptRelease | None:
    """Издание, которое разбор должен оставить: его выбрал тот, кто взял кандидата."""
    release_id = candidate.musicbrainz_release_id
    if candidate.taken_by_id is None or not candidate.musicbrainz_release_chosen or not release_id:
        return None
    return _KeptRelease(str(release_id), candidate.musicbrainz_releases)


def _collect(path: str, kept_release: _KeptRelease | None = None) -> _Analysis | None:
    """Сбор: всё о кандидате, без записи в базу. None — папки кандидата нет.

    Из базы здесь только читаются словарь исполнителей и жанры коллекции.
    """
    service = ServiceSettings.load()
    root = Path(service.incoming_path)
    album = find_album(root, path)
    if album is None:
        return None

    analysis = _Analysis(
        album,
        service.case_style,
        list(album.issues),
        kept_release=kept_release,
        genres=known_genres(),
    )
    _read_files(root, analysis)
    _fix_encoding(analysis)
    _build_tracks(root, analysis)
    if not analysis.tracks:
        analysis.issues.append(
            error(IssueCode.NO_AUDIO, "Ни один аудиофайл не удалось прочитать.", album.path)
        )
    _check_mixed_albums(analysis)
    analysis.quality = _quality(analysis)
    _album_variants(analysis)
    _track_variants(analysis)
    _musicbrainz_variants(analysis)
    _cover_variants(root, analysis)
    analysis.similar_album_id = _similar_album(analysis)
    return analysis


def _store(candidate_id: int, analysis: _Analysis | None) -> Candidate | None:
    """Сохранение: треки, предложения и итог — если кандидат всё ещё в «анализе».

    Предложения, введённые пользователем, при повторном разборе сохраняются.

    Returns:
        Кандидат после сохранения или None, если его состояние за время сбора
        поменяли и итог записывать нельзя.
    """
    with transaction.atomic():
        candidate = (
            Candidate.objects.select_for_update()
            .filter(pk=candidate_id, status=CandidateStatus.ANALYZING)
            .first()
        )
        if candidate is None:
            return None
        if analysis is None:
            candidate.status = _finished_status(candidate, has_error=True)
            candidate.parse_errors = [
                error(IssueCode.FOLDER_MISSING, "Папки кандидата нет в Incoming.", candidate.path)
            ]
            candidate.save(update_fields=["status", "parse_errors", "updated_at"])
        else:
            _save(candidate, analysis)
    return candidate


def _finished_status(candidate: Candidate, *, has_error: bool) -> str:
    """Статус после разбора.

    Кандидата, которого разбирают заново по просьбе взявшего, разбор возвращает
    тому же человеку — «в работу», даже с ошибками: они видны в карточке,
    а подтвердить с ними не даст проверка подтверждения.
    """
    if candidate.taken_by_id is not None:
        return CandidateStatus.IN_PROGRESS
    return CandidateStatus.ERROR if has_error else CandidateStatus.READY


# --- файлы, кодировка, треки --------------------------------------------------


def _read_files(root: Path, analysis: _Analysis) -> None:
    for path in analysis.album.audio:
        try:
            audio = read_audio(root / path)
        except AudioReadError as e:
            analysis.issues.append(error(IssueCode.UNREADABLE_FILE, str(e), path))
            continue
        analysis.files.append(_File(path, audio, dict(audio.tags)))


def _fix_encoding(analysis: _Analysis) -> None:
    """Исправляет кодировку тегов, определённую один раз по всему альбому."""
    strings = [v for f in analysis.files for values in f.audio.tags.values() for v in values]
    encoding = detect_mojibake(strings)
    if encoding is None:
        return
    for f in analysis.files:
        for key, values in f.audio.tags.items():
            fixed = [fix(value, encoding) for value in values]
            if fixed != values:
                f.tags[key] = fixed
                f.fixed.add(key)
    analysis.issues.append(
        warning(
            IssueCode.ENCODING_FIXED,
            f"Теги были записаны в кодировке {encoding} — исправлено.",
            analysis.album.path,
        )
    )


def _build_tracks(root: Path, analysis: _Analysis) -> None:
    by_path = {f.path: f for f in analysis.files}
    album = analysis.album
    for folder in album.folders:
        folder_audio = [p for p in album.audio if _folder_of(p) == folder]
        names = [PurePosixPath(p).name for p in folder_audio]
        cue_paths = [
            root / f.path
            for f in album.files
            if _folder_of(f.path) == folder and f.path.lower().endswith((".cue", ".cue~"))
        ]
        covered: set[str] = set()
        if cue_paths:
            covered = _cue_tracks(analysis, folder, names, cue_paths, by_path)
        vinyl: list[tuple[str, _Track]] = []
        for path in folder_audio:
            f = by_path.get(path)
            if f is None or PurePosixPath(path).name in covered:
                continue
            name = parse_file_name(PurePosixPath(path).stem)
            number = split_number(f.tag("tracknumber"))[0] or name.track
            disc = album.discs.get(folder) or split_number(f.tag("discnumber"))[0] or name.disc
            track = _Track(f, disc or 1, number)
            analysis.tracks.append(track)
            if number is None and name.position:
                vinyl.append((name.position, track))
        _number_vinyl(vinyl)
    analysis.tracks.sort(key=lambda t: (t.disc, t.number or 999, t.file.path))


def _number_vinyl(tracks: list[tuple[str, _Track]]) -> None:
    """Треки без номера, но с позицией винила в имени (A1, A2, B1…), нумерует по порядку."""
    ordered = sorted(tracks, key=lambda item: (item[0][0], int(item[0][1:])))
    for number, (_, track) in enumerate(ordered, start=1):
        track.number = number


def _cue_tracks(
    analysis: _Analysis,
    folder: str,
    names: list[str],
    cue_paths: list[Path],
    by_path: dict[str, _File],
) -> set[str]:
    """Треки образов с CUE в одной папке. Возвращает имена файлов, покрытых CUE."""
    path_of = {PurePosixPath(p).name: p for p in by_path if _folder_of(p) == folder}
    choice = choose_cue(cue_paths, names)
    for message in choice.warnings:
        analysis.issues.append(warning(IssueCode.CUE_IGNORED, message, folder))
    for message in choice.errors:
        analysis.issues.append(error(IssueCode.CUE_ERROR, message, folder))
    covered: set[str] = set()
    for cue in choice.chosen:
        durations = {name: by_path[path].audio.duration_ms for name, path in path_of.items()}
        try:
            spans = track_spans(cue.sheet, cue.match, durations)
        except CueError as e:
            analysis.issues.append(error(IssueCode.CUE_ERROR, f"CUE «{cue.name}»: {e}", folder))
            continue
        guessed = not cue.encoding.startswith("utf")
        analysis.sheets.append((cue.sheet, guessed))
        disc = analysis.album.discs.get(folder) or cue.sheet.disc_number or 1
        for span in spans:
            f = by_path[path_of[span.audio]]
            analysis.tracks.append(_Track(f, disc, span.number, span, guessed))
        covered.update(cue.match.files.values())
    return covered


def _check_mixed_albums(analysis: _Analysis) -> None:
    """Файлы разных альбомов в одной папке разбирать не берёмся.

    Разный исполнитель альбома при одном названии — сборник или альбом с гостями,
    это не ошибка.
    """
    titles = {_album_key(f.tag("album")) for f in analysis.files if f.tag("album")}
    if len(titles) > 1:
        analysis.issues.append(
            error(
                IssueCode.MIXED_ALBUMS,
                "В папке файлы разных альбомов — разложите их по папкам альбомов.",
                analysis.album.path,
            )
        )


def _quality(analysis: _Analysis) -> str:
    """Качество по файлам; разное качество и неверная пометка в имени — предупреждения."""
    result = album_quality([t.file.audio for t in analysis.tracks])
    if result is None:
        return ""
    if len(result.kinds) > 1:
        analysis.issues.append(
            warning(
                IssueCode.MIXED_QUALITY,
                f"Треки разного качества: {', '.join(result.kinds)}.",
                analysis.album.path,
            )
        )
    for marker in _folder_markers(analysis.album):
        if not _marker_matches(marker, result.sample):
            analysis.issues.append(
                warning(
                    IssueCode.QUALITY_MISMATCH,
                    f"В имени папки «{marker.text}», а файлы — {result.label}.",
                    analysis.album.path,
                )
            )
    return result.label


# --- варианты полей ------------------------------------------------------------


def _album_variants(analysis: _Analysis) -> None:
    folder = _folder_name(analysis.album)
    artist_folder = _artist_folder(analysis.album)
    tag_artist = _album_tag(analysis.files, "albumartist", "artist")
    cue = analysis.sheets[0] if analysis.sheets else None
    folder_artist = folder.artist if folder else ""
    if folder and not folder_artist and artist_folder:
        folder_artist = artist_folder.name
    if artist_key(folder_artist) in _VARIOUS_KEYS:
        folder_artist = VARIOUS_ARTISTS
    compilation = _is_compilation(analysis.files)
    # У сборника самый частый исполнитель трека — не исполнитель альбома.
    album_artist = VARIOUS_ARTISTS if compilation else tag_artist[0]

    _dictionary_variant(analysis, [cue[0].performer if cue else "", album_artist, folder_artist])

    # Теги.
    _tag_variant(analysis, ProposalField.ARTIST, tag_artist)
    if compilation:
        analysis.add(
            ProposalField.ARTIST, ProposalSource.TAG, VARIOUS_ARTISTS, COMPILATION_CONFIDENCE
        )
    _tag_variant(analysis, ProposalField.ALBUM, _album_tag(analysis.files, "album"))
    original_date = _album_tag(analysis.files, "originaldate")
    date = _album_tag(analysis.files, "date")
    if original_date[0]:
        _tag_variant(analysis, ProposalField.YEAR, original_date, year=True)
        _tag_variant(analysis, ProposalField.RELEASE_YEAR, date, year=True)
    else:
        _tag_variant(analysis, ProposalField.YEAR, date, year=True)
    _tag_variant(
        analysis,
        ProposalField.RELEASE_YEAR,
        _album_tag(analysis.files, "releasedate"),
        year=True,
    )
    _tag_variant(analysis, ProposalField.GENRE, _album_tag(analysis.files, "genre"))
    _tag_variant(analysis, ProposalField.LABEL, _album_tag(analysis.files, "label"))
    _tag_variant(
        analysis, ProposalField.CATALOG_NUMBER, _album_tag(analysis.files, "catalognumber")
    )
    country, raw_country, fixed = _album_tag(analysis.files, "releasecountry")
    _tag_variant(analysis, ProposalField.COUNTRY, (_country_code(country), raw_country, fixed))

    # CUE.
    if cue:
        sheet, guessed = cue
        confidence = CUE_CONFIDENCE - (ENCODING_PENALTY if guessed else 0)
        _artist_variant(
            analysis, ProposalField.ARTIST, ProposalSource.CUE, sheet.performer, confidence
        )
        album_title = _without_disc(sheet.title)
        _title_variant(analysis, ProposalField.ALBUM, ProposalSource.CUE, album_title, confidence)
        analysis.add(ProposalField.YEAR, ProposalSource.CUE, _year(sheet.date), confidence)
        analysis.add(
            ProposalField.GENRE, ProposalSource.CUE, analysis.genre(sheet.genre), confidence
        )

    # Имя папки.
    if folder:
        source, confidence = ProposalSource.FOLDER, folder.confidence
        artist_confidence = confidence if folder.artist else FOLDER_CONFIDENCE
        _artist_variant(analysis, ProposalField.ARTIST, source, folder_artist, artist_confidence)
        _title_variant(analysis, ProposalField.ALBUM, source, folder.album, confidence)
        analysis.add(ProposalField.YEAR, source, str(folder.year or ""), confidence)
        editions = [folder.edition, artist_folder.edition if artist_folder else ""]
        analysis.add(ProposalField.EDITION, source, ", ".join(e for e in editions if e), confidence)
        analysis.add(ProposalField.RELEASE_YEAR, source, str(folder.release_year or ""), confidence)
        analysis.add(ProposalField.COUNTRY, source, folder.country, confidence)
        analysis.add(ProposalField.LABEL, source, folder.label, confidence)
        analysis.add(ProposalField.CATALOG_NUMBER, source, folder.catalog_number, confidence)


def _dictionary_variant(analysis: _Analysis, names: list[str]) -> None:
    """Вариант из словаря: эталон, совпавший по ключу с одним из имён."""
    found = None
    for name in filter(None, names):
        match = find_in_dictionary(name)
        if match.artist or match.ambiguous:
            analysis.known_keys.add(artist_key(name))
        if match.ambiguous:
            listed = ", ".join(str(a) for a in match.ambiguous)
            analysis.issues.append(
                warning(
                    IssueCode.AMBIGUOUS_ARTIST,
                    f"В словаре несколько исполнителей «{name}»: {listed} — выберите нужного.",
                    analysis.album.path,
                )
            )
        if match.artist and found is None:
            found = match.artist
    if found is not None:
        analysis.add(
            ProposalField.ARTIST, ProposalSource.DICTIONARY, found.name, DICTIONARY_CONFIDENCE
        )


def _track_variants(analysis: _Analysis) -> None:
    for index, track in enumerate(analysis.tracks):
        f = track.file
        if track.span is not None:
            confidence = CUE_CONFIDENCE - (ENCODING_PENALTY if track.cue_guessed else 0)
            source = ProposalSource.CUE
            _title_variant(
                analysis, ProposalField.TRACK_TITLE, source, track.span.title, confidence, index
            )
            _artist_variant(
                analysis,
                ProposalField.TRACK_ARTIST,
                source,
                track.span.performer,
                confidence,
                index,
            )
            continue
        for key, field_name in (
            ("title", ProposalField.TRACK_TITLE),
            ("artist", ProposalField.TRACK_ARTIST),
            ("genre", ProposalField.TRACK_GENRE),
        ):
            confidence = TAG_CONFIDENCE - (ENCODING_PENALTY if key in f.fixed else 0)
            analysis.current[(field_name, index)] = f.raw(key)
            value = f.tag(key)
            if field_name == ProposalField.TRACK_TITLE:
                _title_variant(analysis, field_name, ProposalSource.TAG, value, confidence, index)
            elif field_name == ProposalField.TRACK_ARTIST:
                _artist_variant(analysis, field_name, ProposalSource.TAG, value, confidence, index)
            else:
                analysis.add(
                    field_name, ProposalSource.TAG, analysis.genre(value), confidence, track=index
                )
        name = parse_file_name(PurePosixPath(f.path).stem)
        _title_variant(
            analysis,
            ProposalField.TRACK_TITLE,
            ProposalSource.FILENAME,
            name.title,
            name.confidence,
            index,
        )
        _artist_variant(
            analysis,
            ProposalField.TRACK_ARTIST,
            ProposalSource.FILENAME,
            name.artist,
            name.confidence,
            index,
        )


def _musicbrainz_variants(analysis: _Analysis) -> None:
    """Издания из MusicBrainz и варианты по отмеченному.

    Ищем по лучшим локальным вариантам исполнителя и альбома. Недоступность
    MusicBrainz разбор не останавливает: кандидат разбирается по файлам.

    Если издание выбрал человек, оно остаётся выбранным, даже когда до MusicBrainz
    не достучаться: тогда его вариантов в этот раз нет, а выбор не теряется.
    """
    kept = analysis.kept_release
    if kept is not None:
        analysis.releases, analysis.release_id = list(kept.releases), kept.id
        analysis.release_chosen = True
    if not settings.MUSICBRAINZ_ENABLED or has_errors(analysis.issues) or not analysis.tracks:
        return
    query = (
        _best_value(analysis, ProposalField.ARTIST),
        _best_value(analysis, ProposalField.ALBUM),
        _best_value(analysis, ProposalField.CATALOG_NUMBER),
        len(analysis.tracks),
    )
    try:
        lookup = look_up(*query) if kept is None else look_up_chosen(kept.id, *query)
    except MusicBrainzError as e:
        analysis.issues.append(
            warning(
                IssueCode.MUSICBRAINZ_UNAVAILABLE,
                f"{e} Варианты из MusicBrainz не добавлены — разберите заново позже.",
                analysis.album.path,
            )
        )
        return

    analysis.releases = [asdict(release) for release in lookup.releases]
    marking = lookup.marking
    if marking.mismatch is not None:
        analysis.issues.append(
            warning(
                IssueCode.CATALOG_NUMBER_MISMATCH,
                f"Каталожный номер «{marking.mismatch.catalog_number}» указывает на издание "
                f"с другим числом треков ({marking.mismatch.track_count} вместо "
                f"{len(analysis.tracks)}) — возможно, номер взят от другого издания.",
                analysis.album.path,
            )
        )
    if marking.release is None or lookup.details is None:
        return
    analysis.release_id = marking.release.id
    source, confidence = ProposalSource.MUSICBRAINZ, marking.confidence
    # Написание MusicBrainz и есть эталонное: стиль регистра к нему не применяется.
    values, titles = release_values(lookup.details, len(analysis.tracks))
    for field_name, value in values.items():
        if field_name == ProposalField.GENRE:
            value = analysis.genre(value)
        # Издание, угаданное по числу треков, могло быть чужим: его год, страну
        # и лейбл показываем, но не отмечаем.
        selectable = lookup.exact or field_name not in EDITION_FIELDS
        analysis.add(field_name, source, value, confidence, selectable=selectable)
    for index, title in enumerate(titles):
        analysis.add(ProposalField.TRACK_TITLE, source, title, confidence, track=index)


def _cover_variants(root: Path, analysis: _Analysis) -> None:
    """Варианты обложки: картинки папки и тегов и обложка отмеченного издания.

    Недоступность Cover Art Archive разбор не останавливает: остальные варианты остаются.
    """
    with_picture = [t.file.path for t in analysis.tracks if t.file.audio.has_picture]
    analysis.covers = [
        *find_folder_covers(root, analysis.album),
        *find_embedded_covers(root, list(dict.fromkeys(with_picture))),
    ]
    if analysis.release_id is None:
        return
    try:
        found = front_cover(analysis.release_id)
    except CoverArtError as e:
        analysis.issues.append(
            warning(
                IssueCode.COVERART_UNAVAILABLE,
                f"{e} Обложка издания не добавлена — разберите заново позже.",
                analysis.album.path,
            )
        )
        return
    if found is not None:
        analysis.covers.append(archive_cover(found))


def _similar_album(analysis: _Analysis) -> int | None:
    """Самый похожий альбом коллекции — для фильтра очереди «уже есть в коллекции».

    Полный список с изданиями показывает карточка кандидата, здесь — только первый.
    """
    albums = albums_like(
        _best_value(analysis, ProposalField.ARTIST),
        _best_value(analysis, ProposalField.ALBUM),
        analysis.release_id or "",
    )
    return albums[0].id if albums else None


def _best_value(analysis: _Analysis, field_name: str) -> str:
    """Лучший локальный вариант поля альбома — для поискового запроса."""
    found = [v for v in analysis.variants if v.field == field_name and v.track is None]
    return max(found, key=_rank).value if found else ""


def _tag_variant(
    analysis: _Analysis,
    field_name: str,
    found: tuple[str, str, bool],
    *,
    year: bool = False,
) -> None:
    value, raw, fixed = found
    if not value:
        return
    analysis.current.setdefault((field_name, None), raw)
    confidence = TAG_CONFIDENCE - (ENCODING_PENALTY if fixed else 0)
    if year:
        analysis.add(field_name, ProposalSource.TAG, _year(value), confidence)
    elif field_name == ProposalField.ARTIST:
        _artist_variant(analysis, field_name, ProposalSource.TAG, value, confidence)
    elif field_name == ProposalField.ALBUM:
        _title_variant(analysis, field_name, ProposalSource.TAG, _without_disc(value), confidence)
    elif field_name == ProposalField.GENRE:
        analysis.add(field_name, ProposalSource.TAG, analysis.genre(value), confidence)
    else:
        analysis.add(field_name, ProposalSource.TAG, value, confidence)


def _artist_variant(
    analysis: _Analysis,
    field_name: str,
    source: str,
    value: str,
    confidence: int,
    track: int | None = None,
) -> None:
    # Стиль регистра — только для новых исполнителей: у известных есть эталон.
    styled = (
        value if artist_key(value) in analysis.known_keys else style_artist(value, analysis.style)
    )
    analysis.add(field_name, source, styled, confidence, track=track, original=value)


def _title_variant(
    analysis: _Analysis,
    field_name: str,
    source: str,
    value: str,
    confidence: int,
    track: int | None = None,
) -> None:
    styled = style_title(value, analysis.style)
    analysis.add(field_name, source, styled, confidence, track=track, original=value)


# --- сохранение ------------------------------------------------------------------


def _save(candidate: Candidate, analysis: _Analysis) -> None:
    album_proposals = candidate.proposals.filter(track__isnull=True)
    # Кандидата в работе разбирают заново по просьбе того, кто его взял: чей вариант
    # он отметил по полю альбома, тот и остаётся отмеченным, если разбор его снова нашёл.
    chosen = (
        {
            p.field: (p.source, p.proposed_value)
            for p in album_proposals.filter(is_selected=True).exclude(source=ProposalSource.USER)
        }
        if candidate.taken_by_id is not None
        else {}
    )
    candidate.tracks.all().delete()
    album_proposals.exclude(source=ProposalSource.USER).delete()
    user_fields = set(
        candidate.proposals.filter(
            source=ProposalSource.USER, is_selected=True, track__isnull=True
        ).values_list("field", flat=True)
    )

    tracks = CandidateTrack.objects.bulk_create(
        [_candidate_track(candidate, t) for t in analysis.tracks]
    )
    best_variants = _keep_chosen(_select(analysis.variants), analysis.variants, chosen)
    as_is, candidate.kept_as_is = _kept_as_is(candidate, analysis)
    # «Как в файле» — значит, не отмечено ничего, даже вариант, которого раньше не было.
    selected = [v for v in best_variants if (v.field, v.track) not in as_is]
    selected_ids = {id(v) for v in selected}
    proposals = [
        Proposal(
            candidate=candidate,
            track=tracks[v.track] if v.track is not None else None,
            field=v.field,
            current_value=analysis.current.get((v.field, v.track), ""),
            proposed_value=v.value,
            source=v.source,
            confidence=v.confidence,
            is_selected=id(v) in selected_ids and v.field not in user_fields,
        )
        for v in analysis.variants
    ]
    Proposal.objects.bulk_create(proposals)
    if lost_cover := save_covers(candidate, analysis.covers):
        analysis.issues.append(lost_cover)

    # Достоверность и «обнаружено» — по тому, что нашёл разбор, а не по выбору человека.
    best = {(v.field, v.track): v for v in best_variants}
    # Итоговая достоверность — по самому слабому месту, а не в среднем.
    required: list[tuple[str, int | None]] = [
        (ProposalField.ARTIST, None),
        (ProposalField.ALBUM, None),
        *((ProposalField.TRACK_TITLE, index) for index in range(len(tracks))),
    ]
    candidate.confidence = min(
        100 if key[0] in user_fields else (best[key].confidence if key in best else 0)
        for key in required
    )
    artist = best.get((ProposalField.ARTIST, None))
    album = best.get((ProposalField.ALBUM, None))
    candidate.detected_artist = artist.original if artist else ""
    candidate.detected_album = album.original if album else ""
    candidate.quality = analysis.quality
    candidate.musicbrainz_releases = analysis.releases
    candidate.musicbrainz_release_id = analysis.release_id
    # Разбор, отметивший издание сам, снимает признак: выбора человека больше нет.
    candidate.musicbrainz_release_chosen = analysis.release_chosen
    # Если решение по похожему альбому уже принято, альбом выбрал человек — не трогаем.
    if not candidate.duplicate_decision:
        candidate.duplicate_album_id = analysis.similar_album_id
    candidate.fingerprint = analysis.album.fingerprint
    candidate.parse_errors = analysis.issues
    candidate.status = _finished_status(candidate, has_error=has_errors(analysis.issues))
    candidate.save()


def _kept_as_is(
    candidate: Candidate, analysis: _Analysis
) -> tuple[set[tuple[str, int | None]], list[str]]:
    """Поля «как в файле», которые оставил человек, взявший кандидата.

    Поле трека узнаётся по диску и номеру. Трека с такой позицией больше нет —
    решение о нём забывается. У кандидата без владельца список очищается:
    разбор начинает с чистого листа.

    Returns:
        Поля (поле, индекс трека или None), которые отмечать нельзя, и новый
        список ключей для кандидата.
    """
    if candidate.taken_by_id is None:
        return set(), []
    positions = {(t.disc, t.number): index for index, t in enumerate(analysis.tracks) if t.number}
    slots: set[tuple[str, int | None]] = set()
    kept: list[str] = []
    for key in candidate.kept_as_is:
        field_name, position = parse_as_is_key(key)
        if position is None:
            slots.add((field_name, None))
        elif position in positions:
            slots.add((field_name, positions[position]))
        else:
            continue
        kept.append(key)
    return slots, kept


def _keep_chosen(
    selected: list[_Variant],
    variants: list[_Variant],
    chosen: dict[str, tuple[str, str]],
) -> list[_Variant]:
    """Возвращает отметку на варианты полей альбома, которые выбрал человек.

    Вариант ищется по источнику и значению: если разбор его больше не нашёл,
    поле отмечается заново по обычным правилам.
    """
    by_field = {(v.field, v.track): v for v in selected}
    for field_name, (source, value) in chosen.items():
        same = next(
            (
                v
                for v in variants
                if v.track is None
                and v.field == field_name
                and v.source == source
                and v.value == value
            ),
            None,
        )
        if same is not None:
            by_field[(field_name, None)] = same
    return list(by_field.values())


def _select(variants: list[_Variant]) -> list[_Variant]:
    """Согласие источников поднимает достоверность; отмечается лучший вариант поля."""
    groups: dict[tuple[str, int | None], list[_Variant]] = defaultdict(list)
    for v in variants:
        groups[(v.field, v.track)].append(v)
    selected = []
    for group in groups.values():
        counts = Counter(v.value.casefold() for v in group)
        for v in group:
            bonus = AGREEMENT_BONUS * (counts[v.value.casefold()] - 1)
            v.confidence = min(MAX_CONFIDENCE, v.confidence + bonus)
        allowed = [v for v in group if v.selectable]
        if allowed:
            selected.append(max(allowed, key=_rank))
    return selected


def _rank(variant: _Variant) -> tuple[int, int]:
    return variant.confidence, -SOURCE_PRIORITY.index(ProposalSource(variant.source))


def _candidate_track(candidate: Candidate, track: _Track) -> CandidateTrack:
    audio = track.file.audio
    span = track.span
    return CandidateTrack(
        candidate=candidate,
        path=track.file.path,
        disc_number=track.disc,
        track_number=track.number,
        duration_ms=span.end_ms - span.start_ms if span else audio.duration_ms,
        format=audio.format,
        sample_rate=audio.sample_rate,
        bit_depth=audio.bit_depth,
        bitrate=audio.bitrate,
        channels=audio.channels,
        file_size=audio.file_size,
        cue_start_ms=span.start_ms if span else None,
        cue_end_ms=span.end_ms if span else None,
        raw_tags=track.file.tags,
    )


def _fail(candidate_id: int, *, interrupted: bool) -> None:
    candidate = Candidate.objects.get(pk=candidate_id)
    if interrupted:
        issue = _interrupted(candidate.path)
    else:
        issue = error(
            IssueCode.ANALYSIS_FAILED,
            "Разбор завершился ошибкой — подробности в логе. Попробуйте разобрать заново.",
            candidate.path,
        )
    Candidate.objects.filter(pk=candidate_id).update(
        status=_finished_status(candidate, has_error=True),
        parse_errors=[issue],
        analysis_attempts=F("analysis_attempts") + 1,
        updated_at=timezone.now(),
    )
    record(JournalAction.CANDIDATE_PARSE_FAILED, target=candidate, message=issue["message"])


def _interrupted(path: str) -> Issue:
    return error(
        IssueCode.ANALYSIS_INTERRUPTED,
        "Разбор прервался, не успев закончиться. Попробуйте разобрать заново.",
        path,
    )


# --- мелочи ---------------------------------------------------------------------


def _album_tag(files: list[_File], *keys: str) -> tuple[str, str, bool]:
    """Самое частое значение тега по файлам альбома.

    Возвращает значение после исправления кодировки, как оно записано в файле
    и исправлялась ли кодировка.
    """
    for key in keys:
        found = [f for f in files if f.tag(key)]
        if found:
            value = Counter(f.tag(key) for f in found).most_common(1)[0][0]
            owner = next(f for f in found if f.tag(key) == value)
            return value, owner.raw(key), key in owner.fixed
    return "", "", False


def _is_compilation(files: list[_File]) -> bool:
    """Сборник: ни один исполнитель альбома не стоит хотя бы на половине треков."""
    for key in ("albumartist", "artist"):
        names = Counter(artist_key(f.tag(key)) for f in files if f.tag(key))
        if names:
            return names.most_common(1)[0][1] * 2 < names.total()
    return False


def _folder_of(path: str) -> str:
    parent = PurePosixPath(path).parent.as_posix()
    return "" if parent == "." else parent


def _folder_name(album: AlbumFolder) -> FolderName | None:
    return parse_folder_name(PurePosixPath(album.path).name) if album.path else None


def _artist_folder(album: AlbumFolder) -> ArtistFolderName | None:
    parent = _folder_of(album.path)
    return parse_artist_folder(PurePosixPath(parent).name) if parent else None


def _folder_markers(album: AlbumFolder) -> list[QualityMarker]:
    folder = _folder_name(album)
    artist_folder = _artist_folder(album)
    return [
        *(folder.quality_markers if folder else []),
        *(artist_folder.quality_markers if artist_folder else []),
    ]


def _without_disc(title: str) -> str:
    """Название без номера диска: в тегах дисков пишут «Trilogy (Disc 1)»."""
    match = DISC_SIBLING_RE.match(title.strip())
    return match["base"] if match else title.strip()


def _album_key(title: str) -> str:
    return _without_disc(title).casefold()


def _year(text: str) -> str:
    match = _YEAR.search(text)
    return match.group() if match else ""


def _country_code(text: str) -> str:
    value = text.strip()
    if len(value) == 2 and value.isalpha():
        return value.upper()
    return COUNTRIES.get(value.casefold(), "")


def _marker_matches(marker: QualityMarker, audio: QualityItem) -> bool:
    """Сходится ли пометка из имени папки с тем, что на самом деле в файлах."""
    formats = _FORMAT_WORDS.get(marker.format)
    if formats is not None and audio.format not in formats:
        return False
    if marker.bits is not None and audio.bit_depth != marker.bits:
        return False
    if marker.khz is not None and int(marker.khz) != audio.sample_rate // 1000:
        return False
    return marker.dsd is None or audio.sample_rate // 44_100 == marker.dsd
