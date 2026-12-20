import io

import pytest
from PIL import Image
from rest_framework import status

from apps.core.models import ServiceSettings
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


def preview_url(candidate, cover):
    return f"/api/v1/candidates/{candidate.pk}/covers/{cover.pk}/"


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
        assert response.json()["covers"] == [
            {
                "id": folder.pk,
                "source": "folder",
                "path": folder.path,
                "width": 600,
                "height": 400,
                "file_size": 1234,
                "is_selected": True,
                "preview_url": f"http://testserver{preview_url(candidate, folder)}",
            },
            {
                "id": embedded.pk,
                "source": "embedded",
                "path": embedded.path,
                "width": 600,
                "height": 600,
                "file_size": 40_000,
                "is_selected": False,
                "preview_url": f"http://testserver{preview_url(candidate, embedded)}",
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


class TestPreview:
    def test_folder_image_is_shrunk_to_jpeg(self, candidate, api, incoming):
        make_image(incoming / ALBUM / "cover.png", 1200, 800)
        cover = folder_cover(candidate, "cover.png")

        response = api.get(preview_url(candidate, cover))

        assert response.status_code == status.HTTP_200_OK
        assert response["Content-Type"] == "image/jpeg"
        image = opened(response)
        assert image.format == "JPEG"
        assert image.size == (500, 333)

    def test_small_image_is_not_enlarged(self, candidate, api, incoming):
        make_image(incoming / ALBUM / "cover.jpg", 40, 30)
        cover = folder_cover(candidate)

        assert opened(api.get(preview_url(candidate, cover))).size == (40, 30)

    def test_transparent_image_becomes_rgb(self, candidate, api, incoming):
        (incoming / ALBUM).mkdir()
        Image.new("RGBA", (50, 50), (1, 2, 3, 0)).save(incoming / ALBUM / "cover.png")
        cover = folder_cover(candidate, "cover.png")

        image = opened(api.get(preview_url(candidate, cover)))

        assert (image.format, image.mode) == ("JPEG", "RGB")

    def test_embedded_picture(self, candidate, api, incoming):
        (incoming / ALBUM).mkdir()
        make_flac(incoming / ALBUM / "01.flac", picture=image_bytes(900, 600))
        cover = CandidateCoverFactory.create(
            candidate=candidate, source=CoverSource.EMBEDDED, path=f"{ALBUM}/01.flac"
        )

        response = api.get(preview_url(candidate, cover))

        assert response.status_code == status.HTTP_200_OK
        assert opened(response).size == (500, 333)

    def test_archive_cover_redirects(self, candidate, api):
        cover = CandidateCoverFactory.create(
            candidate=candidate,
            source=CoverSource.COVERARTARCHIVE,
            path="",
            preview_url="https://coverartarchive.org/release/x/1-500.jpg",
        )

        response = api.get(preview_url(candidate, cover))

        assert response.status_code == status.HTTP_302_FOUND
        assert response["Location"] == "https://coverartarchive.org/release/x/1-500.jpg"

    def test_file_is_gone(self, candidate, api, incoming):
        cover = folder_cover(candidate)

        assert api.get(preview_url(candidate, cover)).status_code == status.HTTP_404_NOT_FOUND

    def test_not_an_image(self, candidate, api, incoming):
        (incoming / ALBUM).mkdir()
        (incoming / ALBUM / "cover.jpg").write_bytes(b"not an image")
        cover = folder_cover(candidate)

        assert api.get(preview_url(candidate, cover)).status_code == status.HTTP_404_NOT_FOUND

    def test_truncated_image(self, candidate, api, incoming):
        # Заголовок целый, поэтому как вариант картинка нашлась, а показать её нельзя.
        (incoming / ALBUM).mkdir()
        (incoming / ALBUM / "cover.jpg").write_bytes(image_bytes(300, 300, "PNG")[:60])
        cover = folder_cover(candidate)

        assert api.get(preview_url(candidate, cover)).status_code == status.HTTP_404_NOT_FOUND

    def test_track_is_gone(self, candidate, api, incoming):
        cover = CandidateCoverFactory.create(
            candidate=candidate, source=CoverSource.EMBEDDED, path=f"{ALBUM}/01.flac"
        )

        assert api.get(preview_url(candidate, cover)).status_code == status.HTTP_404_NOT_FOUND

    def test_picture_removed_from_track(self, candidate, api, incoming):
        (incoming / ALBUM).mkdir()
        make_flac(incoming / ALBUM / "01.flac", {"TITLE": "Song"})
        cover = CandidateCoverFactory.create(
            candidate=candidate, source=CoverSource.EMBEDDED, path=f"{ALBUM}/01.flac"
        )

        assert api.get(preview_url(candidate, cover)).status_code == status.HTTP_404_NOT_FOUND

    def test_unknown_cover(self, candidate, api):
        response = api.get(f"/api/v1/candidates/{candidate.pk}/covers/999999/")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_cover_of_other_candidate(self, candidate, api, incoming):
        make_image(incoming / ALBUM / "cover.jpg")
        foreign = folder_cover(CandidateFactory.create())

        assert api.get(preview_url(candidate, foreign)).status_code == status.HTTP_404_NOT_FOUND

    def test_unknown_candidate(self, api):
        assert api.get("/api/v1/candidates/999999/covers/1/").status_code == 404


class TestAccess:
    def test_anonymous(self, candidate, api_client):
        cover = folder_cover(candidate)

        response = api_client.get(preview_url(candidate, cover))

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_without_right_to_view(self, candidate, make_user, client_for):
        cover = folder_cover(candidate)

        response = client_for(make_user()).get(preview_url(candidate, cover))

        assert response.status_code == status.HTTP_403_FORBIDDEN
