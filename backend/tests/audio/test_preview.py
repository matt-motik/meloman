import logging
import time
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from django.core.signing import TimestampSigner
from django.http import Http404, HttpResponse
from rest_framework.exceptions import PermissionDenied, UnsupportedMediaType
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory

from apps.audio.preview import (
    DENIED,
    LINK_LIFETIME,
    audio_response,
    audio_url,
    check_sign,
    signer,
)
from apps.catalog.models import AudioFormat
from apps.users.roles import Role
from tests.factories import CandidateTrackFactory, TrackFactory

pytestmark = pytest.mark.django_db

PERMISSION = "catalog.view_track"


@pytest.fixture
def listener(make_user):
    return make_user(Role.LISTENER)


def make_request(user=None, sign=None):
    raw = APIRequestFactory().get("/", {} if sign is None else {"sign": sign})
    request = Request(raw)
    request.user = user
    return request


def sign_for(user, kind="track", track_id=7):
    return signer.sign(f"{kind}:{track_id}:{user.pk}")


def sign_of(url):
    return parse_qs(urlsplit(url).query)["sign"][0]


def refused(request, kind="track", track_id="7", permission=PERMISSION):
    with pytest.raises(PermissionDenied) as error:
        check_sign(request, kind, track_id, permission)
    assert error.value.detail == DENIED


def clock_after(mocker, shift):
    """Часы подписи уходят вперёд, остальной код время не замечает."""
    mocker.patch("django.core.signing.time").time.return_value = time.time() + shift.total_seconds()


class TestAudioUrl:
    def test_collection_track(self, listener):
        track = TrackFactory.create()

        url = audio_url(make_request(listener), track)

        assert url is not None
        parts = urlsplit(url)
        assert (parts.scheme, parts.netloc) == ("http", "testserver")
        assert parts.path == f"/api/v1/tracks/{track.pk}/audio/"
        assert signer.unsign(sign_of(url)) == f"track:{track.pk}:{listener.pk}"

    def test_candidate_track(self, listener):
        track = CandidateTrackFactory.create()

        url = audio_url(make_request(listener), track)

        assert url is not None
        parts = urlsplit(url)
        assert parts.path == f"/api/v1/candidates/{track.candidate_id}/tracks/{track.pk}/audio/"
        assert signer.unsign(sign_of(url)) == f"candidate:{track.pk}:{listener.pk}"

    def test_none_without_request(self):
        assert audio_url(None, TrackFactory.create()) is None
        assert audio_url(None, CandidateTrackFactory.create()) is None

    @pytest.mark.parametrize(
        "audio_format",
        [
            AudioFormat.ALAC,
            AudioFormat.AIFF,
            AudioFormat.APE,
            AudioFormat.WAVPACK,
            AudioFormat.DSF,
            AudioFormat.DFF,
        ],
    )
    def test_none_if_browser_cannot_play(self, listener, audio_format):
        request = make_request(listener)

        assert audio_url(request, TrackFactory.create(format=audio_format)) is None
        assert audio_url(request, CandidateTrackFactory.create(format=audio_format)) is None


class TestCheckSign:
    def test_valid_sign_passes(self, listener):
        request = make_request(sign=sign_for(listener))

        check_sign(request, "track", "7", PERMISSION)

    def test_missing_sign(self):
        refused(make_request())

    @pytest.mark.parametrize("sign", ["", "garbage", "track:7:1:1xfL75:wrong"])
    def test_broken_sign(self, sign):
        refused(make_request(sign=sign))

    def test_tampered_sign(self, listener):
        sign = sign_for(listener)
        tampered = sign[:-1] + ("A" if sign[-1] != "A" else "B")

        refused(make_request(sign=tampered))

    def test_sign_with_other_salt(self, listener):
        sign = TimestampSigner().sign(f"track:7:{listener.pk}")

        refused(make_request(sign=sign))

    def test_expired(self, listener, mocker):
        request = make_request(sign=sign_for(listener))
        clock_after(mocker, LINK_LIFETIME + timedelta(seconds=1))

        refused(request)

    def test_still_valid_before_expiry(self, listener, mocker):
        request = make_request(sign=sign_for(listener))
        clock_after(mocker, LINK_LIFETIME - timedelta(seconds=1))

        check_sign(request, "track", "7", PERMISSION)

    def test_sign_for_other_kind(self, listener):
        refused(make_request(sign=sign_for(listener, kind="candidate")))

    def test_sign_for_other_track(self, listener):
        refused(make_request(sign=sign_for(listener, track_id=8)))

    def test_user_is_gone(self, listener):
        request = make_request(sign=sign_for(listener))
        listener.delete()

        refused(request)

    def test_user_is_blocked(self, make_user):
        blocked = make_user(Role.LISTENER, is_active=False)

        refused(make_request(sign=sign_for(blocked)))

    def test_user_lost_permission(self, make_user):
        nobody = make_user()

        refused(make_request(sign=sign_for(nobody)))

    def test_other_permission_is_checked(self, listener):
        refused(make_request(sign=sign_for(listener)), permission="catalog.change_track")


class TestAudioResponse:
    @pytest.mark.parametrize(
        ("audio_format", "content_type"),
        [
            (AudioFormat.FLAC, "audio/flac"),
            (AudioFormat.WAV, "audio/wav"),
            (AudioFormat.MP3, "audio/mpeg"),
            (AudioFormat.AAC, "audio/mp4"),
            (AudioFormat.VORBIS, "audio/ogg"),
            (AudioFormat.OPUS, "audio/ogg"),
        ],
    )
    def test_file_with_content_type(self, tmp_path, audio_format, content_type):
        file = tmp_path / "track"
        file.write_bytes(b"sound")

        response = audio_response(file, audio_format)

        assert response["Content-Type"] == content_type
        assert b"".join(response) == b"sound"
        response.close()

    @pytest.mark.parametrize(
        ("audio_format", "detail"),
        [
            (AudioFormat.DSF, "Формат DSF браузер не играет."),
            (AudioFormat.WAVPACK, "Формат WV браузер не играет."),
        ],
    )
    def test_format_is_checked_before_file(self, tmp_path, audio_format, detail):
        with pytest.raises(UnsupportedMediaType) as error:
            audio_response(tmp_path / "gone", audio_format)

        assert error.value.detail == detail

    def test_missing_file(self, tmp_path):
        with pytest.raises(Http404):
            audio_response(tmp_path / "gone.flac", AudioFormat.FLAC)


class TestNginxHandoff:
    def test_header_instead_of_file(self, tmp_path, settings):
        settings.AUDIO_ACCEL_ROOT = str(tmp_path)
        file = tmp_path / "collection" / "Группа" / "Да; нет #1? 100%.flac"
        file.parent.mkdir(parents=True)
        file.write_bytes(b"sound")

        response = audio_response(file, AudioFormat.FLAC)

        assert isinstance(response, HttpResponse)
        assert response.status_code == 200
        assert response["Content-Type"] == "audio/flac"
        assert response["X-Accel-Redirect"] == (
            "/protected-music/collection/%D0%93%D1%80%D1%83%D0%BF%D0%BF%D0%B0/"
            "%D0%94%D0%B0%3B%20%D0%BD%D0%B5%D1%82%20%231%3F%20100%25.flac"
        )
        assert response.content == b""

    def test_file_outside_root(self, tmp_path, settings, caplog):
        settings.AUDIO_ACCEL_ROOT = str(tmp_path / "music")
        file = tmp_path / "other" / "01.flac"
        file.parent.mkdir()
        file.write_bytes(b"sound")

        with caplog.at_level(logging.ERROR), pytest.raises(Http404):
            audio_response(file, AudioFormat.FLAC)

        assert "лежит вне папки" in caplog.text
        assert str(file) in caplog.text
        assert str(tmp_path / "music") in caplog.text

    def test_missing_file_is_not_found_before_header(self, tmp_path, settings):
        settings.AUDIO_ACCEL_ROOT = str(tmp_path)

        with pytest.raises(Http404):
            audio_response(tmp_path / "gone.flac", AudioFormat.FLAC)
