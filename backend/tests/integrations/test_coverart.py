import httpx
import pytest

from apps.integrations.coverart import CoverArt, CoverArtError, download, front_cover
from tests.conftest import coverart_json

RELEASE = "1d78017f-eeca-45ab-9bf2-681b67dfd464"
ARCHIVE = f"https://coverartarchive.org/release/{RELEASE}"


@pytest.fixture(autouse=True)
def musicbrainz_on(settings):
    settings.MUSICBRAINZ_ENABLED = True


def test_front_cover_with_thumbnails(coverart):
    route = coverart.get(f"release/{RELEASE}/").respond(json=coverart_json(RELEASE))

    found = front_cover(RELEASE)

    # Из двух картинок берётся лицевая; адреса — по https, иначе браузер режет смешанное содержимое.
    assert found == CoverArt(f"{ARCHIVE}/1-1200.jpg", f"{ARCHIVE}/1-500.jpg")
    assert route.calls.last.request.headers["User-Agent"].startswith("Meloman/")


def test_without_thumbnails_original_is_used(coverart):
    data = coverart_json(RELEASE)
    data["images"][1]["thumbnails"] = {"250": f"{ARCHIVE}/1-250.jpg"}
    coverart.get(f"release/{RELEASE}/").respond(json=data)

    assert front_cover(RELEASE) == CoverArt(f"{ARCHIVE}/1.jpg", f"{ARCHIVE}/1.jpg")


def test_redirect_to_archive_is_followed(coverart):
    coverart.get(f"release/{RELEASE}/").respond(
        307, headers={"Location": "https://archive.test/index.json"}
    )
    coverart.get(url="https://archive.test/index.json").respond(json=coverart_json(RELEASE))

    assert front_cover(RELEASE) is not None


def test_no_front_image(coverart):
    coverart.get(f"release/{RELEASE}/").respond(json=coverart_json(RELEASE, front=False))

    assert front_cover(RELEASE) is None


def test_release_without_cover(coverart):
    coverart.get(f"release/{RELEASE}/").respond(404)

    assert front_cover(RELEASE) is None


@pytest.mark.parametrize("status", [500, 503])
def test_server_error(coverart, status):
    coverart.get(f"release/{RELEASE}/").respond(status)

    with pytest.raises(CoverArtError, match=f"ошибкой {status}"):
        front_cover(RELEASE)


def test_no_connection(coverart):
    coverart.get(f"release/{RELEASE}/").mock(side_effect=httpx.ConnectTimeout("slow"))

    with pytest.raises(CoverArtError, match=r"нет связи \(ConnectTimeout\)"):
        front_cover(RELEASE)


@pytest.mark.parametrize(
    "body", [b"<html>not JSON</html>", b'{"release": "x"}', b'{"images": null}']
)
def test_broken_answer(coverart, body):
    coverart.get(f"release/{RELEASE}/").respond(content=body)

    with pytest.raises(CoverArtError, match="непонятно"):
        front_cover(RELEASE)


def test_disabled_musicbrainz_means_no_request(coverart, settings):
    settings.MUSICBRAINZ_ENABLED = False
    route = coverart.get(f"release/{RELEASE}/").respond(json=coverart_json(RELEASE))

    assert front_cover(RELEASE) is None
    assert not route.called


class TestDownload:
    URL = f"{ARCHIVE}/1-1200.jpg"

    def test_image_bytes(self, coverart):
        route = coverart.get(url=self.URL).respond(content=b"image")

        assert download(self.URL) == b"image"
        assert route.calls.last.request.headers["User-Agent"].startswith("Meloman/")

    def test_redirect_is_followed(self, coverart):
        coverart.get(url=self.URL).respond(
            307, headers={"Location": "https://archive.test/1-1200.jpg"}
        )
        coverart.get(url="https://archive.test/1-1200.jpg").respond(content=b"image")

        assert download(self.URL) == b"image"

    @pytest.mark.parametrize("status", [404, 503])
    def test_error_status(self, coverart, status):
        coverart.get(url=self.URL).respond(status)

        with pytest.raises(CoverArtError, match=f"ошибкой {status}"):
            download(self.URL)

    def test_no_connection(self, coverart):
        coverart.get(url=self.URL).mock(side_effect=httpx.ConnectTimeout("slow"))

        with pytest.raises(CoverArtError, match=r"нет связи \(ConnectTimeout\)"):
            download(self.URL)
