from datetime import datetime

import pytest
from django.contrib.auth.models import AnonymousUser
from django.contrib.contenttypes.models import ContentType
from django.utils import timezone

from apps.audit.journal import record
from apps.audit.models import JournalAction, JournalEntry
from apps.catalog.models import Album
from tests.factories import AlbumFactory, UserFactory

pytestmark = pytest.mark.django_db


def test_record_remembers_user_and_target():
    user = UserFactory.create()
    album = AlbumFactory.create(title="Help!")

    entry = record(
        JournalAction.TRASH,
        user=user,
        target=album,
        message="Перенесён в корзину",
        details={"trash_path": "Help!"},
    )

    assert entry.user == user
    assert entry.content_type == ContentType.objects.get_for_model(Album)
    assert entry.object_id == album.pk
    assert entry.object_repr == str(album)
    assert entry.details == {"trash_path": "Help!"}


def test_background_task_has_no_user():
    entry = record(JournalAction.SCAN)

    assert entry.user is None
    assert entry.content_type is None
    assert entry.details == {}


def test_anonymous_user_stored_as_empty():
    assert record(JournalAction.LOGIN, user=AnonymousUser()).user is None


def test_entry_readable_after_target_deleted():
    album = AlbumFactory.create(title="Help!")
    entry = record(JournalAction.PURGE, target=album)
    name = str(album)

    album.delete()
    entry.refresh_from_db()

    assert entry.object_repr == name


def test_long_target_name_is_cut():
    album = AlbumFactory.create(title="x" * 500)

    assert len(record(JournalAction.UPDATE, target=album).object_repr) == 500


def test_newest_entries_first():
    first = record(JournalAction.SCAN)
    second = record(JournalAction.SCAN)

    assert list(JournalEntry.objects.all()) == [second, first]


def test_str():
    user = UserFactory.build(username="matt")
    moment = timezone.make_aware(datetime(2026, 12, 15, 21, 30))
    entry = JournalEntry(created_at=moment, user=user, action=JournalAction.SCAN)

    assert str(entry) == "15.12.2026 21:30 matt: Сканирование"


def test_str_for_background_task():
    moment = timezone.make_aware(datetime(2026, 12, 15, 21, 30))
    entry = JournalEntry(created_at=moment, action=JournalAction.SCAN)

    assert str(entry) == "15.12.2026 21:30 система: Сканирование"
