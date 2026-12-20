import time
from urllib.parse import urlencode

import pytest
from django.utils import timezone
from rest_framework import status

from apps.audio.preview import DENIED, LINK_LIFETIME, signer
from apps.catalog.models import AudioFormat
from apps.core.models import ServiceSettings
from apps.users.roles import Role
from tests.factories import AlbumFactory, TrackFactory

pytestmark = pytest.mark.django_db

TRACKS = "/api/v1/tracks/"
ALBUMS = "/api/v1/albums/"


@pytest.fixture
def listener(make_user):
    return make_user(Role.LISTENER)


@pytest.fixture
def api(listener, client_for):
    return client_for(listener)


@pytest.fixture
def collection(tmp_path):
    service = ServiceSettings.load()
    service.collection_path = str(tmp_path)
    service.save()
    return tmp_path


def put_file(collection, track, content=b"sound"):
    """Кладёт файл трека в папку коллекции и возвращает его байты."""
    file = collection / track.path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(content)
    return content


def link(track, user, kind="track", track_id=None):
    """Ссылка на прослушивание, собранная вручную — без карточки трека."""
    sign = signer.sign(f"{kind}:{track_id or track.pk}:{user.pk}")
    return f"{TRACKS}{track.pk}/audio/?{urlencode({'sign': sign})}"


class TestListen:
    def test_link_from_track_list(self, api, api_client, collection):
        track = TrackFactory.create(format=AudioFormat.MP3, path="Artist/Album/01.mp3")
        content = put_file(collection, track)
        url = api.get(TRACKS).json()["results"][0]["audio_url"]

        response = api_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        assert response["Content-Type"] == "audio/mpeg"
        assert b"".join(response.streaming_content) == content

    def test_link_from_album_card(self, api, api_client, collection):
        track = TrackFactory.create(path="Artist/Album/01.flac")
        content = put_file(collection, track)
        card = api.get(f"{ALBUMS}{track.album_id}/").json()
        url = card["discs"][0]["tracks"][0]["audio_url"]

        response = api_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        assert response["Content-Type"] == "audio/flac"
        assert b"".join(response.streaming_content) == content

    def test_nginx_serves_file_from_collection(self, api, api_client, collection, settings):
        settings.AUDIO_ACCEL_ROOT = str(collection.parent)
        track = TrackFactory.create(path="Artist/Album/01.flac")
        put_file(collection, track)
        url = api.get(TRACKS).json()["results"][0]["audio_url"]

        response = api_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        assert response["Content-Type"] == "audio/flac"
        assert response["X-Accel-Redirect"] == (
            f"/protected-music/{collection.name}/Artist/Album/01.flac"
        )
        assert response.content == b""

    def test_missing_file_is_not_found(self, listener, api_client, collection):
        track = TrackFactory.create()

        response = api_client.get(link(track, listener))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_trashed_album_is_not_found(self, listener, api_client, collection):
        track = TrackFactory.create(album=AlbumFactory.create(deleted_at=timezone.now()))
        put_file(collection, track)

        response = api_client.get(link(track, listener))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_signed_unknown_track_is_not_found(self, listener, api_client):
        sign = signer.sign(f"track:999999:{listener.pk}")

        response = api_client.get(f"{TRACKS}999999/audio/", {"sign": sign})

        assert response.status_code == status.HTTP_404_NOT_FOUND


class TestNotPlayable:
    def test_card_has_no_link(self, api):
        TrackFactory.create(format=AudioFormat.DSF, sample_rate=2_822_400, bit_depth=None)

        item = api.get(TRACKS).json()["results"][0]

        assert item["playable"] is False
        assert item["audio_url"] is None

    def test_signed_link_is_unsupported(self, listener, api_client, collection):
        track = TrackFactory.create(format=AudioFormat.DSF, path="Artist/Album/01.dsf")
        put_file(collection, track)

        response = api_client.get(link(track, listener))

        assert response.status_code == status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
        assert response.json() == {"detail": "Формат DSF браузер не играет."}


class TestForbidden:
    def test_no_sign(self, api_client, collection):
        track = TrackFactory.create()
        put_file(collection, track)

        response = api_client.get(f"{TRACKS}{track.pk}/audio/")

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json() == {"detail": DENIED}

    def test_broken_sign(self, api_client, collection):
        track = TrackFactory.create()
        put_file(collection, track)

        response = api_client.get(f"{TRACKS}{track.pk}/audio/", {"sign": "garbage"})

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_expired(self, listener, api_client, collection, mocker):
        track = TrackFactory.create()
        put_file(collection, track)
        url = link(track, listener)
        later = time.time() + LINK_LIFETIME.total_seconds() + 1
        mocker.patch("django.core.signing.time").time.return_value = later

        assert api_client.get(url).status_code == status.HTTP_403_FORBIDDEN

    def test_sign_of_other_track(self, listener, api_client, collection):
        track, other = TrackFactory.create_batch(2)
        put_file(collection, track)

        response = api_client.get(link(track, listener, track_id=other.pk))

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_sign_of_candidate_track(self, listener, api_client, collection):
        track = TrackFactory.create()
        put_file(collection, track)

        response = api_client.get(link(track, listener, kind="candidate"))

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_user_is_blocked(self, listener, api_client, collection):
        track = TrackFactory.create()
        put_file(collection, track)
        url = link(track, listener)
        listener.is_active = False
        listener.save()

        assert api_client.get(url).status_code == status.HTTP_403_FORBIDDEN

    def test_user_lost_permission(self, listener, api_client, collection):
        track = TrackFactory.create()
        put_file(collection, track)
        url = link(track, listener)
        listener.groups.clear()

        assert api_client.get(url).status_code == status.HTTP_403_FORBIDDEN

    def test_unknown_track_without_sign_does_not_say_it_is_missing(self, api_client):
        response = api_client.get(f"{TRACKS}999999/audio/")

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_right_to_view_candidates_is_not_enough(self, make_user, api_client, collection):
        track = TrackFactory.create()
        put_file(collection, track)
        user = make_user(permissions=("intake.view_candidatetrack",))

        response = api_client.get(link(track, user))

        assert response.status_code == status.HTTP_403_FORBIDDEN
