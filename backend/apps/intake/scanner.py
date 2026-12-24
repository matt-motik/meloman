"""Сканирование Incoming: найденные папки альбомов становятся кандидатами.

Что делается с папкой, для которой кандидат уже есть:

- содержимое не менялось — ничего;
- изменилось, кандидат ещё не в работе — разбирается заново с чистого листа;
- изменилось у кандидата в работе — только предупреждение: правки принимающего
  не пропадают без его ведома, повторный разбор он запускает сам;
- папка пропала — кандидат отклоняется с пояснением.

Кандидата, который добавляется в коллекцию, сканер не трогает: его файлы в это
время сами уходят из Incoming, а итог добавления ставит задача добавления.
"""

import logging
import time
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path

from django.db import DatabaseError, transaction
from django.utils import timezone

from apps.audit.journal import record
from apps.audit.models import JournalAction
from apps.core.models import ServiceSettings
from apps.intake.incoming import AlbumFolder, WalkProblem, walk
from apps.intake.issues import IssueCode, has_errors, warning
from apps.intake.models import CLOSED_STATUSES, Candidate, CandidateStatus
from apps.users.models import User

logger = logging.getLogger(__name__)

# Кандидаты в этих статусах при изменении папки разбираются заново.
REPARSE_STATUSES = (
    CandidateStatus.NEW,
    CandidateStatus.ANALYZING,
    CandidateStatus.READY,
    CandidateStatus.ERROR,
)


class Outcome(StrEnum):
    """Что произошло с папкой альбома при сканировании."""

    NEW = "new"
    CHANGED = "changed"
    UNCHANGED = "unchanged"
    WRITING = "writing"


@dataclass
class ScanSummary:
    """Итоги сканирования — для журнала и ответа API."""

    new: int = 0
    changed: int = 0
    unchanged: int = 0
    writing: int = 0
    vanished: int = 0
    errors: list[dict[str, str]] = field(default_factory=list)

    def count(self, outcome: Outcome) -> None:
        """Учитывает одну папку."""
        setattr(self, outcome, getattr(self, outcome) + 1)

    def message(self) -> str:
        """Итоги одной строкой для журнала."""
        return (
            f"Сканирование Incoming: новых {self.new}, изменилось {self.changed}, "
            f"без изменений {self.unchanged}, ещё пишутся {self.writing}, "
            f"пропало {self.vanished}, ошибок {len(self.errors)}."
        )


def scan(user: User | None = None) -> ScanSummary | None:
    """Обходит Incoming и приводит кандидатов в соответствие с папками.

    Args:
        user: Кто запустил сканирование; None — расписание.

    Returns:
        Итоги или None, если папки Incoming нет (например, том NAS не смонтирован).
    """
    service = ServiceSettings.load()
    root = Path(service.incoming_path)
    if not root.is_dir():
        record(
            JournalAction.ERROR,
            user=user,
            message=f"Сканирование не выполнено: папка Incoming не найдена — {root}",
        )
        return None

    albums, problems = walk(root)
    summary = ScanSummary(errors=[{"path": p.path, "message": p.message} for p in problems])
    settled_before = time.time() - service.settle_minutes * 60
    open_candidates = {c.path: c for c in Candidate.objects.exclude(status__in=CLOSED_STATUSES)}

    for album in albums:
        try:
            with transaction.atomic():
                outcome = _sync(album, open_candidates.get(album.path), settled_before)
        except (DatabaseError, OSError) as e:
            logger.exception("Сканирование: ошибка на папке %s", album.path)
            summary.errors.append({"path": album.path, "message": str(e)})
        else:
            summary.count(outcome)

    summary.vanished = _close_vanished(open_candidates, albums, problems)
    record(JournalAction.SCAN, user=user, message=summary.message(), details=asdict(summary))
    return summary


def _sync(album: AlbumFolder, candidate: Candidate | None, settled_before: float) -> Outcome:
    if album.has_partial or album.changed_at > settled_before:
        return Outcome.WRITING
    fingerprint = album.fingerprint
    status = CandidateStatus.ERROR if has_errors(album.issues) else CandidateStatus.NEW

    if candidate is None:
        Candidate.objects.create(
            path=album.path,
            source=album.source,
            fingerprint=fingerprint,
            status=status,
            parse_errors=album.issues,
        )
        return Outcome.NEW
    if candidate.fingerprint == fingerprint or candidate.status == CandidateStatus.ADDING:
        return Outcome.UNCHANGED

    if candidate.status not in REPARSE_STATUSES:
        # Отпечаток не обновляется: предупреждение остаётся до повторного разбора кандидата.
        if any(issue["code"] == IssueCode.FOLDER_CHANGED for issue in candidate.parse_errors):
            return Outcome.UNCHANGED
        candidate.parse_errors.append(
            warning(
                IssueCode.FOLDER_CHANGED,
                "Содержимое папки изменилось после разбора — запустите разбор заново.",
                album.path,
            )
        )
        candidate.save(update_fields=["parse_errors", "updated_at"])
        return Outcome.CHANGED

    candidate.fingerprint = fingerprint
    candidate.status = status
    candidate.parse_errors = album.issues
    candidate.analysis_attempts = 0
    candidate.save(
        update_fields=["fingerprint", "status", "parse_errors", "analysis_attempts", "updated_at"]
    )
    return Outcome.CHANGED


def _close_vanished(
    open_candidates: dict[str, Candidate], albums: list[AlbumFolder], problems: list[WalkProblem]
) -> int:
    """Отклоняет кандидатов, чьих папок больше нет. Возвращает, сколько отклонено."""
    owner = {folder: album.path for album in albums for folder in album.folders}
    unreadable = [p.path for p in problems]
    closed = 0
    for path, candidate in open_candidates.items():
        if candidate.status == CandidateStatus.ADDING:
            continue
        if owner.get(path) == path or _inside_any(path, unreadable):
            continue
        if path in owner:
            comment = f"Папка вошла в многодисковый альбом «{owner[path]}»."
        else:
            comment = "Папка удалена из Incoming."
        candidate.status = CandidateStatus.REJECTED
        candidate.finished_at = timezone.now()
        candidate.resolution_comment = comment
        candidate.save(update_fields=["status", "finished_at", "resolution_comment", "updated_at"])
        record(JournalAction.CANDIDATE_REJECT, target=candidate, message=comment)
        closed += 1
    return closed


def _inside_any(path: str, folders: list[str]) -> bool:
    # Папку, которую не удалось прочитать, нельзя считать пропавшей вместе с содержимым.
    return any(not f or path == f or path.startswith(f"{f}/") for f in folders)
