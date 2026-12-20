from urllib.parse import urlencode

import pytest
from rest_framework import status

from apps.audio.preview import DENIED, signer
from apps.catalog.models import AudioFormat
from apps.core.models import ServiceSettings
from apps.intake.models import CandidateStatus
from apps.users.roles import Role
from tests.factories import CandidateFactory, CandidateTrackFactory

pytestmark = pytest.mark.django_db

CANDIDATES = "/api/v1/candidates/"
ALBUM = "Artist - Album"


@pytest.fixture
def listener(make_user):
    return make_user(Role.LISTENER)


@pytest.fixture
def api(listener, client_for):
    return client_for(listener)


@pytest.fixture
def incoming(tmp_path):
    service = ServiceSettings.load()
    service.incoming_path = str(tmp_path)
    service.save()
    return tmp_path


@pytest.fixture
def candidate(listener):
    return CandidateFactory.create(path=ALBUM, status=CandidateStatus.READY, taken_by=listener)


def add_track(candidate, incoming, name="01.flac", content=b"sound", **fields):
    """Трек кандидата с файлом во Входящих; у треков образа файл один."""
    track = CandidateTrackFactory.create(candidate=candidate, path=f"{ALBUM}/{name}", **fields)
    file = incoming / track.path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(content)
    return track


def card_links(api, candidate):
    """Ссылки на прослушивание из карточки кандидата, по порядку треков."""
    response = api.get(f"{CANDIDATES}{candidate.pk}/")
    assert response.status_code == status.HTTP_200_OK
    return [track["audio_url"] for track in response.json()["tracks"]]


def audio_path(candidate, track_id):
    return f"{CANDIDATES}{candidate.pk}/tracks/{track_id}/audio/"


def link(candidate, track, user, kind="candidate"):
    """Ссылка на прослушивание, собранная вручную — без карточки кандидата."""
    sign = signer.sign(f"{kind}:{track.pk}:{user.pk}")
    return f"{audio_path(candidate, track.pk)}?{urlencode({'sign': sign})}"


class TestListen:
    def test_link_from_card(self, candidate, api, api_client, incoming):
        add_track(candidate, incoming, content=b"flac sound")
        [url] = card_links(api, candidate)

        response = api_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        assert response["Content-Type"] == "audio/flac"
        assert b"".join(response.streaming_content) == b"flac sound"

    def test_nginx_serves_file_from_incoming(self, candidate, api, api_client, incoming, settings):
        settings.AUDIO_ACCEL_ROOT = str(incoming.parent)
        add_track(candidate, incoming)
        [url] = card_links(api, candidate)

        response = api_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        assert response["Content-Type"] == "audio/flac"
        assert response["X-Accel-Redirect"] == (
            f"/protected-music/{incoming.name}/Artist%20-%20Album/01.flac"
        )
        assert response.content == b""

    def test_cue_image_is_served_whole(self, candidate, api, api_client, incoming):
        add_track(
            candidate, incoming, "image.flac", track_number=1, cue_start_ms=0, cue_end_ms=60_000
        )
        add_track(
            candidate,
            incoming,
            "image.flac",
            track_number=2,
            cue_start_ms=60_000,
            cue_end_ms=90_000,
        )

        for url in card_links(api, candidate):
            response = api_client.get(url)

            assert response.status_code == status.HTTP_200_OK
            assert b"".join(response.streaming_content) == b"sound"


class TestNotFound:
    @pytest.mark.parametrize(
        "candidate_status",
        [CandidateStatus.ADDING, CandidateStatus.ACCEPTED, CandidateStatus.REJECTED],
    )
    def test_files_are_not_in_incoming(
        self, candidate, api, api_client, incoming, candidate_status
    ):
        add_track(candidate, incoming)
        [url] = card_links(api, candidate)
        candidate.status = candidate_status
        candidate.save()

        assert api_client.get(url).status_code == status.HTTP_404_NOT_FOUND

    def test_track_of_other_candidate(self, candidate, listener, api_client, incoming):
        other = CandidateFactory.create(path="Other")
        track = add_track(other, incoming)

        response = api_client.get(link(candidate, track, listener))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_unknown_candidate(self, candidate, listener, api_client, incoming):
        track = add_track(candidate, incoming)
        sign = signer.sign(f"candidate:{track.pk}:{listener.pk}")

        response = api_client.get(f"{CANDIDATES}999999/tracks/{track.pk}/audio/", {"sign": sign})

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_missing_file(self, candidate, listener, api_client):
        track = CandidateTrackFactory.create(candidate=candidate, path=f"{ALBUM}/01.flac")

        response = api_client.get(link(candidate, track, listener))

        assert response.status_code == status.HTTP_404_NOT_FOUND


class TestNotPlayable:
    def test_card_has_no_link(self, candidate, api, incoming):
        add_track(candidate, incoming, "01.alac", format=AudioFormat.ALAC)

        track = api.get(f"{CANDIDATES}{candidate.pk}/").json()["tracks"][0]

        assert track["playable"] is False
        assert track["audio_url"] is None

    def test_signed_link_is_unsupported(self, candidate, listener, api_client, incoming):
        track = add_track(candidate, incoming, "01.dsf", format=AudioFormat.DSF)

        response = api_client.get(link(candidate, track, listener))

        assert response.status_code == status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
        assert response.json() == {"detail": "Формат DSF браузер не играет."}


class TestForbidden:
    def test_no_sign(self, candidate, api_client, incoming):
        track = add_track(candidate, incoming)

        response = api_client.get(audio_path(candidate, track.pk))

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json() == {"detail": DENIED}

    def test_sign_of_collection_track_with_same_id(self, candidate, listener, api_client, incoming):
        track = add_track(candidate, incoming)

        response = api_client.get(link(candidate, track, listener, kind="track"))

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_sign_of_other_track(self, candidate, listener, api_client, incoming):
        track = add_track(candidate, incoming, "01.flac")
        other = add_track(candidate, incoming, "02.flac")
        url = link(candidate, other, listener).replace(f"tracks/{other.pk}/", f"tracks/{track.pk}/")

        assert api_client.get(url).status_code == status.HTTP_403_FORBIDDEN

    def test_user_is_blocked(self, candidate, listener, api_client, incoming):
        track = add_track(candidate, incoming)
        url = link(candidate, track, listener)
        listener.is_active = False
        listener.save()

        assert api_client.get(url).status_code == status.HTTP_403_FORBIDDEN

    def test_right_to_view_collection_is_not_enough(
        self, candidate, make_user, api_client, incoming
    ):
        track = add_track(candidate, incoming)
        user = make_user(permissions=("catalog.view_track",))

        response = api_client.get(link(candidate, track, user))

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_unknown_candidate_without_sign_does_not_say_it_is_missing(self, api_client):
        response = api_client.get(f"{CANDIDATES}999999/tracks/1/audio/")

        assert response.status_code == status.HTTP_403_FORBIDDEN
