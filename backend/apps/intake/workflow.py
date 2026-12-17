"""Переходы кандидата между статусами приёмки.

Каждый переход — одна функция: проверить права, статус и чей кандидат,
перевести его условным UPDATE и записать в журнал. Условие в UPDATE
(`filter(status=…)`) закрывает гонку: если двое одновременно берут одного
кандидата, строку обновит только первый, второй получит `WrongStatusError`.

Ошибки переходов не знают про HTTP: API превращает `WrongStatusError` в 409,
`NotAllowedError` — в 403. Здесь же живут и остальные переходы приёмки —
подтверждение, отклонение, повторный разбор.
"""

from django.db import transaction
from django.utils import timezone

from apps.audit.journal import record
from apps.audit.models import JournalAction
from apps.intake.models import Candidate, CandidateStatus
from apps.users.models import User

# Из этих статусов отклонить и разобрать заново может любой с правом: кандидат
# ни у кого не в работе. Кандидата в работе — только тот, кто его взял.
OPEN_STATUSES = (CandidateStatus.READY, CandidateStatus.ERROR)
PARSING_STATUSES = (CandidateStatus.NEW, CandidateStatus.ANALYZING)


class TransitionError(Exception):
    """Переход невозможен; сообщение — для человека."""


class WrongStatusError(TransitionError):
    """Кандидат не в том статусе: его уже взяли, вернули или закрыли."""


class NotAllowedError(TransitionError):
    """Нет права или кандидат в работе у другого человека."""


def take(candidate: Candidate, user: User) -> Candidate:
    """Берёт кандидата в работу: пока он у этого человека, другие его не правят.

    Args:
        candidate: Кандидат, готовый к проверке.
        user: Кто берёт.

    Returns:
        Кандидат после перехода.

    Raises:
        NotAllowedError: Нет права брать кандидатов в работу.
        WrongStatusError: Кандидат не готов к проверке или его уже взяли.
    """
    if not user.has_perm("intake.take_candidate"):
        raise NotAllowedError("Нет права брать кандидатов в работу.")
    now = timezone.now()
    taken = Candidate.objects.filter(pk=candidate.pk, status=CandidateStatus.READY).update(
        status=CandidateStatus.IN_PROGRESS, taken_by=user, taken_at=now, updated_at=now
    )
    candidate.refresh_from_db()
    if not taken:
        raise WrongStatusError(_cannot_take(candidate))
    record(JournalAction.CANDIDATE_TAKE, user=user, target=candidate, message="Взят в работу.")
    return candidate


def return_to_queue(candidate: Candidate, user: User, comment: str = "") -> Candidate:
    """Возвращает кандидата из работы в очередь.

    Свой кандидат возвращает тот, кто его взял; чужой — только владелец.
    Выбор, сделанный в карточке, сохраняется: следующий продолжит с того же места.

    Args:
        candidate: Кандидат в работе.
        user: Кто возвращает.
        comment: Пояснение — например, почему владелец забрал чужого кандидата.

    Returns:
        Кандидат после перехода.

    Raises:
        NotAllowedError: Чужой кандидат без права возвращать чужих или нет права работать с ним.
        WrongStatusError: Кандидат не в работе или его состояние уже поменяли.
    """
    candidate.refresh_from_db()
    if candidate.status != CandidateStatus.IN_PROGRESS:
        if candidate.status in PARSING_STATUSES and candidate.taken_by_id is not None:
            raise WrongStatusError(_REPARSING)
        raise WrongStatusError("Вернуть в очередь можно только кандидата в работе.")
    holder = candidate.taken_by
    own = holder is not None and holder.pk == user.pk
    if own and not user.has_perm("intake.take_candidate"):
        raise NotAllowedError("Нет права работать с кандидатами.")
    if not own and not user.has_perm("intake.release_any_candidate"):
        raise NotAllowedError(
            f"Кандидат в работе у {_name(holder)} — вернуть его может тот, кто взял, или владелец."
        )

    now = timezone.now()
    returned = Candidate.objects.filter(
        pk=candidate.pk, status=CandidateStatus.IN_PROGRESS, taken_by=holder
    ).update(status=CandidateStatus.READY, taken_by=None, taken_at=None, updated_at=now)
    candidate.refresh_from_db()
    if not returned:
        raise WrongStatusError(
            "Кандидата уже вернули или с ним что-то сделали — обновите карточку."
        )

    details: dict[str, str] = {"comment": comment} if comment else {}
    if own:
        message = "Возвращён в очередь."
    else:
        message = f"Возвращён в очередь владельцем, был в работе у {_name(holder)}."
        details["taken_by"] = _name(holder)
    record(
        JournalAction.CANDIDATE_RELEASE,
        user=user,
        target=candidate,
        message=message,
        details=details,
    )
    return candidate


def ensure_editable(candidate: Candidate, user: User) -> None:
    """Проверяет, что человек может править кандидата: он в работе и именно у него.

    Args:
        candidate: Кандидат.
        user: Кто правит.

    Raises:
        NotAllowedError: Нет права работать с кандидатами или кандидат у другого человека.
        WrongStatusError: Кандидат не в работе.
    """
    if not user.has_perm("intake.take_candidate"):
        raise NotAllowedError("Нет права работать с кандидатами.")
    if candidate.status in PARSING_STATUSES and candidate.taken_by_id == user.pk:
        raise WrongStatusError(_REPARSING)
    if candidate.status != CandidateStatus.IN_PROGRESS:
        raise WrongStatusError(
            "Править можно только кандидата в работе, "
            f"а этот — «{candidate.get_status_display()}». Сначала возьмите его в работу."
        )
    if candidate.taken_by_id != user.pk:
        raise NotAllowedError(
            f"Кандидат в работе у {_name(candidate.taken_by)} — править его может только тот, "
            "кто взял."
        )


def reparse(candidate: Candidate, user: User) -> Candidate:
    """Отправляет кандидата на повторный разбор.

    Кандидат в работе остаётся за тем, кто его взял: после разбора он снова
    «в работе» у того же человека. Выбор по полям альбома, исполнитель
    и решение по похожему альбому переживают разбор; свои значения полей
    трека — нет: треки собираются заново.

    Args:
        candidate: Кандидат, готовый к проверке, с ошибкой разбора или в работе.
        user: Кто запускает разбор.

    Returns:
        Кандидат в статусе «новый»; разбор уже стоит в очереди.

    Raises:
        NotAllowedError: Нет права или кандидат в работе у другого человека.
        WrongStatusError: Кандидат разбирается, добавляется или уже закрыт.
    """
    if not user.has_perm("intake.take_candidate"):
        raise NotAllowedError("Нет права работать с кандидатами.")
    candidate.refresh_from_db()
    _ensure_own_or_open(candidate, user, "Разобрать заново")
    if not _move(candidate, status=CandidateStatus.NEW, analysis_attempts=0):
        raise WrongStatusError(_CHANGED)
    record(
        JournalAction.CANDIDATE_REPARSE,
        user=user,
        target=candidate,
        message="Отправлен на повторный разбор.",
    )
    # Здесь, а не наверху: задачи импортируют разбор, а разбор — этот модуль.
    from apps.intake.tasks import analyze_candidate

    transaction.on_commit(lambda: analyze_candidate.delay(candidate.pk))
    return candidate


def reject(candidate: Candidate, user: User, comment: str = "") -> Candidate:
    """Отклоняет кандидата; его папка уходит из Incoming в корзину.

    Папку переносит фоновая задача — после того как отклонение записано.
    Останься папка на месте, следующее сканирование сделало бы её новым кандидатом.

    Args:
        candidate: Кандидат, готовый к проверке, с ошибкой разбора или в работе.
        user: Кто отклоняет.
        comment: Почему.

    Returns:
        Отклонённый кандидат.

    Raises:
        NotAllowedError: Нет права или кандидат в работе у другого человека.
        WrongStatusError: Кандидат разбирается, добавляется или уже закрыт.
    """
    if not user.has_perm("intake.finish_candidate"):
        raise NotAllowedError("Нет права принимать и отклонять кандидатов.")
    candidate.refresh_from_db()
    _ensure_own_or_open(candidate, user, "Отклонить")
    rejected = _move(
        candidate,
        status=CandidateStatus.REJECTED,
        finished_by=user,
        finished_at=timezone.now(),
        resolution_comment=comment,
    )
    if not rejected:
        raise WrongStatusError(_CHANGED)
    record(
        JournalAction.CANDIDATE_REJECT,
        user=user,
        target=candidate,
        message=f"Отклонён: {comment}" if comment else "Отклонён.",
        details={"comment": comment} if comment else {},
    )
    from apps.intake.tasks import move_rejected

    transaction.on_commit(lambda: move_rejected.delay(candidate.pk))
    return candidate


def _ensure_own_or_open(candidate: Candidate, user: User, action: str) -> None:
    """Ни у кого не в работе — можно любому с правом; в работе — только взявшему."""
    if candidate.status in OPEN_STATUSES:
        return
    if candidate.status == CandidateStatus.IN_PROGRESS:
        if candidate.taken_by_id != user.pk:
            raise NotAllowedError(
                f"Кандидат в работе у {_name(candidate.taken_by)} — {action.lower()} его "
                "может только тот, кто взял."
            )
        return
    if candidate.status in PARSING_STATUSES:
        raise WrongStatusError("Кандидат сейчас разбирается — дождитесь окончания разбора.")
    if candidate.status == CandidateStatus.ADDING:
        raise WrongStatusError("Альбом уже добавляется в коллекцию.")
    raise WrongStatusError(
        f"{action} можно только открытого кандидата, а этот уже «{candidate.get_status_display()}»."
    )


def _move(candidate: Candidate, **changes: object) -> bool:
    """Условный переход: строка меняется, только если её никто не тронул после чтения."""
    moved = Candidate.objects.filter(
        pk=candidate.pk, status=candidate.status, taken_by_id=candidate.taken_by_id
    ).update(updated_at=timezone.now(), **changes)
    candidate.refresh_from_db()
    return bool(moved)


_REPARSING = "Кандидат разбирается заново — подождите окончания разбора."
_CHANGED = "С кандидатом уже что-то сделали — обновите карточку."


def _cannot_take(candidate: Candidate) -> str:
    if candidate.status == CandidateStatus.IN_PROGRESS:
        return f"Кандидат уже в работе у {_name(candidate.taken_by)}."
    return (
        "Взять в работу можно только кандидата, готового к проверке, "
        f"а этот — «{candidate.get_status_display()}»."
    )


def _name(user: User | None) -> str:
    # Пользователя могли удалить — ссылка в кандидате тогда пустая.
    return user.username if user is not None else "удалённого пользователя"
