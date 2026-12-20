import io
import os
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image
from rest_framework import status

from apps.core.models import ServiceSettings
from apps.core.pictures import CACHE_CONTROL, DENIED, signer
from apps.intake.models import CoverSource
from apps.users.roles import Role
from tests.audio_files import make_flac
from tests.factories import CandidateCoverFactory, CandidateFactory
from tests.images import image_bytes, make_image

pytestmark = pytest.mark.django_db

ALBUM = "Artist - Album"


@pytest.fixture
def incoming(tmp_path):
    service = ServiceSettings.load()
    service.incoming_path = str(tmp_path)
    service.save()
    return tmp_path


@pytest.fixture
def candidate():
    return CandidateFactory.create(path=ALBUM)


@pytest.fixture
def api(make_user, client_for):
    return client_for(make_user(Role.LISTENER))


def preview_path(candidate, cover):
    return f"/api/v1/candidates/{candidate.pk}/covers/{cover.pk}/"


def preview_url(api, candidate, cover):
    """Ссылка на превью, как её отдаёт карточка кандидата."""
    covers = api.get(f"/api/v1/candidates/{candidate.pk}/").json()["covers"]
    return next(item["preview_url"] for item in covers if item["id"] == cover.pk)


def signed(path, version=0):
    """Ссылка, подписанная вручную, — без карточки кандидата."""
    return f"{path}?sign={signer.sign(f'{path}:{version}')}"


def folder_cover(candidate, name="cover.jpg", **fields):
    return CandidateCoverFactory.create(candidate=candidate, path=f"{ALBUM}/{name}", **fields)


def opened(response):
    return Image.open(io.BytesIO(response.content))


class TestCard:
    def test_covers_in_card(self, candidate, api):
        folder = folder_cover(candidate, width=600, height=400, file_size=1234, is_selected=True)
        embedded = CandidateCoverFactory.create(
            candidate=candidate, source=CoverSource.EMBEDDED, path=f"{ALBUM}/01.flac"
        )
        archive = CandidateCoverFactory.create(
            candidate=candidate,
            source=CoverSource.COVERARTARCHIVE,
            path="",
            url="https://coverartarchive.org/release/x/1-1200.jpg",
            preview_url="https://coverartarchive.org/release/x/1-500.jpg",
            width=None,
            height=None,
            file_size=None,
        )

        response = api.get(f"/api/v1/candidates/{candidate.pk}/")

        assert response.status_code == status.HTTP_200_OK
        covers = response.json()["covers"]
        for cover, item in zip((folder, embedded), covers[:2], strict=True):
            link = item.pop("preview_url")
            assert link.startswith(f"http://testserver{preview_path(candidate, cover)}?sign=")
        assert covers == [
            {
                "id": folder.pk,
                "source": "folder",
                "path": folder.path,
                "width": 600,
                "height": 400,
                "file_size": 1234,
                "is_selected": True,
            },
            {
                "id": embedded.pk,
                "source": "embedded",
                "path": embedded.path,
                "width": 600,
                "height": 600,
                "file_size": 40_000,
                "is_selected": False,
            },
            {
                "id": archive.pk,
                "source": "coverartarchive",
                "path": "",
                "width": None,
                "height": None,
                "file_size": None,
                "is_selected": False,
                "preview_url": "https://coverartarchive.org/release/x/1-500.jpg",
            },
        ]

    def test_no_covers(self, candidate, api):
        assert api.get(f"/api/v1/candidates/{candidate.pk}/").json()["covers"] == []

    def test_card_does_not_query_per_cover(self, candidate, api, django_assert_max_num_queries):
        for name in ("a.jpg", "b.jpg", "c.jpg", "d.jpg"):
            folder_cover(candidate, name)

        with django_assert_max_num_queries(25):
            api.get(f"/api/v1/candidates/{candidate.pk}/")


class TestLink:
    def test_stays_while_file_is_same(self, candidate, api, incoming):
        make_image(incoming / ALBUM / "cover.jpg")
        cover = folder_cover(candidate)

        assert preview_url(api, candidate, cover) == preview_url(api, candidate, cover)

    def test_changes_with_file(self, candidate, api, incoming):
        file = make_image(incoming / ALBUM / "cover.jpg")
        os.utime(file, times=(1_700_000_000, 1_700_000_000))
        cover = folder_cover(candidate)
        before = preview_url(api, candidate, cover)

        make_image(file, 800, 800, (1, 2, 3))
        os.utime(file, times=(1_700_000_100, 1_700_000_100))

        assert preview_url(api, candidate, cover) != before

    def test_embedded_changes_with_track(self, candidate, api, incoming):
        (incoming / ALBUM).mkdir()
        track = make_flac(incoming / ALBUM / "01.flac", picture=image_bytes(900, 600))
        os.utime(track, times=(1_700_000_000, 1_700_000_000))
        cover = CandidateCoverFactory.create(
            candidate=candidate, source=CoverSource.EMBEDDED, path=f"{ALBUM}/01.flac"
        )
        before = preview_url(api, candidate, cover)

        os.utime(track, times=(1_700_000_100, 1_700_000_100))

        assert preview_url(api, candidate, cover) != before

    def test_card_with_vanished_file(self, candidate, api, incoming):
        cover = folder_cover(candidate)

        link = preview_url(api, candidate, cover)

        assert link.startswith(f"http://testserver{preview_path(candidate, cover)}?sign=")


class TestPreview:
    def test_folder_image_is_shrunk_to_jpeg(self, candidate, api, api_client, incoming):
        make_image(incoming / ALBUM / "cover.png", 1200, 800)
        cover = folder_cover(candidate, "cover.png")

        response = api_client.get(preview_url(api, candidate, cover))

        assert response.status_code == status.HTTP_200_OK
        assert response["Content-Type"] == "image/jpeg"
        assert response["Cache-Control"] == CACHE_CONTROL
        image = opened(response)
        assert image.format == "JPEG"
        assert image.size == (500, 333)

    def test_small_image_is_not_enlarged(self, candidate, api, api_client, incoming):
        make_image(incoming / ALBUM / "cover.jpg", 40, 30)
        cover = folder_cover(candidate)

        response = api_client.get(preview_url(api, candidate, cover))

        assert opened(response).size == (40, 30)

    def test_transparent_image_becomes_rgb(self, candidate, api, api_client, incoming):
        (incoming / ALBUM).mkdir()
        Image.new("RGBA", (50, 50), (1, 2, 3, 0)).save(incoming / ALBUM / "cover.png")
        cover = folder_cover(candidate, "cover.png")

        image = opened(api_client.get(preview_url(api, candidate, cover)))

        assert (image.format, image.mode) == ("JPEG", "RGB")

    def test_embedded_picture(self, candidate, api, api_client, incoming):
        (incoming / ALBUM).mkdir()
        make_flac(incoming / ALBUM / "01.flac", picture=image_bytes(900, 600))
        cover = CandidateCoverFactory.create(
            candidate=candidate, source=CoverSource.EMBEDDED, path=f"{ALBUM}/01.flac"
        )

        response = api_client.get(preview_url(api, candidate, cover))

        assert response.status_code == status.HTTP_200_OK
        assert opened(response).size == (500, 333)

    def test_archive_cover_is_an_outside_link(self, candidate, api, api_client):
        cover = CandidateCoverFactory.create(
            candidate=candidate,
            source=CoverSource.COVERARTARCHIVE,
            path="",
            preview_url="https://coverartarchive.org/release/x/1-500.jpg",
        )

        link = preview_url(api, candidate, cover)
        response = api_client.get(signed(preview_path(candidate, cover)))

        assert link == "https://coverartarchive.org/release/x/1-500.jpg"
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_file_is_gone(self, candidate, api, api_client, incoming):
        cover = folder_cover(candidate)

        response = api_client.get(preview_url(api, candidate, cover))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_not_an_image(self, candidate, api, api_client, incoming):
        (incoming / ALBUM).mkdir()
        (incoming / ALBUM / "cover.jpg").write_bytes(b"not an image")
        cover = folder_cover(candidate)

        response = api_client.get(preview_url(api, candidate, cover))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_truncated_image(self, candidate, api, api_client, incoming):
        # Заголовок целый, поэтому как вариант картинка нашлась, а показать её нельзя.
        (incoming / ALBUM).mkdir()
        (incoming / ALBUM / "cover.jpg").write_bytes(image_bytes(300, 300, "PNG")[:60])
        cover = folder_cover(candidate)

        response = api_client.get(preview_url(api, candidate, cover))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_track_is_gone(self, candidate, api, api_client, incoming):
        cover = CandidateCoverFactory.create(
            candidate=candidate, source=CoverSource.EMBEDDED, path=f"{ALBUM}/01.flac"
        )

        response = api_client.get(preview_url(api, candidate, cover))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_picture_removed_from_track(self, candidate, api, api_client, incoming):
        (incoming / ALBUM).mkdir()
        make_flac(incoming / ALBUM / "01.flac", {"TITLE": "Song"})
        cover = CandidateCoverFactory.create(
            candidate=candidate, source=CoverSource.EMBEDDED, path=f"{ALBUM}/01.flac"
        )

        response = api_client.get(preview_url(api, candidate, cover))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_unknown_cover(self, candidate, api_client):
        response = api_client.get(signed(f"/api/v1/candidates/{candidate.pk}/covers/999999/"))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_cover_of_other_candidate(self, candidate, api_client, incoming):
        make_image(incoming / ALBUM / "cover.jpg")
        foreign = folder_cover(CandidateFactory.create())

        response = api_client.get(signed(preview_path(candidate, foreign)))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_unknown_candidate(self, api_client):
        response = api_client.get(signed("/api/v1/candidates/999999/covers/1/"))

        assert response.status_code == status.HTTP_404_NOT_FOUND


class TestSign:
    def test_without_sign(self, candidate, api_client):
        cover = folder_cover(candidate)

        response = api_client.get(preview_path(candidate, cover))

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json() == {"detail": DENIED}

    def test_damaged_sign(self, candidate, api, api_client, incoming):
        make_image(incoming / ALBUM / "cover.jpg")
        cover = folder_cover(candidate)

        response = api_client.get(preview_url(api, candidate, cover) + "x")

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_sign_of_other_cover(self, candidate, api, api_client, incoming):
        make_image(incoming / ALBUM / "cover.jpg")
        make_image(incoming / ALBUM / "back.jpg")
        cover = folder_cover(candidate)
        other = folder_cover(candidate, "back.jpg")
        sign = parse_qs(urlsplit(preview_url(api, candidate, other)).query)["sign"][0]

        response = api_client.get(preview_path(candidate, cover), {"sign": sign})

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_sign_of_other_candidate(self, candidate, api, api_client, incoming):
        make_image(incoming / ALBUM / "cover.jpg")
        cover = folder_cover(candidate)
        foreign = folder_cover(CandidateFactory.create(), "cover.jpg")
        sign = parse_qs(urlsplit(preview_url(api, foreign.candidate, foreign)).query)["sign"][0]

        response = api_client.get(preview_path(candidate, cover), {"sign": sign})

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_card_needs_right_to_view(self, candidate, make_user, client_for):
        folder_cover(candidate)

        response = client_for(make_user()).get(f"/api/v1/candidates/{candidate.pk}/")

        assert response.status_code == status.HTTP_403_FORBIDDEN
