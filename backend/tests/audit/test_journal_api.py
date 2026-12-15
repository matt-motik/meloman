from datetime import datetime

import pytest
from django.utils import timezone
from rest_framework import status

from apps.audit.journal import record
from apps.audit.models import JournalAction, JournalEntry
from apps.users.roles import Role
from tests.factories import AlbumFactory, CandidateFactory

pytestmark = pytest.mark.django_db

JOURNAL = "/api/v1/journal/"


@pytest.fixture
def listener_api(make_user, client_for):
    return client_for(make_user(Role.LISTENER))


def at(day: int) -> datetime:
    return timezone.make_aware(datetime(2026, 12, day, 12, 0))


def results(response):
    assert response.status_code == status.HTTP_200_OK
    return response.json()["results"]


def test_every_role_reads_journal(listener_api):
    record(JournalAction.SCAN, message="Сканирование Incoming")

    assert results(listener_api.get(JOURNAL))[0]["message"] == "Сканирование Incoming"


def test_user_without_role_cannot_read(make_user, client_for):
    response = client_for(make_user()).get(JOURNAL)

    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_journal_is_read_only(make_user, client_for):
    # У суперпользователя есть любые права, поэтому ответ показывает именно отсутствие метода.
    api = client_for(make_user(is_superuser=True))
    entry = record(JournalAction.SCAN)

    assert api.post(JOURNAL, {}).status_code == status.HTTP_405_METHOD_NOT_ALLOWED
    assert api.delete(f"{JOURNAL}{entry.pk}/").status_code == status.HTTP_405_METHOD_NOT_ALLOWED
    assert JournalEntry.objects.filter(pk=entry.pk).exists()


def test_entry_format(listener_api, make_user):
    user = make_user(username="anna")
    album = AlbumFactory.create(title="Help!")
    entry = record(
        JournalAction.TRASH, user=user, target=album, message="В корзину", details={"x": 1}
    )

    data = listener_api.get(f"{JOURNAL}{entry.pk}/").json()

    assert data["user"] == {"id": user.pk, "username": "anna"}
    assert data["action"] == "trash"
    assert data["action_display"] == "Перенос в корзину"
    assert data["target"] == {"type": "catalog.album", "id": album.pk, "repr": str(album)}
    assert data["details"] == {"x": 1}


def test_background_entry_without_user_and_target(listener_api):
    entry = record(JournalAction.SCAN)

    data = listener_api.get(f"{JOURNAL}{entry.pk}/").json()

    assert data["user"] is None
    assert data["target"] is None


def test_newest_first(listener_api):
    record(JournalAction.SCAN, message="первое")
    record(JournalAction.SCAN, message="второе")

    messages = [item["message"] for item in results(listener_api.get(JOURNAL))]

    assert messages == ["второе", "первое"]


def test_filter_by_user_and_actions(listener_api, make_user):
    anna = make_user()
    record(JournalAction.LOGIN, user=anna)
    record(JournalAction.TRASH, user=anna)
    record(JournalAction.LOGIN)

    by_user = results(listener_api.get(JOURNAL, {"user": anna.pk}))
    by_actions = results(listener_api.get(JOURNAL, {"action": ["login", "trash"]}))

    assert len(by_user) == 2
    assert len(by_actions) == 3


def test_filter_by_period(listener_api):
    for day in (10, 12, 14):
        JournalEntry.objects.create(action=JournalAction.SCAN, created_at=at(day), message=str(day))

    found = results(
        listener_api.get(JOURNAL, {"date_from": at(11).isoformat(), "date_to": at(14).isoformat()})
    )

    assert [item["message"] for item in found] == ["12"]


def test_history_of_one_object(listener_api):
    album = AlbumFactory.create()
    candidate = CandidateFactory.create()
    record(JournalAction.UPDATE, target=album)
    record(JournalAction.TRASH, target=album)
    record(JournalAction.CANDIDATE_TAKE, target=candidate)

    found = results(
        listener_api.get(JOURNAL, {"object_type": "catalog.album", "object_id": album.pk})
    )

    assert [item["action"] for item in found] == ["trash", "update"]


def test_search(listener_api, make_user):
    record(JournalAction.LOGIN, user=make_user(username="boris"))
    record(JournalAction.SCAN, message="Найдено 3 папки")

    assert len(results(listener_api.get(JOURNAL, {"search": "boris"}))) == 1
    assert len(results(listener_api.get(JOURNAL, {"search": "папки"}))) == 1


def test_unknown_action_rejected(listener_api):
    response = listener_api.get(JOURNAL, {"action": "fly"})

    assert response.status_code == status.HTTP_400_BAD_REQUEST
