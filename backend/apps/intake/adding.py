"""Добавление принятого альбома в коллекцию.

Порядок такой, чтобы ни на одном шаге ничего не пропало, а в коллекции не появился
полуальбом:

1. Проверки: раскладка свободна, исходная папка на месте и не менялась, места хватает.
2. Бэкап: исходные папки целиком переезжают из Incoming в бэкап — переносом, а не
   копией, поэтому на том же томе это мгновенно. Дальше работа идёт с ними.
3. Сборка рядом с коллекцией, в `.meloman-tmp`: образы режутся на треки, остальные
   треки копируются, во все пишутся теги, туда же копируются прочие файлы альбома
   и кладётся выбранная обложка.
4. Готовая папка одним переименованием встаёт на своё место в коллекции.
5. Записи в базе — одной транзакцией. Сразу после них в очередь ставится обновление
   библиотеки в LMS; если не вышло, альбом всё равно остаётся добавленным.
6. Бэкап удаляется.

Любая ошибка до шестого шага откатывается: готовая папка уходит из коллекции, сборка
удаляется, исходные папки возвращаются из бэкапа в Incoming, а кандидат — тому, кто его
подтвердил. Если воркер аварийно завершился, задача запускается заново: путь бэкапа
записывается в кандидате до переноса, и по нему добавление либо завершается,
либо откатывается.

«Заменить» и «дополнить» идут тем же порядком. Заменяемый альбом перед четвёртым шагом
уходит в корзину, и запись о нём помечается удалённой в той же транзакции, что и новый
альбом. У дополняемого старые треки из корня папки переезжают в подпапки дисков, а новые
диски встают рядом. Откат возвращает старые файлы на места.
"""

import logging
import shutil
from collections import defaultdict
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from celery.exceptions import SoftTimeLimitExceeded
from django.db import DatabaseError, transaction
from django.utils import timezone

from apps.audio.split import Cut, SplitError, cut_image
from apps.audio.tags import AudioFile, AudioReadError, read_audio
from apps.audio.writer import TagWriteError, write_tags
from apps.audit.journal import record
from apps.audit.models import JournalAction
from apps.catalog.keys import artist_key
from apps.catalog.models import Album, Artist, ArtistAlias, Track, TrackArtist
from apps.catalog.quality import album_quality
from apps.catalog.tasks import request_lms_rescan
from apps.core.files import (
    NotEnoughSpaceError,
    check_free_space,
    is_service_name,
    move,
    remove_empty_parents,
)
from apps.core.models import ServiceSettings
from apps.intake.artists import find_in_dictionary
from apps.intake.chosen import ChosenAlbum, chosen_album
from apps.intake.covers import COVER_FILE, CoverError, cover_jpeg, embedded_copy
from apps.intake.images import ImageError, image_cuts
from apps.intake.incoming import (
    AUDIO_EXTENSIONS,
    UNSUPPORTED_AUDIO_EXTENSIONS,
    AlbumFolder,
    find_album,
)
from apps.intake.models import Candidate, CandidateCover, CandidateStatus, DuplicateDecision
from apps.intake.tagging import track_tags
from apps.intake.target import Target, candidate_target
from apps.intake.trash import move_album_to_trash
from apps.intake.workflow import TransitionError, fail_adding, finish_adding
from apps.integrations.musicbrainz import MusicBrainzError, get_release

logger = logging.getLogger(__name__)

# Сборка лежит в коллекции, чтобы готовая папка встала на место переименованием,
# а точка в имени прячет её от медиасервера.
STAGING_FOLDER = ".meloman-tmp"

_AUDIO = AUDIO_EXTENSIONS | UNSUPPORTED_AUDIO_EXTENSIONS
# После нарезки и записи новых тегов эти файлы неверны или не нужны: CUE описывает
# несуществующий образ, плейлисты и контрольные суммы — старые файлы. `.cue~` — копия,
# которую создают редакторы CUE.
_SKIPPED_EXTENSIONS = _AUDIO | {
    ".cue",
    ".cue~",
    ".m3u",
    ".m3u8",
    ".sfv",
    ".md5",
    ".ffp",
    ".accurip",
}
# Треки лежат прямо в Incoming, где могут быть и посторонние файлы, поэтому из корня
# переносятся только треки и CUE образов.
_LOOSE_EXTENSIONS = _AUDIO | {".cue", ".cue~"}


class AddingError(Exception):
    """Добавить альбом нельзя; сообщение — для человека."""


# Сообщения этих ошибок написаны для пользователя и показываются без изменений.
_HUMAN_ERRORS = (
    AddingError,
    SplitError,
    ImageError,
    CoverError,
    TagWriteError,
    AudioReadError,
    NotEnoughSpaceError,
    TransitionError,
)


@dataclass
class _Job:
    """Что известно о ходе добавления — по этому откатываются.

    Attributes:
        candidate: Кандидат в статусе «добавляется».
        incoming: Папка Incoming.
        collection: Папка коллекции.
        backup_root: Папка бэкапов.
        trash_root: Папка корзины.
        embed_cover: Записывать обложку в теги каждого трека.
        backup: Папка бэкапа этого кандидата, если она есть: прошлый запуск мог
            оборваться, и тогда исходные файлы лежат уже там.
        destination: Папка альбома в коллекции, куда встаёт новое.
        placed: Что уже встало в коллекцию из сборки: папка альбома или, при дополнении,
            новые диски.
        trashed: Заменяемый альбом ушёл в корзину: где его папка была и где лежит теперь.
        relocated: Старые треки дополняемого альбома, уехавшие в подпапки дисков:
            прежний путь и новый, оба от коллекции.
        units: Что переехало в бэкап: папки альбома или отдельные треки, пути от Incoming.
    """

    candidate: Candidate
    incoming: Path
    collection: Path
    backup_root: Path
    trash_root: Path
    embed_cover: bool
    backup: Path | None = None
    destination: Path | None = None
    placed: list[Path] = field(default_factory=list)
    trashed: tuple[Path, Path] | None = None
    relocated: dict[str, str] = field(default_factory=dict)
    units: list[str] = field(default_factory=list)

    @property
    def staging(self) -> Path:
        return self.collection / STAGING_FOLDER / str(self.candidate.pk)

    @property
    def trash_path(self) -> str:
        """Где лежит заменённый альбом, от корзины; пусто, если его папки не было."""
        if self.trashed is None:
            return ""
        return self.trashed[1].relative_to(self.trash_root).as_posix()


@dataclass(frozen=True)
class _Plan:
    """Что и куда добавляется.

    Attributes:
        chosen: Итоговые значения кандидата.
        target: Раскладка в коллекции.
        album_folder: Папка альбома относительно коллекции.
        numbers: Номер каждого трека на диске по ID трека кандидата.
        disc_total: Сколько дисков будет в альбоме; при дополнении — с новыми.
        replaced: Альбом, который заменяется и уходит в корзину.
        extended: Альбом, к которому добавляются диски.
    """

    chosen: ChosenAlbum
    target: Target
    album_folder: PurePosixPath
    numbers: dict[int, int]
    disc_total: int
    replaced: Album | None
    extended: Album | None


@dataclass
class _Built:
    """Результат сборки: готовые файлы треков, была ли нарезка образов и что с обложкой.

    Attributes:
        audio: Готовый файл каждого трека по ID трека кандидата.
        image_cut: Образы были нарезаны на треки.
        cover: Откуда взята обложка; пусто, если обложки нет.
        cover_embedded: Обложка записана в теги треков.
    """

    audio: dict[int, AudioFile]
    image_cut: bool
    cover: str
    cover_embedded: bool


def add_candidate(candidate_id: int) -> None:
    """Добавляет принятого кандидата в коллекцию или откатывает все изменения при ошибке.

    Повторный запуск безопасен: он происходит, если воркер аварийно завершился. Кандидат
    не в статусе «добавляется» не изменяется. Если альбом уже записан, а бэкап остался
    (воркер завершился до его удаления), бэкап удаляется.

    Args:
        candidate_id: ID кандидата.
    """
    candidate = Candidate.objects.filter(pk=candidate_id).first()
    if candidate is None:
        return
    service = ServiceSettings.load()
    job = _Job(
        candidate,
        Path(service.incoming_path),
        Path(service.collection_path),
        Path(service.backup_path),
        Path(service.trash_path),
        service.embed_cover,
    )
    if candidate.backup_path:
        job.backup = job.backup_root / candidate.backup_path
    if candidate.status == CandidateStatus.ACCEPTED and job.backup is not None:
        _remove_backup(job, job.backup)
        return
    if candidate.status != CandidateStatus.ADDING:
        return

    try:
        backup = _execute(job)
    except Exception as e:
        _roll_back(job, _explain(e, candidate))
        return
    _request_rescan()
    _clean_up(job, backup)


def _execute(job: _Job) -> Path:
    """Добавляет альбом; возвращает папку бэкапа, которую осталось удалить."""
    candidate = job.candidate
    # Недоделанная сборка прошлого запуска: в ней могут быть лишние файлы.
    with suppress(FileNotFoundError):
        shutil.rmtree(job.staging)

    plan = _plan(candidate)
    root, album = _find_sources(job)
    job.units = _units(album)
    _check_nothing_foreign(root, album, job.units)
    check_free_space(job.collection, sum(f.size for f in album.files))
    if root == job.incoming:
        root = _back_up(job)

    built = _build(job, root, album, plan)
    # Запрос к сети выполняется до транзакции и до переименования, чтобы ошибка не требовала отката.
    musicbrainz_id = _musicbrainz_artist_id(candidate)
    _place(job, plan)
    _register(job, plan, built, musicbrainz_id)
    return root


def _plan(candidate: Candidate) -> _Plan:
    """Проверяет выбор и раскладку заново: с подтверждения могло пройти время."""
    decision, duplicate = candidate.duplicate_decision, candidate.duplicate_album
    # Пока кандидат ждал, альбом могли удалить или заменить другим кандидатом:
    # тогда на его месте находится другой альбом.
    if decision in (DuplicateDecision.REPLACE, DuplicateDecision.EXTEND) and (
        duplicate is None or duplicate.deleted_at is not None
    ):
        raise AddingError(
            "Альбома, к которому относится решение, в коллекции больше нет — "
            "выберите решение заново."
        )
    replaced = duplicate if decision == DuplicateDecision.REPLACE else None
    extended = duplicate if decision == DuplicateDecision.EXTEND else None
    chosen = chosen_album(candidate)
    target = candidate_target(candidate, chosen)
    problem = target.image_problem or " ".join(target.problems)
    if problem or target.album_folder is None:
        raise AddingError(problem)
    numbers = {t.id: t.track_number for t in chosen.tracks if t.track_number}
    if len(numbers) != len(chosen.tracks):
        raise AddingError("У трека нет номера — выберите его и подтвердите снова.")
    discs = {track.disc_number for track in chosen.tracks}
    if extended is not None:
        discs.update(extended.tracks.values_list("disc_number", flat=True))
    return _Plan(chosen, target, target.album_folder, numbers, len(discs), replaced, extended)


def _find_sources(job: _Job) -> tuple[Path, AlbumFolder]:
    """Находит исходные файлы: в бэкапе, если прошлый запуск успел их убрать, иначе в Incoming."""
    candidate = job.candidate
    folder = candidate.path or "Incoming"
    if job.backup is not None and job.backup.is_dir():
        album = find_album(job.backup, candidate.path)
        if album is None:
            raise AddingError(
                f"В бэкапе «{job.backup}» нет папки «{folder}» — верните файлы в Incoming "
                "вручную и разберите кандидата заново."
            )
        return job.backup, album
    album = find_album(job.incoming, candidate.path)
    if album is None:
        raise AddingError(
            f"Папки «{folder}» в Incoming больше нет — верните файлы на место "
            "или отклоните кандидата."
        )
    if album.fingerprint != candidate.fingerprint:
        raise AddingError("Папка изменилась после подтверждения — разберите кандидата заново.")
    return job.incoming, album


def _units(album: AlbumFolder) -> list[str]:
    """Что переносится в бэкап: папки альбома или, если треки лежат без папки, сами треки."""
    if not album.path:
        suffixes = {f.path: PurePosixPath(f.path).suffix.lower() for f in album.files}
        return [path for path, suffix in suffixes.items() if suffix in _LOOSE_EXTENSIONS]
    # Подпапки дисков (`Альбом/CD1`) переносятся вместе с папкой альбома.
    return [
        folder
        for folder in album.folders
        if not any(folder.startswith(f"{other}/") for other in album.folders)
    ]


def _check_nothing_foreign(root: Path, album: AlbumFolder, units: list[str]) -> None:
    """Проверяет, что в переезжающих папках нет чужого аудио, например другого альбома.

    Папка уезжает в бэкап целиком, а после добавления бэкап удаляется — вместе с чужим
    альбомом, лежащим внутри.
    """
    if not album.path:
        return
    known = {f.path for f in album.files}
    for unit in units:
        for folder, dirs, names in (root / unit).walk():
            dirs[:] = [name for name in dirs if not is_service_name(name)]
            for name in names:
                path = (folder / name).relative_to(root).as_posix()
                is_audio = PurePosixPath(name).suffix.lower() in _AUDIO
                if is_audio and not is_service_name(name) and path not in known:
                    raise AddingError(
                        f"В папке альбома лежит чужое аудио «{path}» — вынесите его из папки "
                        "и разберите кандидата заново."
                    )


def _back_up(job: _Job) -> Path:
    """Переносит исходные папки в бэкап; их пути от Incoming сохраняются."""
    candidate = job.candidate
    relative = f"{timezone.localdate():%Y-%m-%d}/{candidate.pk}"
    backup = job.backup_root / relative
    # Путь записывается до переноса: если воркер аварийно завершится, файлы
    # можно будет найти по этому пути.
    Candidate.objects.filter(pk=candidate.pk).update(backup_path=relative)
    candidate.backup_path = relative
    job.backup = backup
    for unit in job.units:
        destination = backup / unit
        destination.parent.mkdir(parents=True, exist_ok=True)
        move(job.incoming / unit, destination)
    return backup


def _build(job: _Job, root: Path, album: AlbumFolder, plan: _Plan) -> _Built:
    """Собирает альбом в `.meloman-tmp`: такой же, каким он ляжет в коллекцию."""
    chosen, target = plan.chosen, plan.target
    # Обложка загружается до копирования, чтобы не копировать файлы зря, если Cover Art Archive
    # недоступен. При дополнении обложка альбома не изменяется.
    cover = None if plan.extended else job.candidate.covers.filter(is_selected=True).first()
    jpeg = cover_jpeg(cover, root) if cover else None
    picture = embedded_copy(jpeg) if jpeg and job.embed_cover else None

    images = image_cuts(root, [track.source for track in chosen.tracks])
    cuts: dict[Path, list[Cut]] = defaultdict(list)
    for track in chosen.tracks:
        destination = job.staging / target.files[track.id]
        destination.parent.mkdir(parents=True, exist_ok=True)
        part = images.get(track.id)
        if part is None:
            shutil.copy2(root / track.source.path, destination)
        else:
            cuts[part.image].append(Cut(part.start_frame, part.end_frame, destination))
    # Все треки образа — одним вызовом: при ошибке `cut_image` убирает их все сразу.
    for image, image_parts in cuts.items():
        cut_image(image, image_parts)

    tags = track_tags(job.candidate, chosen, disc_total=plan.disc_total, picture=picture)
    audio: dict[int, AudioFile] = {}
    for track in chosen.tracks:
        path = job.staging / target.files[track.id]
        write_tags(path, tags[track.id])
        audio[track.id] = read_audio(path)

    _copy_other_files(job, root, album, plan, cover)
    if jpeg:
        (job.staging / plan.album_folder / COVER_FILE).write_bytes(jpeg)
    return _Built(
        audio,
        image_cut=bool(images),
        cover=cover.source if cover else "",
        cover_embedded=picture is not None,
    )


def _copy_other_files(
    job: _Job, root: Path, album: AlbumFolder, plan: _Plan, cover: CandidateCover | None
) -> None:
    """Копирует в сборку прочие файлы папок альбома — сканы, логи, заметки — с их структурой.

    В корне папки альбома не копируются два вида файлов: любой `cover.jpg` — это имя
    всегда занимает выбранная обложка, а если её нет, то нет и такого файла — и сама
    выбранная картинка под другим именем: она станет `cover.jpg`, и две одинаковые
    картинки рядом не лежат.
    """
    if not album.path:
        # Из корня Incoming переехали одни треки, копировать нечего.
        return
    disc_folders = _disc_folders(album, plan)
    loose = _loose_folder(plan)
    staged_album = job.staging / plan.album_folder
    for unit in job.units:
        for folder, dirs, names in (root / unit).walk():
            dirs[:] = sorted(name for name in dirs if not is_service_name(name))
            for name in sorted(names):
                if (
                    is_service_name(name)
                    or PurePosixPath(name).suffix.lower() in _SKIPPED_EXTENSIONS
                ):
                    continue
                source = folder / name
                relative = PurePosixPath(source.relative_to(root).as_posix())
                inside = _inside_album(relative, album, disc_folders, loose)
                if _taken_by_cover(inside, relative, cover):
                    continue
                destination = staged_album / inside
                if destination.exists():
                    raise AddingError(
                        f"Файл «{relative}» совпал по имени с другим файлом альбома — "
                        "переименуйте его и разберите кандидата заново."
                    )
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)


def _taken_by_cover(
    inside: PurePosixPath, source: PurePosixPath, cover: CandidateCover | None
) -> bool:
    """Файл в корне папки альбома носит имя `cover.jpg` или стал выбранной обложкой."""
    if len(inside.parts) != 1:
        return False
    return inside.name.casefold() == COVER_FILE or (
        cover is not None and source.as_posix() == cover.path
    )


def _disc_folder(path: PurePosixPath, album: AlbumFolder) -> str | None:
    """Папка диска из альбома, в которой лежит файл; None — файл вне папок дисков."""
    return next((folder for folder in album.discs if path.is_relative_to(folder)), None)


def _disc_folders(album: AlbumFolder, plan: _Plan) -> dict[str, PurePosixPath]:
    """Куда в папке альбома ляжет каждая папка диска: туда же, где лягут её треки."""
    folders: dict[str, PurePosixPath] = {}
    for track in plan.chosen.tracks:
        disc = _disc_folder(PurePosixPath(track.source.path), album)
        if disc is not None and disc not in folders:
            folders[disc] = plan.target.files[track.id].parent.relative_to(plan.album_folder)
    return folders


def _loose_folder(plan: _Plan) -> PurePosixPath:
    """Куда в папке альбома ложатся файлы вне папок дисков.

    Обычно — в саму папку альбома. При дополнении туда нельзя: всё, что принёс кандидат,
    лежит в папках его дисков, поэтому такие файлы идут к первому новому диску.
    """
    if plan.extended is None:
        return PurePosixPath()
    first = min(plan.chosen.tracks, key=lambda track: track.disc_number)
    return plan.target.files[first.id].parent.relative_to(plan.album_folder)


def _inside_album(
    path: PurePosixPath,
    album: AlbumFolder,
    disc_folders: dict[str, PurePosixPath],
    loose: PurePosixPath,
) -> PurePosixPath:
    """Путь файла внутри папки альбома в коллекции: от Incoming — к папке альбома."""
    disc = _disc_folder(path, album)
    if disc is None:
        return loose / path.relative_to(album.path)
    # Если подпапок дисков в раскладке нет, диск сворачивается в папку альбома.
    return disc_folders.get(disc, PurePosixPath()) / path.relative_to(disc)


def _musicbrainz_artist_id(candidate: Candidate) -> str | None:
    """MBID нового исполнителя — если его можно уверенно взять у выбранного релиза."""
    if candidate.chosen_artist_id is not None or candidate.musicbrainz_release_id is None:
        return None
    try:
        release = get_release(str(candidate.musicbrainz_release_id))
    except MusicBrainzError:
        return None
    # Релиз может быть сборником или чужим альбомом: id берётся только у того же исполнителя.
    if not release.artist_id or release.artist.casefold() != candidate.new_artist_name.casefold():
        return None
    if Artist.objects.filter(musicbrainz_id=release.artist_id).exists():
        return None
    return release.artist_id


def _place(job: _Job, plan: _Plan) -> None:
    """Ставит готовое на место в коллекции переименованиями.

    Новый альбом встаёт одним переименованием, а заменяемый перед этим уходит в корзину.
    При дополнении каждый новый диск встаёт отдельным переименованием, а старые треки
    из корня папки альбома сначала уезжают в подпапки своих дисков — иначе новые диски
    лежали бы рядом с ними вперемешку.
    """
    job.destination = job.collection / plan.album_folder
    staged = job.staging / plan.album_folder
    if plan.replaced is not None:
        _trash_old_album(job, plan.replaced)
    if plan.extended is None:
        job.destination.parent.mkdir(parents=True, exist_ok=True)
        pairs = [(staged, job.destination)]
    else:
        _move_old_tracks_to_discs(job, plan.extended)
        pairs = [(entry, job.destination / entry.name) for entry in sorted(staged.iterdir())]
    for source, destination in pairs:
        move(source, destination)
        job.placed.append(destination)


def _trash_old_album(job: _Job, album: Album) -> None:
    """Уносит папку заменяемого альбома в корзину; если её уже нет, переносить нечего."""
    in_trash = move_album_to_trash(album)
    if in_trash is not None:
        job.trashed = (job.collection / album.path, job.trash_root / in_trash)


def _move_old_tracks_to_discs(job: _Job, album: Album) -> None:
    """Переносит треки, лежащие прямо в папке альбома, в подпапки их дисков.

    Прочие файлы старого альбома — обложка, сканы, логи — остаются где были.
    """
    folder = PurePosixPath(album.path)
    for track in album.tracks.all():
        old = PurePosixPath(track.path)
        if old.parent != folder:
            continue
        new = folder / f"CD{track.disc_number}" / old.name
        (job.collection / new).parent.mkdir(exist_ok=True)
        move(job.collection / old, job.collection / new)
        job.relocated[str(old)] = str(new)


def _register(job: _Job, plan: _Plan, built: _Built, musicbrainz_id: str | None) -> None:
    """Записывает альбом и треки в базу и закрывает кандидата — одной транзакцией."""
    with transaction.atomic():
        if plan.extended is not None:
            album = _extend_album(job, plan.extended, plan)
        else:
            if plan.replaced is not None:
                _mark_trashed(job, plan.replaced)
            album = _create_album(job, plan, built, musicbrainz_id)
        _tracks(album, album.artist, plan, built)
        finish_adding(job.candidate, album)


def _mark_trashed(job: _Job, album: Album) -> None:
    """Помечает старый альбом удалённым.

    Делается до записи нового: у двух активных альбомов не может совпадать
    ни папка, ни издание.
    """
    candidate = job.candidate
    album.deleted_at = timezone.now()
    album.deleted_by = candidate.finished_by
    album.trash_path = job.trash_path
    album.save(update_fields=["deleted_at", "deleted_by", "trash_path", "updated_at"])
    if album.trash_path:
        message = f"Альбом заменён и перенесён в корзину: «{album.trash_path}»."
    else:
        message = "Альбом заменён. Его папки в коллекции уже не было, в корзину ничего не попало."
    record(
        JournalAction.TRASH,
        target=album,
        message=message,
        details={"path": album.path, "trash_path": album.trash_path, "candidate": candidate.pk},
    )


def _create_album(job: _Job, plan: _Plan, built: _Built, musicbrainz_id: str | None) -> Album:
    """Записывает исполнителя и новый альбом."""
    candidate, chosen = job.candidate, plan.chosen
    path = str(plan.album_folder)
    artist, reused = _artist(candidate, musicbrainz_id)
    _alias(candidate, artist)
    quality = album_quality(list(built.audio.values()))
    album = Album.objects.create(
        artist=artist,
        title=chosen.album,
        year=chosen.year,
        genre=chosen.genre,
        edition=chosen.edition,
        release_year=chosen.release_year,
        country=chosen.country,
        label=chosen.label,
        catalog_number=chosen.catalog_number,
        quality=quality.label if quality else "",
        disc_total=plan.disc_total,
        musicbrainz_release_id=candidate.musicbrainz_release_id,
        path=path,
        has_cover=bool(built.cover),
        cover_embedded=built.cover_embedded,
        added_by=candidate.finished_by,
    )
    message = f"Альбом добавлен в коллекцию: «{path}»."
    if reused:
        message += f" Исполнитель «{artist}» уже появился в словаре — альбом записан ему."
    record(
        JournalAction.CREATE,
        target=album,
        message=message,
        details={
            "path": path,
            "backup": candidate.backup_path,
            "image_cut": built.image_cut,
            "cover": built.cover,
            "cover_embedded": built.cover_embedded,
            "duplicate_decision": candidate.duplicate_decision,
            "candidate": candidate.pk,
        },
    )
    return album


def _extend_album(job: _Job, album: Album, plan: _Plan) -> Album:
    """Дополняет альбом: число дисков и пути треков, переехавших в подпапки дисков."""
    candidate = job.candidate
    album.disc_total = plan.disc_total
    album.save(update_fields=["disc_total", "updated_at"])
    moved = list(album.tracks.filter(path__in=job.relocated.keys()))
    for track in moved:
        track.path = job.relocated[track.path]
    Track.objects.bulk_update(moved, ["path"])
    discs = sorted({track.disc_number for track in plan.chosen.tracks})
    word = "диском" if len(discs) == 1 else "дисками"
    record(
        JournalAction.UPDATE,
        target=album,
        message=f"Альбом дополнен {word} {', '.join(str(disc) for disc in discs)}.",
        details={
            "path": album.path,
            "discs": discs,
            "disc_total": plan.disc_total,
            "moved_tracks": len(moved),
            "backup": candidate.backup_path,
            "candidate": candidate.pk,
        },
    )
    return album


def _artist(candidate: Candidate, musicbrainz_id: str | None) -> tuple[Artist, bool]:
    """Исполнитель альбома: выбранный, новый или тот, что за это время появился в словаре.

    Returns:
        Исполнитель и признак «такой уже появился, пока альбом добавлялся».
    """
    if candidate.chosen_artist is not None:
        return candidate.chosen_artist, False
    name, disambiguation = candidate.new_artist_name, candidate.new_artist_disambiguation
    existing = Artist.objects.active().filter(name__iexact=name, disambiguation=disambiguation)
    if (found := existing.first()) is not None:
        return found, True
    artist = Artist.objects.create(
        name=name, disambiguation=disambiguation, musicbrainz_id=musicbrainz_id
    )
    record(
        JournalAction.CREATE,
        target=artist,
        message=f"Исполнитель «{artist}» добавлен в словарь вместе с альбомом.",
        details={"candidate": candidate.pk, "musicbrainz_id": musicbrainz_id},
    )
    return artist, False


def _alias(candidate: Candidate, artist: Artist) -> None:
    """Запоминает написание из файлов как псевдоним, если словарь его ещё не знает."""
    spelling = candidate.detected_artist.strip()
    if not spelling:
        return
    known = {artist.name_key, *artist.aliases.values_list("name_key", flat=True)}
    # «BEATLES» и «The Beatles» дают один ключ, псевдоним для них не требуется.
    if artist_key(spelling) in known:
        return
    owner = ArtistAlias.objects.filter(name__iexact=spelling).select_related("artist").first()
    if owner is not None:
        record(
            JournalAction.ERROR,
            target=artist,
            message=(
                f"Псевдоним «{spelling}» не добавлен: так уже записан исполнитель "
                f"«{owner.artist}». Проверьте словарь."
            ),
            details={"candidate": candidate.pk, "alias": spelling},
        )
        return
    alias = ArtistAlias.objects.create(artist=artist, name=spelling)
    record(
        JournalAction.CREATE,
        target=alias,
        message=f"Псевдоним «{spelling}» добавлен исполнителю «{artist}».",
        details={"candidate": candidate.pk},
    )


def _tracks(album: Album, artist: Artist, plan: _Plan, built: _Built) -> None:
    """Записывает треки по готовым файлам и исполнителей треков."""
    chosen = plan.chosen
    rows = []
    for track in chosen.tracks:
        audio = built.audio[track.id]
        rows.append(
            Track(
                album=album,
                disc_number=track.disc_number,
                track_number=plan.numbers[track.id],
                title=track.title,
                artist_display=track.artist or chosen.artist,
                genre=track.genre or chosen.genre,
                path=str(plan.target.files[track.id]),
                duration_ms=audio.duration_ms,
                format=audio.format,
                sample_rate=audio.sample_rate,
                bit_depth=audio.bit_depth,
                bitrate=audio.bitrate,
                channels=audio.channels,
                file_size=audio.file_size,
            )
        )
    Track.objects.bulk_create(rows)

    credited: dict[str, Artist | None] = {}
    links: list[TrackArtist] = []
    for row, track in zip(rows, chosen.tracks, strict=True):
        links.append(TrackArtist(track=row, artist=artist, position=0))
        if track.artist not in credited:
            found = find_in_dictionary(track.artist).artist if track.artist else None
            credited[track.artist] = found if found and found.pk != artist.pk else None
        if (other := credited[track.artist]) is not None:
            links.append(TrackArtist(track=row, artist=other, position=1))
    TrackArtist.objects.bulk_create(links)


def _request_rescan() -> None:
    """Просит LMS обновить библиотеку; сбой не отменяет добавленный альбом."""
    try:
        request_lms_rescan()
    except Exception:
        logger.exception("Не удалось поставить в очередь обновление LMS")


def _clean_up(job: _Job, backup: Path) -> None:
    """После удачного добавления: убирает бэкап, остатки сборки и опустевшие папки Incoming."""
    if not _remove_backup(job, backup):
        return
    try:
        with suppress(FileNotFoundError):
            shutil.rmtree(job.staging)
        with suppress(OSError):
            (job.collection / STAGING_FOLDER).rmdir()
        for unit in job.units:
            _tidy(job.incoming / unit, job.incoming)
    except OSError:
        # Альбом уже добавлен, пустая папка в Incoming на результат не влияет.
        logger.warning("Не удалось убрать остатки после добавления", exc_info=True)


def _remove_backup(job: _Job, backup: Path) -> bool:
    """Удаляет бэкап и очищает путь к нему. Не вышло — запись в журнале, где он лежит."""
    candidate = job.candidate
    try:
        with suppress(FileNotFoundError):
            shutil.rmtree(backup)
        _tidy(backup, job.backup_root)
    except OSError as e:
        logger.exception("Не удалось удалить бэкап %s", backup)
        record(
            JournalAction.ERROR,
            target=candidate,
            message=(
                f"Альбом добавлен, но бэкап «{backup}» удалить не удалось: "
                f"{e.strerror or e}. Папку можно удалить вручную."
            ),
            details={"backup": candidate.backup_path},
        )
        return False
    Candidate.objects.filter(pk=candidate.pk).update(backup_path="")
    return True


def _tidy(path: Path, root: Path) -> None:
    """Убирает опустевшие папки выше `path`; папка выше могла исчезнуть вместе с соседней."""
    if path.parent.exists():
        remove_empty_parents(path, root)


def _explain(error: Exception, candidate: Candidate) -> str:
    """Причина неудачи словами для человека; о неожиданных ошибках пишет в лог."""
    if isinstance(error, SoftTimeLimitExceeded):
        return "Добавление не уложилось в отведённое время и было прервано."
    if isinstance(error, _HUMAN_ERRORS):
        return str(error)
    logger.error("Не удалось добавить кандидата %s", candidate.pk, exc_info=error)
    if isinstance(error, OSError):
        where = f" («{error.filename}»)" if error.filename else ""
        return f"Ошибка при работе с файлами: {error.strerror or error}{where}."
    if isinstance(error, DatabaseError):
        return (
            "Альбом не записался в базу — возможно, такой исполнитель или альбом уже есть. "
            "Подробности в логе сервиса."
        )
    return "Неожиданная ошибка — подробности в логе сервиса."


def _roll_back(job: _Job, reason: str) -> None:
    """Отменяет добавление: коллекция и Incoming как были, кандидат — к человеку.

    Каждый шаг откатывается отдельно, и сбой одного не мешает остальным и не прячет
    исходную причину: что не вышло, дописывается к сообщению.
    """
    candidate = job.candidate
    notes: list[str] = []
    try:
        _discard_build(job)
    except Exception:
        logger.exception("Не удалось убрать недоделанный альбом кандидата %s", candidate.pk)
        left = next((path for path in job.placed if path.exists()), job.staging)
        notes.append(f"Недоделанные файлы не удалось убрать — удалите папку «{left}» вручную.")
    try:
        _restore_old(job)
    except Exception:
        logger.exception("Не удалось вернуть старые файлы альбома, кандидат %s", candidate.pk)
        where = job.trashed[1] if job.trashed else job.destination
        notes.append(
            f"Старые файлы альбома не вернулись на место — проверьте «{where}» "
            "и верните их вручную."
        )
    try:
        _return_sources(job)
    except Exception:
        logger.exception("Не удалось вернуть файлы кандидата %s из бэкапа", candidate.pk)
        notes.append(
            f"Исходные файлы остались в бэкапе «{job.backup}» — верните их в Incoming вручную."
        )
    else:
        Candidate.objects.filter(pk=candidate.pk).update(backup_path="")
    reason = reason if reason.endswith((".", "!", "?")) else f"{reason}."
    fail_adding(candidate, " ".join([reason, *notes]))


def _discard_build(job: _Job) -> None:
    """Убирает недоделанное: готовое из коллекции и сборку."""
    for placed in job.placed:
        # Сначала папка переименовывается за пределы коллекции, чтобы медиасервер не увидел её
        # удалённой наполовину.
        outside = job.staging / placed.relative_to(job.collection)
        outside.parent.mkdir(parents=True, exist_ok=True)
        move(placed, outside)
    with suppress(FileNotFoundError):
        shutil.rmtree(job.staging)
    with suppress(OSError):
        (job.collection / STAGING_FOLDER).rmdir()
    if job.destination is not None:
        # Папка исполнителя могла появиться ради этого альбома.
        _tidy(job.destination, job.collection)


def _restore_old(job: _Job) -> None:
    """Возвращает старые файлы альбома: папку из корзины, треки из подпапок дисков."""
    if job.trashed is not None:
        original, in_trash = job.trashed
        original.parent.mkdir(parents=True, exist_ok=True)
        move(in_trash, original)
        job.trashed = None
        _tidy(in_trash, job.trash_root)
    for old, new in job.relocated.items():
        move(job.collection / new, job.collection / old)
        # Подпапку диска создали ради этого переноса.
        with suppress(OSError):
            (job.collection / new).parent.rmdir()


def _return_sources(job: _Job) -> None:
    """Возвращает исходные папки из бэкапа в Incoming и удаляет бэкап."""
    backup = job.backup
    if backup is None or not backup.exists():
        return
    _restore(backup, job.incoming)
    shutil.rmtree(backup)
    _tidy(backup, job.backup_root)


def _restore(source: Path, destination: Path) -> None:
    """Возвращает содержимое бэкапа на места; общие папки сливаются, файлы не заменяются."""
    destination.mkdir(parents=True, exist_ok=True)
    for entry in sorted(source.iterdir()):
        target = destination / entry.name
        if entry.is_dir() and target.is_dir():
            _restore(entry, target)
        else:
            move(entry, target)
