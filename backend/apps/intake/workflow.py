"""Переходы кандидата между статусами приёмки.

Каждый переход — одна функция: проверить права, статус и чей кандидат,
перевести его условным UPDATE и записать в журнал. Условие в UPDATE
(`filter(status=…)`) закрывает гонку: если двое одновременно берут одного
кандидата, строку обновит только первый, второй получит `WrongStatusError`.

Ошибки переходов не знают про HTTP: API превращает `WrongStatusError` в 409,
`NotAllowedError` — в 403. Здесь же живут и остальные переходы приёмки —
подтверждение, отклонение, повторный разбор.
"""

from django.utils import timezone

from apps.audit.journal import record
from apps.audit.models import JournalAction
from apps.intake.models import Candidate, CandidateStatus
from apps.users.models import User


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
