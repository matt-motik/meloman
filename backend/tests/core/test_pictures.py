import os
from urllib.parse import parse_qs, urlsplit

import pytest
from django.http import HttpResponse
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory

from apps.core.pictures import (
    CACHE_CONTROL,
    DENIED,
    cacheable,
    check_picture_sign,
    picture_url,
    signer,
)

PATH = "/api/v1/albums/5/cover/"


def make_request(path=PATH, sign=None):
    return Request(APIRequestFactory().get(path, {} if sign is None else {"sign": sign}))


def sign_of(url):
    return parse_qs(urlsplit(url).query)["sign"][0]


def link(file):
    return picture_url(make_request("/"), "album-cover", {"pk": 5}, file)


def set_mtime(file, seconds):
    os.utime(file, times=(seconds, seconds))


@pytest.fixture
def file(tmp_path):
    file = tmp_path / "cover.jpg"
    file.write_bytes(b"image")
    return file


class TestPictureUrl:
    def test_absolute_and_signed(self, file):
        url = link(file)

        parts = urlsplit(url)
        assert (parts.scheme, parts.netloc, parts.path) == ("http", "testserver", PATH)
        assert signer.unsign(sign_of(url)) == f"{PATH}:{file.stat().st_mtime_ns}"

    def test_same_file_same_link(self, file):
        assert link(file) == link(file)

    def test_new_file_new_link(self, file):
        set_mtime(file, 1_700_000_000)
        before = link(file)

        set_mtime(file, 1_700_000_100)

        assert link(file) != before

    def test_missing_file(self, tmp_path):
        url = link(tmp_path / "gone.jpg")

        assert signer.unsign(sign_of(url)) == f"{PATH}:0"


class TestCheckPictureSign:
    def test_own_link(self, file):
        check_picture_sign(make_request(sign=sign_of(link(file))))

    def test_old_version_still_opens(self):
        check_picture_sign(make_request(sign=signer.sign(f"{PATH}:1")))

    @pytest.mark.parametrize(
        "sign",
        [
            None,
            "",
            "garbage",
            signer.sign(f"{PATH}:1")[:-1],
            signer.sign("/api/v1/albums/6/cover/:1"),
            signer.sign("/api/v1/albums/5/thumb/:1"),
        ],
        ids=["absent", "empty", "garbage", "damaged", "other-album", "other-picture"],
    )
    def test_refused(self, sign):
        with pytest.raises(PermissionDenied) as error:
            check_picture_sign(make_request(sign=sign))

        assert error.value.detail == DENIED


def test_cacheable():
    response = cacheable(HttpResponse(b"image"))

    assert response["Cache-Control"] == CACHE_CONTROL == "private, max-age=31536000"
