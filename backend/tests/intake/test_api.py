from datetime import datetime, timedelta

import pytest
from django.core.cache import cache
from rest_framework import status

from apps.core.models import ServiceSettings
from apps.intake import tasks
from apps.intake.issues import ISSUE_DESCRIPTIONS, IssueCode, error, warning
from apps.intake.models import CandidateStatus, ProposalField, ProposalSource
from apps.users.roles import Role
from tests.factories import (
    AlbumFactory,
    ArtistFactory,
    CandidateFactory,
    CandidateTrackFactory,
    ProposalFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db

SCAN = "/api/v1/scan/"
CANDIDATES = "/api/v1/candidates/"


@pytest.fixture
def listener_api(make_user, client_for):
    return client_for(make_user(Role.LISTENER))


@pytest.fixture
def intake_api(make_user, client_for):
    return client_for(make_user(Role.INTAKE))


@pytest.fixture
def delay(mocker):
    return mocker.patch.object(tasks.scan_incoming, "delay")


def results(response):
    assert response.status_code == status.HTTP_200_OK
    return response.json()["results"]


def set_interval(minutes: int) -> None:
    service = ServiceSettings.load()
    service.scan_interval_minutes = minutes
    service.save()


class TestStartScan:
    def test_intake_role_starts_scan(self, intake_api, delay):
        response = intake_api.post(SCAN)

        assert response.status_code == status.HTTP_202_ACCEPTED
        assert response.json() == {"detail": "Сканирование запущено."}
        delay.assert_called_once()
        assert delay.call_args.kwargs["user_id"] is not None

    def test_listener_cannot_start_scan(self, listener_api, delay):
        response = listener_api.post(SCAN)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        delay.assert_not_called()

    def test_conflict_while_scan_runs(self, intake_api, delay):
        with tasks.scan_lock():
            response = intake_api.post(SCAN)

        assert response.status_code == status.HTTP_409_CONFLICT
        assert "уже идёт" in response.json()["detail"]
        delay.assert_not_called()


class TestScanState:
    def test_nothing_yet(self, listener_api):
        set_interval(0)

        data = listener_api.get(SCAN).json()

        assert data == {
            "running": False,
            "started_at": None,
            "finished_at": None,
            "completed": None,
            "summary": None,
            "next_run_at": None,
        }

    def test_running(self, listener_api):
        with tasks.scan_lock():
            assert listener_api.get(SCAN).json()["running"] is True

    def test_last_scan_and_next_run(self, listener_api, tmp_path):
        service = ServiceSettings.load()
        service.incoming_path = str(tmp_path)
        service.scan_interval_minutes = 60
        service.save()
        (tmp_path / "Help!").mkdir()

        tasks.scan_incoming()

        data = listener_api.get(SCAN).json()
        started = tasks.last_scan_started()
        assert started is not None
        assert data["completed"] is True
        assert data["summary"]["writing"] == 0
        assert data["summary"]["errors"] == []
        assert data["finished_at"] is not None
        next_run = datetime.fromisoformat(data["next_run_at"])
        assert next_run == started + timedelta(minutes=60)

    def test_incoming_missing(self, listener_api, tmp_path):
        service = ServiceSettings.load()
        service.incoming_path = str(tmp_path / "not-mounted")
        service.save()

        tasks.scan_incoming()

        data = listener_api.get(SCAN).json()
        assert data["completed"] is False
        assert data["summary"] is None

    def test_first_run_is_soon(self, listener_api):
        set_interval(60)
        cache.delete(tasks.LAST_SCAN_KEY)

        next_run = listener_api.get(SCAN).json()["next_run_at"]

        assert next_run is not None

    def test_user_without_role_cannot_see(self, make_user, client_for):
        response = client_for(make_user()).get(SCAN)

        assert response.status_code == status.HTTP_403_FORBIDDEN


class TestCandidateList:
    def test_listener_sees_queue(self, listener_api):
        candidate = CandidateFactory.create(
            status=CandidateStatus.READY,
            detected_artist="BEATLES",
            confidence=75,
            quality="FLAC 16-44",
            parse_errors=[warning(IssueCode.ENCODING_FIXED, "cp1251")],
        )
        CandidateTrackFactory.create_batch(2, candidate=candidate)

        item = results(listener_api.get(CANDIDATES))[0]

        assert item["id"] == candidate.pk
        assert item["status"] == "ready"
        assert item["status_display"] == "Готов к проверке"
        assert item["detected_artist"] == "BEATLES"
        assert item["track_count"] == 2
        assert (item["error_count"], item["warning_count"]) == (0, 1)
        assert item["duplicate_album_id"] is None
        assert item["taken_by"] is None

    def test_taken_by(self, listener_api):
        user = UserFactory.create(username="anna")
        CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=user)

        item = results(listener_api.get(CANDIDATES))[0]

        assert item["taken_by"] == {"id": user.pk, "username": "anna"}

    def test_read_only(self, make_user, client_for):
        api = client_for(make_user(is_superuser=True))
        candidate = CandidateFactory.create()

        assert api.post(CANDIDATES, {}).status_code == status.HTTP_405_METHOD_NOT_ALLOWED
        response = api.delete(f"{CANDIDATES}{candidate.pk}/")
        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED

    def test_user_without_role_cannot_read(self, make_user, client_for):
        response = client_for(make_user()).get(CANDIDATES)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_filter_by_several_statuses(self, listener_api):
        ready = CandidateFactory.create(status=CandidateStatus.READY)
        failed = CandidateFactory.create(status=CandidateStatus.ERROR)
        CandidateFactory.create(status=CandidateStatus.NEW)

        found = results(listener_api.get(CANDIDATES, {"status": ["ready", "error"]}))

        assert {c["id"] for c in found} == {ready.pk, failed.pk}

    def test_filter_by_source(self, listener_api):
        wanted = CandidateFactory.create(path="Beatles Discography/Help!")
        CandidateFactory.create(path="Queen/A Kind Of Magic")

        found = results(listener_api.get(CANDIDATES, {"source": "Beatles Discography"}))

        assert [c["id"] for c in found] == [wanted.pk]

    @pytest.mark.parametrize(("value", "expected"), [("true", "with"), ("false", "without")])
    def test_filter_by_duplicate(self, listener_api, value, expected):
        candidates = {
            "with": CandidateFactory.create(duplicate_album=AlbumFactory.create()),
            "without": CandidateFactory.create(),
        }

        found = results(listener_api.get(CANDIDATES, {"has_duplicate": value}))

        assert [c["id"] for c in found] == [candidates[expected].pk]

    def test_search(self, listener_api):
        wanted = CandidateFactory.create(detected_album="Через все времена")
        CandidateFactory.create(detected_album="Help!")

        found = results(listener_api.get(CANDIDATES, {"search": "времена"}))

        assert [c["id"] for c in found] == [wanted.pk]

    def test_queue_order_and_confidence_order(self, listener_api):
        first = CandidateFactory.create(confidence=90)
        second = CandidateFactory.create(confidence=40)

        queue = results(listener_api.get(CANDIDATES))
        weakest = results(listener_api.get(CANDIDATES, {"ordering": "confidence"}))

        assert [c["id"] for c in queue] == [first.pk, second.pk]
        assert [c["id"] for c in weakest] == [second.pk, first.pk]

    def test_queries_do_not_grow_with_queue(self, listener_api, django_assert_max_num_queries):
        for _ in range(10):
            candidate = CandidateFactory.create(taken_by=UserFactory.create())
            CandidateTrackFactory.create_batch(3, candidate=candidate)

        # Пользователь, его права и группы, подсчёт и сама страница.
        with django_assert_max_num_queries(6):
            assert len(results(listener_api.get(CANDIDATES))) == 10


class TestCandidateCard:
    def test_card(self, listener_api):
        artist = ArtistFactory.create(name="The Beatles")
        album = AlbumFactory.create(artist=artist, title="Help!", quality="FLAC 16-44")
        candidate = CandidateFactory.create(
            status=CandidateStatus.READY,
            detected_artist="BEATLES",
            detected_album="Help!",
            parse_errors=[error(IssueCode.CUE_ERROR, "Трек 03 за концом файла", "Help!")],
            musicbrainz_releases=[
                {
                    "id": "4f1e0c6b-0000-4000-8000-000000000001",
                    "title": "Help!",
                    "artist": "The Beatles",
                    "country": "GB",
                    "date": "1965-08-06",
                    "label": "Parlophone",
                    "catalog_number": "PCS 3071",
                    "track_count": 14,
                    "disc_count": 1,
                    "media": "CD",
                    "release_group_id": "",
                    "score": 100,
                }
            ],
            duplicate_album=album,
        )
        track = CandidateTrackFactory.create(
            candidate=candidate, disc_number=1, track_number=1, path="Help!/01.flac"
        )
        ProposalFactory.create(
            candidate=candidate,
            proposed_value="The Beatles",
            source=ProposalSource.DICTIONARY,
            confidence=95,
            is_selected=True,
        )
        ProposalFactory.create(
            candidate=candidate,
            track=track,
            field=ProposalField.TRACK_TITLE,
            proposed_value="Help!",
            current_value="HELP!",
        )

        data = listener_api.get(f"{CANDIDATES}{candidate.pk}/").json()

        assert data["parse_errors"][0]["code"] == "cue_error"
        assert [p["source"] for p in data["proposals"]] == ["dictionary"]
        assert data["proposals"][0]["field_display"] == "Исполнитель"
        assert data["tracks"][0]["quality"] == "FLAC 16-44"
        assert data["tracks"][0]["duration"] == "3:00"
        assert data["tracks"][0]["proposals"][0]["current_value"] == "HELP!"
        assert data["musicbrainz_releases"][0]["catalog_number"] == "PCS 3071"
        assert data["similar_artists"][0]["name"] == "The Beatles"
        assert data["collection_albums"][0]["id"] == album.pk
        assert data["duplicate_album_id"] == album.pk

    def test_new_artist_without_similar(self, listener_api):
        candidate = CandidateFactory.create(detected_artist="")

        data = listener_api.get(f"{CANDIDATES}{candidate.pk}/").json()

        assert data["similar_artists"] == []
        assert data["collection_albums"] == []

    def test_accepted_points_to_album(self, listener_api):
        album = AlbumFactory.create()
        accepted = CandidateFactory.create(status=CandidateStatus.ACCEPTED, album=album)
        waiting = CandidateFactory.create()

        assert listener_api.get(f"{CANDIDATES}{accepted.pk}/").json()["album"] == album.pk
        assert listener_api.get(f"{CANDIDATES}{waiting.pk}/").json()["album"] is None

    def test_missing_candidate(self, listener_api):
        response = listener_api.get(f"{CANDIDATES}999999/")

        assert response.status_code == status.HTTP_404_NOT_FOUND


def test_issue_codes_described():
    assert set(ISSUE_DESCRIPTIONS) == set(IssueCode)


def test_schema_documents_issue_codes(client):
    schema = client.get("/api/schema/", HTTP_ACCEPT="application/json").json()

    description = schema["paths"]["/api/v1/candidates/{id}/"]["get"]["description"]
    assert "`catalog_number_mismatch`" in description
    assert "Достоверность варианта" in description
