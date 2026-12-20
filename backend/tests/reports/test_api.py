import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from apps.audit.models import JournalAction, JournalEntry
from apps.reports.models import Report, ReportStatus
from apps.reports.views import ReportViewSet
from apps.users.roles import Role
from tests.factories import AlbumFactory, ReportFactory, TrackFactory

pytestmark = pytest.mark.django_db

REPORTS = "/api/v1/reports/"


def url(report, name: str = "") -> str:
    return f"{REPORTS}{report.pk}/{name + '/' if name else ''}"


def results(response):
    assert response.status_code == status.HTTP_200_OK
    return response.json()["results"]


def ids(response) -> list[int]:
    return [item["id"] for item in results(response)]


@pytest.fixture
def listener(make_user):
    return make_user(Role.LISTENER, username="lena")


@pytest.fixture
def anna(make_user):
    return make_user(Role.EDITOR, username="anna")


@pytest.fixture
def boris(make_user):
    return make_user(Role.EDITOR, username="boris")


class TestCreate:
    def test_listener_reports_album(self, listener, client_for):
        album = AlbumFactory.create(title="Help!", artist__name="The Beatles")

        response = client_for(listener).post(
            REPORTS, {"album": album.pk, "description": "Год 1966"}, format="json"
        )

        assert response.status_code == status.HTTP_201_CREATED
        card = response.json()
        assert card["album"] == {"id": album.pk, "title": "Help!", "artist": "The Beatles"}
        assert card["track"] is None
        assert card["author"] == {"id": listener.pk, "username": "lena"}
        assert card["description"] == "Год 1966"
        assert card["status"] == ReportStatus.CREATED
        assert card["taken_by"] is None
        assert card["resolved_by"] is None
        report = Report.objects.get(pk=card["id"])
        assert report.author == listener
        entry = JournalEntry.objects.get(action=JournalAction.CREATE)
        assert entry.user == listener
        assert entry.object_id == report.pk
        assert entry.message == f"Сообщение об ошибке: «{album}»."

    def test_report_track(self, listener, client_for):
        track = TrackFactory.create(title="Yesterday")

        response = client_for(listener).post(
            REPORTS, {"track": track.pk, "description": "Опечатка"}, format="json"
        )

        assert response.status_code == status.HTTP_201_CREATED
        card = response.json()
        assert card["track"] == {"id": track.pk, "title": "Yesterday", "album_id": track.album_id}
        assert card["album"] is None
        entry = JournalEntry.objects.get(action=JournalAction.CREATE)
        assert entry.message == f"Сообщение об ошибке: «{track}»."

    def test_empty_other_target_is_ignored(self, listener, client_for):
        album = AlbumFactory.create()

        response = client_for(listener).post(
            REPORTS, {"album": album.pk, "track": None, "description": "Год"}, format="json"
        )

        assert response.status_code == status.HTTP_201_CREATED

    def test_album_and_track_together(self, listener, client_for):
        track = TrackFactory.create()

        response = client_for(listener).post(
            REPORTS,
            {"album": track.album_id, "track": track.pk, "description": "Год"},
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {"non_field_errors": ["Укажите альбом или трек — что-то одно."]}
        assert not Report.objects.exists()

    def test_neither_album_nor_track(self, listener, client_for):
        response = client_for(listener).post(REPORTS, {"description": "Год"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {"non_field_errors": ["Укажите альбом или трек — что-то одно."]}

    @pytest.mark.parametrize("description", ["", "   "])
    def test_empty_description(self, listener, client_for, description):
        album = AlbumFactory.create()

        response = client_for(listener).post(
            REPORTS, {"album": album.pk, "description": description}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "description" in response.json()
        assert not Report.objects.exists()

    def test_trashed_album(self, listener, client_for):
        album = AlbumFactory.create(deleted_at=timezone.now())

        response = client_for(listener).post(
            REPORTS, {"album": album.pk, "description": "Год"}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {"album": ["Такого альбома в коллекции нет."]}

    def test_track_of_trashed_album(self, listener, client_for):
        track = TrackFactory.create(album__deleted_at=timezone.now())

        response = client_for(listener).post(
            REPORTS, {"track": track.pk, "description": "Опечатка"}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {"track": ["Такого трека в коллекции нет."]}

    def test_user_without_role_cannot_report(self, make_user, client_for):
        album = AlbumFactory.create()

        response = client_for(make_user()).post(
            REPORTS, {"album": album.pk, "description": "Год"}, format="json"
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN


class TestList:
    def test_listener_sees_reports_newest_first(self, listener, client_for):
        first = ReportFactory.create()
        second = ReportFactory.create(album=None, track=TrackFactory.create())

        response = client_for(listener).get(REPORTS)

        assert ids(response) == [second.pk, first.pk]

    def test_user_without_role_cannot_read(self, make_user, client_for):
        response = client_for(make_user()).get(REPORTS)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_filter_by_two_statuses(self, listener, client_for, anna):
        created = ReportFactory.create()
        in_progress = ReportFactory.create(status=ReportStatus.IN_PROGRESS, taken_by=anna)
        ReportFactory.create(status=ReportStatus.FIXED)

        response = client_for(listener).get(REPORTS, {"status": ["created", "in_progress"]})

        assert sorted(ids(response)) == sorted([created.pk, in_progress.pk])

    def test_unknown_status_rejected(self, listener, client_for):
        response = client_for(listener).get(REPORTS, {"status": "fly"})

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_filter_by_album_includes_its_tracks(self, listener, client_for):
        track = TrackFactory.create()
        about_album = ReportFactory.create(album=track.album)
        about_track = ReportFactory.create(album=None, track=track)
        ReportFactory.create()
        ReportFactory.create(album=None, track=TrackFactory.create())

        response = client_for(listener).get(REPORTS, {"album": track.album_id})

        assert sorted(ids(response)) == sorted([about_album.pk, about_track.pk])

    def test_filter_by_author(self, listener, client_for, anna):
        mine = ReportFactory.create(author=anna)
        ReportFactory.create()

        response = client_for(listener).get(REPORTS, {"author": anna.pk})

        assert ids(response) == [mine.pk]

    def test_search_by_description(self, listener, client_for):
        found = ReportFactory.create(description="Неверный год выпуска")
        ReportFactory.create(description="Опечатка в названии")

        response = client_for(listener).get(REPORTS, {"search": "год"})

        assert ids(response) == [found.pk]


class TestRetrieve:
    def test_card(self, listener, client_for, anna):
        report = ReportFactory.create(status=ReportStatus.IN_PROGRESS, taken_by=anna)

        response = client_for(listener).get(url(report))

        assert response.status_code == status.HTTP_200_OK
        card = response.json()
        assert card["id"] == report.pk
        assert card["description"] == report.description
        assert card["status"] == ReportStatus.IN_PROGRESS
        assert card["taken_by"] == {"id": anna.pk, "username": "anna"}
        assert card["resolution"] == ""
        assert card["resolved_at"] is None

    def test_author_may_be_gone(self, listener, client_for):
        report = ReportFactory.create(author=None)

        response = client_for(listener).get(url(report))

        assert response.json()["author"] is None

    def test_unknown_report(self, listener, client_for):
        response = client_for(listener).get(f"{REPORTS}999999/")

        assert response.status_code == status.HTTP_404_NOT_FOUND


class TestTake:
    def test_editor_takes_report(self, anna, client_for):
        report = ReportFactory.create()

        response = client_for(anna).post(url(report, "take"))

        assert response.status_code == status.HTTP_200_OK
        card = response.json()
        assert card["status"] == ReportStatus.IN_PROGRESS
        assert card["taken_by"] == {"id": anna.pk, "username": "anna"}
        assert card["taken_at"] is not None
        report.refresh_from_db()
        assert report.taken_by == anna
        entry = JournalEntry.objects.get(action=JournalAction.UPDATE)
        assert entry.user == anna
        assert entry.object_id == report.pk
        assert entry.message == "Сообщение взято в работу."

    def test_taken_report_is_conflict(self, anna, boris, client_for):
        report = ReportFactory.create(status=ReportStatus.IN_PROGRESS, taken_by=boris)

        response = client_for(anna).post(url(report, "take"))

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json() == {"detail": "Сообщение уже в работе у boris."}

    def test_second_take_is_conflict(self, anna, boris, client_for):
        report = ReportFactory.create()

        first = client_for(anna).post(url(report, "take"))
        second = client_for(boris).post(url(report, "take"))

        assert first.status_code == status.HTTP_200_OK
        assert second.status_code == status.HTTP_409_CONFLICT
        assert second.json() == {"detail": "Сообщение уже в работе у anna."}

    def test_closed_report_is_conflict(self, anna, client_for):
        report = ReportFactory.create(status=ReportStatus.FIXED)

        response = client_for(anna).post(url(report, "take"))

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json() == {"detail": "Сообщение уже закрыто."}

    def test_report_taken_between_read_and_update(self, anna, boris, client_for, mocker):
        report = ReportFactory.create()
        stale = Report.objects.get(pk=report.pk)
        Report.objects.filter(pk=report.pk).update(
            status=ReportStatus.IN_PROGRESS, taken_by=boris, taken_at=timezone.now()
        )
        mocker.patch.object(ReportViewSet, "get_object", return_value=stale)

        response = client_for(anna).post(url(report, "take"))

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json() == {"detail": "Сообщение уже в работе у boris."}
        report.refresh_from_db()
        assert report.taken_by == boris

    def test_listener_cannot_take(self, listener, client_for):
        report = ReportFactory.create()

        response = client_for(listener).post(url(report, "take"))

        assert response.status_code == status.HTTP_403_FORBIDDEN
        report.refresh_from_db()
        assert report.status == ReportStatus.CREATED

    def test_unknown_report(self, anna, client_for):
        response = client_for(anna).post(f"{REPORTS}999999/take/")

        assert response.status_code == status.HTTP_404_NOT_FOUND


class TestResolve:
    @pytest.mark.parametrize("outcome", [ReportStatus.FIXED, ReportStatus.REJECTED])
    def test_taker_closes_report(self, anna, client_for, outcome):
        report = ReportFactory.create(status=ReportStatus.IN_PROGRESS, taken_by=anna)

        response = client_for(anna).post(
            url(report, "resolve"), {"status": outcome, "resolution": "Разобрались"}
        )

        assert response.status_code == status.HTTP_200_OK
        card = response.json()
        assert card["status"] == outcome
        assert card["resolution"] == "Разобрались"
        assert card["resolved_by"] == {"id": anna.pk, "username": "anna"}
        assert card["resolved_at"] is not None
        # Кто взял, остаётся виден и после закрытия.
        assert card["taken_by"]["username"] == "anna"
        entry = JournalEntry.objects.get(action=JournalAction.UPDATE)
        assert entry.user == anna
        assert entry.object_id == report.pk
        assert "Разобрались" in entry.message
        assert entry.details == {"status": outcome, "resolution": "Разобрались"}

    @pytest.mark.parametrize("body", [{"status": "fixed"}, {"status": "fixed", "resolution": " "}])
    def test_resolution_is_required(self, anna, client_for, body):
        report = ReportFactory.create(status=ReportStatus.IN_PROGRESS, taken_by=anna)

        response = client_for(anna).post(url(report, "resolve"), body)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "resolution" in response.json()
        report.refresh_from_db()
        assert report.status == ReportStatus.IN_PROGRESS

    @pytest.mark.parametrize("outcome", ["created", "in_progress", "fly"])
    def test_only_closing_statuses(self, anna, client_for, outcome):
        report = ReportFactory.create(status=ReportStatus.IN_PROGRESS, taken_by=anna)

        response = client_for(anna).post(
            url(report, "resolve"), {"status": outcome, "resolution": "Готово"}
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "status" in response.json()

    def test_foreign_report_is_forbidden(self, anna, boris, client_for):
        report = ReportFactory.create(status=ReportStatus.IN_PROGRESS, taken_by=boris)

        response = client_for(anna).post(
            url(report, "resolve"), {"status": "fixed", "resolution": "Готово"}
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json() == {
            "detail": "Сообщение в работе у boris — закрыть его может только тот, кто взял."
        }
        report.refresh_from_db()
        assert report.status == ReportStatus.IN_PROGRESS

    def test_not_taken_report_is_conflict(self, anna, client_for):
        report = ReportFactory.create()

        response = client_for(anna).post(
            url(report, "resolve"), {"status": "fixed", "resolution": "Готово"}
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json() == {"detail": "Сообщение ещё не взято в работу."}

    def test_closed_report_is_conflict(self, anna, client_for):
        report = ReportFactory.create(status=ReportStatus.REJECTED, resolved_by=anna)

        response = client_for(anna).post(
            url(report, "resolve"), {"status": "fixed", "resolution": "Готово"}
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json() == {"detail": "Сообщение уже закрыто."}

    def test_report_closed_between_read_and_update(self, anna, client_for, mocker):
        report = ReportFactory.create(status=ReportStatus.IN_PROGRESS, taken_by=anna)
        stale = Report.objects.get(pk=report.pk)
        Report.objects.filter(pk=report.pk).update(status=ReportStatus.REJECTED, resolution="Нет")
        mocker.patch.object(ReportViewSet, "get_object", return_value=stale)

        response = client_for(anna).post(
            url(report, "resolve"), {"status": "fixed", "resolution": "Готово"}
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json() == {"detail": "Сообщение уже закрыто."}
        report.refresh_from_db()
        assert report.resolution == "Нет"

    def test_listener_cannot_resolve(self, listener, client_for):
        report = ReportFactory.create()

        response = client_for(listener).post(
            url(report, "resolve"), {"status": "fixed", "resolution": "Готово"}
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_unknown_report(self, anna, client_for):
        response = client_for(anna).post(
            f"{REPORTS}999999/resolve/", {"status": "fixed", "resolution": "Готово"}
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND


class TestRestrictions:
    def test_reports_are_not_edited_or_deleted(self, make_user, client_for):
        # У суперпользователя есть любые права, поэтому ответ показывает именно отсутствие метода.
        api = client_for(make_user(is_superuser=True))
        report = ReportFactory.create()

        assert api.patch(url(report), {"description": "Другое"}).status_code == (
            status.HTTP_405_METHOD_NOT_ALLOWED
        )
        assert api.put(url(report), {"description": "Другое"}).status_code == (
            status.HTTP_405_METHOD_NOT_ALLOWED
        )
        assert api.delete(url(report)).status_code == status.HTTP_405_METHOD_NOT_ALLOWED
        assert Report.objects.filter(pk=report.pk, description=report.description).exists()

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("get", REPORTS),
            ("get", f"{REPORTS}1/"),
            ("post", REPORTS),
            ("post", f"{REPORTS}1/take/"),
            ("post", f"{REPORTS}1/resolve/"),
        ],
    )
    def test_anonymous_gets_401(self, method, path):
        response = getattr(APIClient(), method)(path)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
