"""Куда кандидат ляжет в коллекции: папка альбома, файлы треков и что этому мешает.

Раскладка считается при подтверждении, а не в фоновой задаче: если шаблон не подходит
или место занято, человек должен узнать об этом сразу, а не из журнала ошибок.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from apps.catalog.layout import AlbumValues, Layout, LayoutError, TrackValues, build_layout
from apps.catalog.models import DSD_FORMATS, LOSSY_FORMATS, Album, AudioFormat
from apps.catalog.quality import FileQuality, QualityItem, album_quality
from apps.core.models import ServiceSettings
from apps.intake.chosen import ChosenAlbum, ChosenTrack, chosen_album
from apps.intake.models import Candidate, DuplicateDecision

FLAC_EXTENSION = ".flac"


@dataclass
class Target:
    """Куда ляжет кандидат.

    Attributes:
        album_folder: Папка альбома относительно коллекции; None, если её не построить.
        files: Путь каждого трека относительно коллекции по ID трека кандидата.
        quality: Качество будущих файлов: образ с CUE после нарезки станет FLAC.
        problems: Причины, по которым альбом нельзя добавить; пусто — можно.
        image_problem: Образ с CUE, который нельзя нарезать без перекодирования
            (DSD или lossy): сообщение для человека, раскладка не строится.
    """

    album_folder: PurePosixPath | None = None
    files: dict[int, PurePosixPath] = field(default_factory=dict)
    quality: str = ""
    problems: list[str] = field(default_factory=list)
    image_problem: str | None = None


def image_problem(chosen: ChosenAlbum) -> str | None:
    """Почему образ с CUE нельзя нарезать; None — образов нет или они нарезаются.

    Нарезка точная только у образов без потерь: DSD и lossy пришлось бы
    перекодировать, а это испортит звук.

    Args:
        chosen: Итоговые значения кандидата.

    Returns:
        Сообщение для человека.
    """
    images = _image_ids(chosen.tracks)
    advice = "положите альбом файлами по трекам или отклоните."
    for track in chosen.tracks:
        if track.id not in images:
            continue
        if track.source.format in DSD_FORMATS:
            return f"Образ DSD с CUE нельзя нарезать без перекодирования — {advice}"
        if track.source.format in LOSSY_FORMATS:
            name = AudioFormat(track.source.format).label
            return f"Образ {name} с CUE нельзя точно нарезать без перекодирования — {advice}"
    return None


def candidate_target(candidate: Candidate, chosen: ChosenAlbum | None = None) -> Target:
    """Строит раскладку кандидата и проверяет, свободно ли место.

    Образ с CUE нарежется на FLAC, остальные треки сохранят формат. Образ, который
    нельзя нарезать без потерь, раскладки не получает — только `image_problem`.
    Диски уходят в подпапки, если их больше одного или кандидат дополняет альбом.
    «Дополнить» не строит папку альбома по шаблону, а кладёт новые диски в папку
    того альбома, который дополняют.

    Args:
        candidate: Кандидат; решение по похожему альбому берётся из него.
        chosen: Итоговые значения кандидата, если они уже собраны.

    Returns:
        Раскладка. Ошибка шаблона и занятое место попадают в `problems`, а не вылетают.
    """
    chosen = chosen or chosen_album(candidate)
    if problem := image_problem(chosen):
        return Target(image_problem=problem)

    quality = expected_quality(chosen)

    decision, duplicate = candidate.duplicate_decision, candidate.duplicate_album
    extended = duplicate if decision == DuplicateDecision.EXTEND else None
    replaced = duplicate if decision == DuplicateDecision.REPLACE else None
    service = ServiceSettings.load()
    discs = {track.disc_number for track in chosen.tracks}
    try:
        layout = build_layout(
            service.folder_template,
            AlbumValues(
                artist=chosen.artist,
                album=chosen.album,
                year=chosen.year,
                edition=chosen.edition,
                quality=quality,
                genre=chosen.genre,
            ),
            [
                TrackValues(track.disc_number, track.track_number, track.title, extension)
                for track, (_, extension) in zip(chosen.tracks, _expected(chosen), strict=True)
            ],
            disc_folders=len(discs) > 1 or extended is not None,
            album_folder=PurePosixPath(extended.path) if extended else None,
        )
    except LayoutError as error:
        return Target(quality=quality, problems=[str(error)])

    collection = Path(service.collection_path)
    return Target(
        album_folder=layout.album_folder,
        files={track.id: path for track, path in zip(chosen.tracks, layout.files, strict=True)},
        quality=quality,
        problems=(
            _occupied_discs(layout, collection)
            if extended
            else _occupied_folder(layout, collection, replaced)
        ),
    )


def expected_quality(chosen: ChosenAlbum) -> str:
    """Качество альбома, каким оно будет в коллекции: образ с CUE после нарезки — FLAC.

    Args:
        chosen: Итоговые значения кандидата.

    Returns:
        Запись вроде «FLAC 16-44»; пусто, если у кандидата нет треков.
    """
    result = album_quality([item for item, _ in _expected(chosen)])
    return result.label if result else ""


def _image_ids(tracks: Sequence[ChosenTrack]) -> set[int]:
    """Треки образа: несколько треков делят один файл (большой файл и CUE)."""
    counts = Counter(track.source.path for track in tracks)
    return {track.id for track in tracks if counts[track.source.path] > 1}


def _expected(chosen: ChosenAlbum) -> list[tuple[QualityItem, str]]:
    """Каким станет файл каждого трека: его качество и расширение."""
    images = _image_ids(chosen.tracks)
    return [_expected_file(track, track.id in images) for track in chosen.tracks]


def _expected_file(track: ChosenTrack, image: bool) -> tuple[QualityItem, str]:
    audio = track.source
    if image:
        # Образ режется на FLAC той же частоты и разрядности. Образы DSD и lossy
        # приёмка не пропускает, так что их «качество» здесь ни на что не влияет.
        return FileQuality(AudioFormat.FLAC, audio.sample_rate, audio.bit_depth), FLAC_EXTENSION
    return audio, PurePosixPath(audio.path).suffix.lower()


def _occupied_folder(layout: Layout, collection: Path, replaced: Album | None) -> list[str]:
    folder = str(layout.album_folder)
    # Заменяемый альбом сначала уйдёт в корзину, его место освободится.
    if replaced is not None and replaced.path == folder:
        return []
    on_disk = (collection / layout.album_folder).exists()
    if not on_disk and not Album.objects.active().filter(path=folder).exists():
        return []
    if replaced is not None:
        advice = "Укажите другое издание."
    else:
        advice = "Укажите издание или выберите «заменить»."
    return [f"Папка «{folder}» в коллекции уже есть — файлы не сливаются. {advice}"]


def _occupied_discs(layout: Layout, collection: Path) -> list[str]:
    """Что из нового уже лежит в папке альбома: диск целиком или отдельный файл."""
    entries: dict[PurePosixPath, str] = {}
    for path in layout.files:
        first = path.relative_to(layout.album_folder).parts[0]
        entry = layout.album_folder / first
        entries[entry] = "Папка" if entry != path else "Файл"
    return [
        f"{kind} «{entry}» в коллекции уже есть — «Дополнить» не заменяет и не сливает файлы."
        for entry, kind in entries.items()
        if (collection / entry).exists()
    ]
