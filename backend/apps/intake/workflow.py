"""Переходы кандидата между статусами приёмки.

Каждый переход — одна функция: проверить права, статус и чей кандидат,
перевести его условным UPDATE и записать в журнал. Условие в UPDATE
(`filter(status=…)`) закрывает гонку: если двое одновременно берут одного
кандидата, строку обновит только первый, второй получит `WrongStatusError`.

Ошибки переходов не знают про HTTP: API превращает `WrongStatusError` в 409,
`NotAllowedError` — в 403. Здесь же живут и остальные переходы приёмки —
подтверждение, отклонение, повторный разбор и конец добавления в коллекцию.
"""

from collections import Counter
from typing import Any

from django.db import transaction
from django.utils import timezone

from apps.audit.journal import record
from apps.audit.models import JournalAction
from apps.catalog.models import Album
from apps.intake.artists import find_in_dictionary, find_similar_artists
from apps.intake.chosen import ChosenAlbum, ChosenTrack, chosen_album, file_value
from apps.intake.issues import Issue, IssueCode, has_errors, warning
from apps.intake.models import (
    Candidate,
    CandidateStatus,
    DuplicateDecision,
    ProposalField,
)
from apps.intake.target import candidate_target, image_problem
from apps.users.models import User

# Из этих статусов отклонить и разобрать заново может любой с правом: кандидат
# ни у кого не в работе. Кандидата в работе — только тот, кто его взял.
OPEN_STATUSES = (CandidateStatus.READY, CandidateStatus.ERROR)
PARSING_STATUSES = (CandidateStatus.NEW, CandidateStatus.ANALYZING)
# Эти проблемы нужно решить до того, как имеет смысл проверять место в коллекции.
_BEFORE_TARGET = frozenset({"artist", "fields", "track_numbers", "duplicate"})


class TransitionError(Exception):
    """Переход невозможен; сообщение — для человека."""


class WrongStatusError(TransitionError):
    """Кандидат не в том статусе: его уже взяли, вернули или закрыли."""


class NotAllowedError(TransitionError):
    """Нет права или кандидат в работе у другого человека."""


class NotReadyError(TransitionError):
    """Подтверждать рано: чего-то не хватает. API отдаёт это как 400 по полям.

    Attributes:
        problems: Что не так — `parse_errors`, `artist`, `duplicate`, `image_format`,
            `target_path` (списки сообщений), `fields` (список `{field, track, message}`)
            и `track_numbers` (список `{track, message}`).
    """

    def __init__(self, problems: dict[str, list[Any]]) -> None:
        super().__init__("Кандидата пока нельзя подтвердить.")
        self.problems = problems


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
    message = "Взят в работу."
    if artist := _default_artist(candidate):
        message += f" Исполнитель — {artist}."
    record(JournalAction.CANDIDATE_TAKE, user=user, target=candidate, message=message)
    return candidate


def _default_artist(candidate: Candidate) -> str:
    """Отмечает исполнителя альбома, когда выбор очевиден, — чтобы не щёлкать на каждом.

    Эталон словаря — если имя совпало с ним или с его другим написанием, новый
    исполнитель — если похожих в словаре нет. Похожих, но не тех же и тёзок
    человек выбирает сам. Выбор, который уже есть, не трогаем.

    Returns:
        Что отмечено — для журнала; пусто, если выбор оставлен человеку.
    """
    if candidate.chosen_artist_id is not None or candidate.new_artist_name:
        return ""
    proposals = list(candidate.proposals.filter(field=ProposalField.ARTIST, track__isnull=True))
    selected = next((p for p in proposals if p.is_selected), None)
    name = selected.proposed_value.strip() if selected else file_value(proposals)
    if not name:
        return ""
    match = find_in_dictionary(name)
    if match.artist is not None:
        candidate.chosen_artist = match.artist
        result = f"«{match.artist}» из словаря"
    elif match.ambiguous or find_similar_artists(name):
        return ""
    else:
        candidate.new_artist_name = name
        result = f"новый «{name}»"
    candidate.save(update_fields=["chosen_artist", "new_artist_name", "updated_at"])
    return result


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


def accept(candidate: Candidate, user: User) -> Candidate:
    """Подтверждает кандидата: альбом ставится в очередь на добавление в коллекцию.

    Подтверждение проверяет сохранённый выбор: нет ошибок разбора, выбран
    исполнитель, у альбома и каждого трека есть название, у каждого трека свой
    номер на диске, по похожему альбому коллекции принято решение, а место в коллекции
    для альбома свободно. Решение «отклонить» по похожему альбому — то же отклонение
    кандидата.

    Args:
        candidate: Кандидат в работе у этого человека.
        user: Кто подтверждает.

    Returns:
        Кандидат в статусе «добавляется» — или «отклонён», если так решено
        по похожему альбому.

    Raises:
        NotAllowedError: Нет права, кандидат у другого человека или «заменить»
            без права «Удаление».
        WrongStatusError: Кандидат уже не в работе.
        NotReadyError: Не хватает выбора — что именно, в `problems`.
    """
    if not user.has_perm("intake.finish_candidate"):
        raise NotAllowedError("Нет права принимать и отклонять кандидатов.")
    with transaction.atomic():
        # Строку держим до конца перехода: между проверкой и переходом её не вернут.
        locked = (
            Candidate.objects.select_for_update(of=("self",))
            .select_related("taken_by", "chosen_artist", "duplicate_album")
            .get(pk=candidate.pk)
        )
        ensure_editable(locked, user)
        if locked.duplicate_decision == DuplicateDecision.REJECT:
            album = locked.duplicate_album
            comment = (
                f"Такой альбом уже есть в коллекции: «{album}»."
                if album
                else "Такой альбом уже есть в коллекции."
            )
            rejected = reject(locked, user, comment)
            candidate.refresh_from_db()
            return rejected
        if locked.duplicate_decision == DuplicateDecision.REPLACE and not user.has_perm(
            "catalog.trash_album"
        ):
            raise NotAllowedError(
                "Заменить альбом в коллекции может только тот, у кого есть право «Удаление»: "
                "старый альбом уходит в корзину."
            )
        problems = _acceptance_problems(locked)
        if problems:
            raise NotReadyError(problems)
        # Прошлая неудача к новой попытке не относится: её причину человек уже прочитал.
        issues = _without_adding_failed(locked.parse_errors)
        if not _move(locked, status=CandidateStatus.ADDING, finished_by=user, parse_errors=issues):
            raise WrongStatusError(_CHANGED)
        record(
            JournalAction.CANDIDATE_ACCEPT,
            user=user,
            target=locked,
            message="Принят — альбом добавляется в коллекцию.",
            details={
                "duplicate_decision": locked.duplicate_decision,
                "duplicate_album": locked.duplicate_album_id,
            },
        )
        from apps.intake.tasks import add_to_collection

        transaction.on_commit(lambda: add_to_collection.delay(candidate.pk))
    candidate.refresh_from_db()
    return candidate


def finish_adding(candidate: Candidate, album: Album) -> None:
    """Альбом добавлен в коллекцию: кандидат становится принятым.

    Вызывается в той же транзакции, что записала альбом: если кандидата за это время
    кто-то изменил, исключение откатит и запись альбома.

    Args:
        candidate: Кандидат в статусе «добавляется».
        album: Созданный альбом.

    Raises:
        WrongStatusError: Кандидата успели изменить.
    """
    finished = _move(
        candidate,
        status=CandidateStatus.ACCEPTED,
        finished_at=timezone.now(),
        album=album,
        parse_errors=_without_adding_failed(candidate.parse_errors),
    )
    if not finished:
        raise WrongStatusError(_CHANGED)


def fail_adding(candidate: Candidate, reason: str) -> None:
    """Добавление не удалось: кандидат возвращается к тому, кто его подтвердил.

    Причина остаётся в карточке предупреждением и в журнале. Если кандидата за это
    время изменили, статус не трогается, а в журнал запись попадает всё равно.

    Args:
        candidate: Кандидат в статусе «добавляется».
        reason: Что не получилось и что делать, по-человечески.
    """
    message = f"Не удалось добавить в коллекцию. {reason}"
    issues = [
        *_without_adding_failed(candidate.parse_errors),
        warning(IssueCode.ADDING_FAILED, message, candidate.path),
    ]
    # Человек, который подтвердил, остаётся владельцем и сам решит, что дальше.
    _move(candidate, status=CandidateStatus.IN_PROGRESS, finished_by=None, parse_errors=issues)
    record(
        JournalAction.ERROR,
        target=candidate,
        message=message,
        details={"path": candidate.path},
    )


def _without_adding_failed(issues: list[Issue]) -> list[Issue]:
    return [issue for issue in issues if issue["code"] != IssueCode.ADDING_FAILED]


def _acceptance_problems(candidate: Candidate) -> dict[str, list[Any]]:
    """Чего не хватает для подтверждения; пустой словарь — можно подтверждать."""
    # Здесь, а не наверху: похожие альбомы и проверки решения тянут за собой этот модуль.
    from apps.intake.collection import collection_albums
    from apps.intake.selection import DuplicateChoice, duplicate_problem, edition_after

    chosen = chosen_album(candidate)
    problems: dict[str, list[Any]] = {}
    if has_errors(candidate.parse_errors):
        problems["parse_errors"] = [
            "Есть ошибки разбора — исправьте файлы и разберите кандидата заново."
        ]

    artist = candidate.chosen_artist
    if artist is not None and artist.deleted_at is not None:
        problems["artist"] = ["Выбранный исполнитель удалён из словаря — выберите другого."]
    elif artist is None and not candidate.new_artist_name:
        problems["artist"] = ["Выберите исполнителя: существующего из словаря или нового."]

    if missing := _missing_titles(chosen):
        problems["fields"] = missing
    if unnumbered := _track_number_problems(chosen):
        problems["track_numbers"] = unnumbered

    decision = candidate.duplicate_decision
    if not decision:
        if candidate.duplicate_album_id is not None or collection_albums(candidate):
            problems["duplicate"] = [
                "В коллекции уже есть похожий альбом — решите: положить рядом, заменить, "
                "дополнить или отклонить."
            ]
    elif candidate.duplicate_album is None or candidate.duplicate_album.deleted_at is not None:
        problems["duplicate"] = [
            "Альбома, к которому относится решение, в коллекции больше нет — выберите заново."
        ]
    else:
        choice = DuplicateChoice(decision, candidate.duplicate_album)
        if problem := duplicate_problem(candidate, choice, edition_after(candidate, [])):
            problems["duplicate"] = [problem]

    if problem := image_problem(chosen):
        problems["image_format"] = [problem]
    # Путь зависит от всего остального: пока названия, номера и решение по дубликату
    # не в порядке, его ошибки были бы лишь эхом тех же проблем.
    target = None if problems.keys() & _BEFORE_TARGET else candidate_target(candidate, chosen)
    if target and target.problems:
        problems["target_path"] = target.problems
    return problems


def _missing_titles(chosen: ChosenAlbum) -> list[dict[str, Any]]:
    """Название альбома и каждого трека: выбранный вариант или непустое «как в файле»."""
    missing: list[dict[str, Any]] = []
    if not chosen.album:
        missing.append(
            {
                "field": ProposalField.ALBUM,
                "track": None,
                "message": "Выберите название альбома — в файлах его нет.",
            }
        )
    for track in chosen.tracks:
        if not track.title:
            message = f"{_position(track)}: выберите название — в файле его нет."
            missing.append(
                {"field": ProposalField.TRACK_TITLE, "track": track.id, "message": message}
            )
    return missing


def _track_number_problems(chosen: ChosenAlbum) -> list[dict[str, Any]]:
    """Треки без номера и треки, у которых номер на диске повторяется."""
    counts = Counter((t.disc_number, t.track_number) for t in chosen.tracks if t.track_number)
    problems: list[dict[str, Any]] = []
    for track in chosen.tracks:
        if not track.track_number:
            reason = "нет номера"
        elif counts[track.disc_number, track.track_number] > 1:
            reason = f"номер {track.track_number:02} повторяется на диске {track.disc_number}"
        else:
            continue
        name = f"{_position(track)} «{track.title}»" if track.title else _position(track)
        problems.append({"track": track.id, "message": f"{name}: {reason}."})
    return problems


def _position(track: ChosenTrack) -> str:
    number = f"{track.track_number:02}" if track.track_number else "??"
    return f"Трек {track.disc_number}-{number}"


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
