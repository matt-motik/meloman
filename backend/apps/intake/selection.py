"""Выбор принимающего: значения полей, исполнитель, обложка и решение по похожему альбому.

Выбор держит фронтенд и присылает набором. Сохранение идемпотентно: тот же
набор ничего не меняет и не пишет в журнал, поэтому фронтенд может отправлять
его после каждой правки и не терять работу. Чего в наборе нет, то остаётся
как было: поле без элемента, отсутствующие исполнитель, обложка или решение.

Проверки значений — в сериализаторе набора, здесь только запись: она же
нужна подтверждению, которое сохраняет итоговый набор в той же транзакции.
"""

from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from django.db import transaction

from apps.audit.journal import record
from apps.audit.models import JournalAction
from apps.catalog.models import Album, Artist
from apps.intake import workflow
from apps.intake.chosen import chosen_album, file_value
from apps.intake.models import (
    NO_COVER,
    Candidate,
    CandidateCover,
    CandidateTrack,
    CoverSource,
    DuplicateDecision,
    Proposal,
    ProposalField,
    ProposalSource,
    as_is_key,
)
from apps.intake.target import expected_quality
from apps.users.models import User

# Своё значение человека надёжнее любого источника.
USER_CONFIDENCE = 100
AS_IS = "как в файле"


@dataclass
class FieldChoice:
    """Выбор по одному полю альбома или трека.

    Задан вариант — отмечается он; задано своё значение — вариант «пользователь»;
    ни того ни другого — поле остаётся как в файле.
    """

    field: str
    track: CandidateTrack | None = None
    proposal: Proposal | None = None
    value: str | None = None


@dataclass
class ArtistChoice:
    """Исполнитель: существующий эталон или новое имя; пусто — не выбран."""

    artist: Artist | None = None
    name: str = ""
    disambiguation: str = ""


@dataclass
class CoverChoice:
    """Обложка: один из вариантов кандидата; пусто — без обложки."""

    cover: CandidateCover | None = None


@dataclass
class DuplicateChoice:
    """Решение по похожему альбому коллекции; пустое решение — не выбрано."""

    decision: str = ""
    album: Album | None = None


@dataclass
class Selection:
    """Набор выбора. None у исполнителя, обложки и решения — «не менять»."""

    fields: list[FieldChoice] = field(default_factory=list)
    artist: ArtistChoice | None = None
    cover: CoverChoice | None = None
    duplicate: DuplicateChoice | None = None


@dataclass
class Change:
    """Одно изменение — одна запись журнала."""

    message: str
    details: dict[str, Any]


def save_selection(candidate: Candidate, user: User, selection: Selection) -> list[Change]:
    """Сохраняет набор выбора и пишет в журнал каждое изменение.

    Args:
        candidate: Кандидат в работе у этого человека.
        user: Кто правит.
        selection: Проверенный набор выбора.

    Returns:
        Что изменилось; пустой список — набор совпал с сохранённым.

    Raises:
        NotAllowedError: Кандидат не у этого человека или «заменить» без права «Удаление».
        WrongStatusError: Кандидат уже не в работе.
    """
    with transaction.atomic():
        # Строка кандидата блокируется, чтобы на время сохранения его не вернули в очередь.
        # `of` — только она: строку пользователя через LEFT JOIN PostgreSQL не блокирует.
        locked = (
            Candidate.objects.select_for_update(of=("self",))
            .select_related("taken_by")
            .get(pk=candidate.pk)
        )
        workflow.ensure_editable(locked, user)
        replace = selection.duplicate and selection.duplicate.decision == DuplicateDecision.REPLACE
        if replace and not user.has_perm("catalog.trash_album"):
            raise workflow.NotAllowedError(
                "Заменить альбом в коллекции может только тот, у кого есть право «Удаление»: "
                "старый альбом уходит в корзину."
            )

        changes = [
            change
            for choice in selection.fields
            if (change := _apply_field(locked, user, choice)) is not None
        ]
        _remember_as_is(locked, selection.fields)
        if selection.artist is not None and (change := _apply_artist(locked, selection.artist)):
            changes.append(change)
        if selection.cover is not None and (change := _apply_cover(locked, selection.cover)):
            changes.append(change)
        if selection.duplicate is not None and (
            change := _apply_duplicate(locked, selection.duplicate)
        ):
            changes.append(change)

        for change in changes:
            record(
                JournalAction.CANDIDATE_EDIT,
                user=user,
                target=locked,
                message=change.message,
                details=change.details,
            )
    candidate.refresh_from_db()
    return changes


def duplicate_problem(candidate: Candidate, choice: DuplicateChoice, edition: str) -> str | None:
    """Почему решение по похожему альбому нельзя выполнить; None — можно.

    «Рядом» не должно повторить альбом коллекции в том же издании и качестве,
    «Дополнить» — добавить диски, которые в альбоме уже есть. Качество берётся
    будущее, как у файлов в коллекции: образ с CUE после нарезки станет FLAC.

    Args:
        candidate: Кандидат.
        choice: Решение и альбом коллекции.
        edition: Издание кандидата — каким оно будет после сохранения набора.

    Returns:
        Сообщение для человека или None.
    """
    album = choice.album
    if album is None:
        return None
    if choice.decision == DuplicateDecision.NEW_EDITION:
        same_edition = edition.strip().casefold() == album.edition.strip().casefold()
        quality = expected_quality(chosen_album(candidate))
        if same_edition and quality == album.quality:
            return (
                f"В коллекции уже есть «{album}» в том же издании и качестве "
                f"({album.quality or 'качество не указано'}) — задайте другое издание "
                "или выберите «Заменить»."
            )
    if choice.decision == DuplicateDecision.EXTEND:
        discs = set(candidate.tracks.values_list("disc_number", flat=True))
        overlap = discs & set(album.tracks.values_list("disc_number", flat=True))
        if overlap:
            listed = ", ".join(str(disc) for disc in sorted(overlap))
            return (
                f"Диски {listed} уже есть в «{album}» — «Дополнить» добавляет "
                "только недостающие диски."
            )
    return None


def edition_after(candidate: Candidate, fields: list[FieldChoice]) -> str:
    """Каким будет издание кандидата после сохранения набора.

    Без выбора в наборе издание остаётся таким, как сейчас: отмеченный вариант или,
    если ничего не отмечено, «как в файле» — то же, что в `chosen_album`.
    """
    for choice in fields:
        if choice.field == ProposalField.EDITION and choice.track is None:
            if choice.proposal is not None:
                return choice.proposal.proposed_value
            if choice.value is not None:
                return choice.value
            # «Как в файле»: вариант не отмечается, остаётся то, что в файле.
            variants = candidate.proposals.filter(field=ProposalField.EDITION, track__isnull=True)
            return file_value(variants)
    return chosen_album(candidate).edition


def _apply_field(candidate: Candidate, user: User, choice: FieldChoice) -> Change | None:
    proposals = list(candidate.proposals.filter(field=choice.field, track=choice.track))
    before = next((p for p in proposals if p.is_selected), None)
    before_value = before.proposed_value if before else None

    target = choice.proposal
    if choice.value is not None:
        target = next((p for p in proposals if p.source == ProposalSource.USER), None)
        if target is None:
            target = Proposal(
                candidate=candidate,
                track=choice.track,
                field=choice.field,
                current_value=next((p.current_value for p in proposals if p.current_value), ""),
                source=ProposalSource.USER,
                confidence=USER_CONFIDENCE,
            )
        if target.pk is None or target.proposed_value != choice.value:
            target.proposed_value = choice.value
            target.created_by = user
            target.save()

    after_value = target.proposed_value if target else None
    same_variant = (before.pk if before else None) == (target.pk if target else None)
    if same_variant and before_value == after_value:
        return None

    others = candidate.proposals.filter(field=choice.field, track=choice.track)
    if target is not None:
        others = others.exclude(pk=target.pk)
    others.update(is_selected=False)
    if target is not None:
        Proposal.objects.filter(pk=target.pk).update(is_selected=True)

    label = ProposalField(choice.field).label
    if choice.track is not None:
        label = f"{_track_label(choice.track)}, {label.lower()}"
    return Change(
        f"{label}: «{before_value or AS_IS}» → «{after_value or AS_IS}».",
        {
            "field": choice.field,
            "track": choice.track.pk if choice.track else None,
            "before": before_value,
            "after": after_value,
            "source": target.source if target else None,
        },
    )


def _remember_as_is(candidate: Candidate, choices: list[FieldChoice]) -> None:
    """Запоминает поля «как в файле», чтобы повторный разбор их не отметил.

    Сам выбор «как в файле» уже попал в журнал как изменение поля; здесь только
    память для разбора, отдельной записи нет.
    """
    keys = list(candidate.kept_as_is)
    for choice in choices:
        track = choice.track
        if track is None:
            key = as_is_key(choice.field)
        elif track.track_number is not None:
            key = as_is_key(choice.field, track.disc_number, track.track_number)
        else:
            # Трек без номера после повторного разбора определить невозможно, выбор не запоминается.
            continue
        as_is = choice.proposal is None and choice.value is None
        if as_is and key not in keys:
            keys.append(key)
        elif not as_is and key in keys:
            keys.remove(key)
    if keys != candidate.kept_as_is:
        candidate.kept_as_is = keys
        candidate.save(update_fields=["kept_as_is", "updated_at"])


def _apply_artist(candidate: Candidate, choice: ArtistChoice) -> Change | None:
    before = (
        candidate.chosen_artist_id,
        candidate.new_artist_name,
        candidate.new_artist_disambiguation,
    )
    after = (choice.artist.pk if choice.artist else None, choice.name, choice.disambiguation)
    if before == after:
        return None
    before_text = _describe_artist(candidate)
    candidate.chosen_artist = choice.artist
    candidate.new_artist_name = choice.name
    candidate.new_artist_disambiguation = choice.disambiguation
    candidate.save(
        update_fields=[
            "chosen_artist",
            "new_artist_name",
            "new_artist_disambiguation",
            "updated_at",
        ]
    )
    after_text = _describe_artist(candidate)
    return Change(
        f"Исполнитель: {before_text} → {after_text}.",
        {"field": "artist", "before": before_text, "after": after_text},
    )


def _apply_cover(candidate: Candidate, choice: CoverChoice) -> Change | None:
    before = candidate.covers.filter(is_selected=True).first()
    after = choice.cover
    # Выбор запоминается, даже если подтверждена обложка, которую отметил разбор:
    # повторный разбор не должен её изменить.
    key = after.key if after else NO_COVER
    if candidate.cover_choice != key:
        candidate.cover_choice = key
        candidate.save(update_fields=["cover_choice", "updated_at"])
    if before == after:
        return None
    candidate.covers.update(is_selected=False)
    if after is not None:
        CandidateCover.objects.filter(pk=after.pk).update(is_selected=True)
    before_text, after_text = _describe_cover(before), _describe_cover(after)
    return Change(
        f"Обложка: {before_text} → {after_text}.",
        {"field": "cover", "before": before_text, "after": after_text},
    )


def _apply_duplicate(candidate: Candidate, choice: DuplicateChoice) -> Change | None:
    # Без альбома в выборе остаётся тот, что нашёл разбор: по нему фильтруется очередь.
    album = choice.album if choice.album is not None else candidate.duplicate_album
    album_id = album.pk if album else None
    if (candidate.duplicate_decision, candidate.duplicate_album_id) == (choice.decision, album_id):
        return None
    before_text = _describe_duplicate(candidate)
    candidate.duplicate_decision = choice.decision
    candidate.duplicate_album = album
    candidate.save(update_fields=["duplicate_decision", "duplicate_album", "updated_at"])
    after_text = _describe_duplicate(candidate)
    return Change(
        f"Похожий альбом: {before_text} → {after_text}.",
        {"field": "duplicate", "before": before_text, "after": after_text},
    )


def _describe_artist(candidate: Candidate) -> str:
    if candidate.chosen_artist is not None:
        return f"«{candidate.chosen_artist}»"
    if candidate.new_artist_name:
        name = candidate.new_artist_name
        if candidate.new_artist_disambiguation:
            name += f" ({candidate.new_artist_disambiguation})"
        return f"новый «{name}»"
    return "не выбран"


def _describe_cover(cover: CandidateCover | None) -> str:
    if cover is None:
        return "без обложки"
    name = PurePosixPath(cover.path).name
    if cover.source == CoverSource.FOLDER:
        return f"из папки «{name}»"
    if cover.source == CoverSource.EMBEDDED:
        return f"из тегов «{name}»"
    return cover.get_source_display()


def _describe_duplicate(candidate: Candidate) -> str:
    if not candidate.duplicate_decision:
        return "решения нет"
    text = f"«{candidate.get_duplicate_decision_display()}»"
    if candidate.duplicate_album is not None:
        text += f", «{candidate.duplicate_album}»"
    return text


def _track_label(track: CandidateTrack) -> str:
    number = f"{track.track_number:02}" if track.track_number else "??"
    return f"Трек {track.disc_number}-{number}"
