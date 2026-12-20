import io

import httpx
import pytest
from django.utils import timezone
from PIL import Image

from apps.core.models import ServiceSettings
from apps.intake import analysis, releases
from apps.intake.covers import CoverError, cover_jpeg, embedded_copy
from apps.intake.issues import IssueCode
from apps.intake.models import NO_COVER, CandidateCover, CandidateStatus, CoverSource
from apps.users.roles import Role
from tests.audio_files import make_flac
from tests.conftest import coverart_json, musicbrainz_json
from tests.images import image_bytes, make_image
from tests.intake.test_analysis import codes, run
from tests.intake.test_releases import JAPAN_FOLDER, JP_RISK, US_RISK, make_album, us_release

pytestmark = pytest.mark.django_db

ALBUM = "Artist - Album"
JP_ARCHIVE = f"https://coverartarchive.org/release/{JP_RISK}"
US_ARCHIVE = f"https://coverartarchive.org/release/{US_RISK}"


@pytest.fixture
def incoming(tmp_path):
    service = ServiceSettings.load()
    service.incoming_path = str(tmp_path)
    service.save()
    return tmp_path


@pytest.fixture
def risk(musicbrainz):
    """MusicBrainz отвечает про Megadeth — Risk: поиск, японское и американское издания."""

    def search(request):
        query = request.url.params["query"]
        name = "search_catno_tocp_65272" if query.startswith("catno:") else "search_risk"
        return httpx.Response(200, json=musicbrainz_json(name))

    musicbrainz.get("release/").mock(side_effect=search)
    musicbrainz.get(f"release/{JP_RISK}").respond(json=musicbrainz_json("release_risk_jp"))
    musicbrainz.get(f"release/{US_RISK}").respond(json=us_release())
    return musicbrainz


@pytest.fixture
def anna(make_user):
    return make_user(Role.INTAKE, username="anna")


def make_tracks(root, folder=ALBUM, *, count=2, pictures=()):
    """Треки альбома; `pictures[i]` — картинка в тегах трека с номером i + 1."""
    for number in range(1, count + 1):
        file = root / folder / f"{number:02} - Track {number}.flac"
        file.parent.mkdir(parents=True, exist_ok=True)
        picture = pictures[number - 1] if number <= len(pictures) else False
        tags = {"ARTIST": "Artist", "ALBUM": "Album", "TITLE": f"Track {number}"}
        make_flac(file, tags, picture=picture)


def reparse(candidate):
    candidate.status = CandidateStatus.NEW
    candidate.save()
    analysis.run_analysis(candidate.pk)
    candidate.refresh_from_db()


def keys(candidate):
    return [cover.key for cover in candidate.covers.all()]


def marked(candidate):
    return [cover.key for cover in candidate.covers.filter(is_selected=True)]


class TestFolderImages:
    def test_root_and_scan_folders(self, incoming):
        make_tracks(incoming)
        cover = make_image(incoming / ALBUM / "cover.jpg", 60, 40)
        make_image(incoming / ALBUM / "Scans" / "back.png", 30, 20)
        make_image(incoming / ALBUM / "Artwork" / "Booklet" / "page.WEBP", 10, 10)
        (incoming / ALBUM / "notes.txt").write_text("не картинка")

        candidate = run(ALBUM)

        assert keys(candidate) == [
            f"folder:{ALBUM}/Artwork/Booklet/page.WEBP",
            f"folder:{ALBUM}/Scans/back.png",
            f"folder:{ALBUM}/cover.jpg",
        ]
        found = candidate.covers.get(path=f"{ALBUM}/cover.jpg")
        assert (found.source, found.width, found.height) == (CoverSource.FOLDER, 60, 40)
        assert found.file_size == cover.stat().st_size
        assert found.url == found.preview_url == ""

    def test_broken_image_skipped(self, incoming):
        make_tracks(incoming)
        (incoming / ALBUM / "broken.jpg").write_bytes(b"not an image")
        make_image(incoming / ALBUM / "front.jpg")

        candidate = run(ALBUM)

        assert keys(candidate) == [f"folder:{ALBUM}/front.jpg"]
        assert not codes(candidate)

    def test_variants_replaced_on_reparse(self, incoming):
        make_tracks(incoming)
        make_image(incoming / ALBUM / "cover.jpg")
        candidate = run(ALBUM)
        first = candidate.covers.get().pk

        reparse(candidate)

        assert candidate.covers.count() == 1
        assert candidate.covers.get().pk != first


class TestEmbedded:
    def test_identical_pictures_make_one_variant(self, incoming):
        red, blue = image_bytes(40, 30), image_bytes(20, 20, color=(0, 0, 200))
        make_tracks(incoming, count=3, pictures=[red, red, blue])

        candidate = run(ALBUM)

        assert keys(candidate) == [
            f"embedded:{ALBUM}/01 - Track 1.flac",
            f"embedded:{ALBUM}/03 - Track 3.flac",
        ]
        first = candidate.covers.get(path=f"{ALBUM}/01 - Track 1.flac")
        assert (first.source, first.width, first.height) == (CoverSource.EMBEDDED, 40, 30)
        assert first.file_size == len(red)

    def test_unreadable_pictures_skipped(self, incoming):
        # Заглушка — не картинка; старая запись COVERART — не блок, прочитать её нельзя.
        make_tracks(incoming, count=1, pictures=[True])
        make_flac(
            incoming / ALBUM / "02 - Track 2.flac",
            {"ARTIST": "Artist", "ALBUM": "Album", "TITLE": "Track 2", "COVERART": "/9j/4AAQ"},
        )

        candidate = run(ALBUM)

        assert keys(candidate) == []
        assert not codes(candidate)


class TestArchive:
    def test_cover_of_marked_edition(self, incoming, risk, coverart):
        route = coverart.get(f"release/{JP_RISK}/").respond(json=coverart_json(JP_RISK))
        make_album(incoming, JAPAN_FOLDER, 13)

        candidate = run(JAPAN_FOLDER)

        cover = candidate.covers.get()
        assert cover.key == "coverartarchive"
        assert cover.url == f"{JP_ARCHIVE}/1-1200.jpg"
        assert cover.preview_url == f"{JP_ARCHIVE}/1-500.jpg"
        assert (cover.path, cover.width, cover.height, cover.file_size) == ("", None, None, None)
        assert marked(candidate) == ["coverartarchive"]
        assert route.call_count == 1

    def test_unavailable_archive_is_only_a_warning(self, incoming, risk, coverart):
        coverart.get(f"release/{JP_RISK}/").respond(503)
        make_album(incoming, JAPAN_FOLDER, 13)
        make_image(incoming / JAPAN_FOLDER / "cover.jpg")

        candidate = run(JAPAN_FOLDER)

        assert candidate.status == CandidateStatus.READY
        [issue] = [i for i in candidate.parse_errors if i["code"] == IssueCode.COVERART_UNAVAILABLE]
        assert issue["level"] == "warning"
        assert "503" in issue["message"]
        assert keys(candidate) == [f"folder:{JAPAN_FOLDER}/cover.jpg"]

    def test_edition_without_cover(self, incoming, risk):
        make_album(incoming, JAPAN_FOLDER, 13)

        candidate = run(JAPAN_FOLDER)

        assert keys(candidate) == []
        assert IssueCode.COVERART_UNAVAILABLE not in codes(candidate)

    def test_not_asked_when_no_edition_marked(self, incoming, risk, coverart):
        route = coverart.get(path__startswith="/release/").respond(404)
        make_album(incoming, JAPAN_FOLDER, 5)

        candidate = run(JAPAN_FOLDER)

        assert candidate.musicbrainz_release_id is None
        assert not route.called


class TestAutoMarking:
    @pytest.mark.parametrize(
        ("names", "expected"),
        [
            (["folder.jpg", "front.jpg", "cover.png", "big.jpg"], "cover.png"),
            (["front.jpg", "folder.jpg", "big.jpg"], "folder.jpg"),
            (["front.jpg", "big.jpg"], "front.jpg"),
            (["Cover.JPG", "big.jpg"], "Cover.JPG"),
        ],
    )
    def test_front_names_in_order(self, incoming, names, expected):
        make_tracks(incoming)
        for name in names:
            # Названные картинки мельче: имя важнее размера.
            make_image(incoming / ALBUM / name, *((600, 600) if name == "big.jpg" else (100, 100)))

        assert marked(run(ALBUM)) == [f"folder:{ALBUM}/{expected}"]

    def test_largest_in_root_folder(self, incoming):
        make_tracks(incoming)
        make_image(incoming / ALBUM / "a.jpg", 600, 600)
        make_image(incoming / ALBUM / "b.jpg", 800, 700)
        # Скан крупнее, но он не в корне альбома.
        make_image(incoming / ALBUM / "Scans" / "page.jpg", 2000, 2000)

        assert marked(run(ALBUM)) == [f"folder:{ALBUM}/b.jpg"]

    def test_scans_alone_are_not_marked(self, incoming):
        make_tracks(incoming)
        make_image(incoming / ALBUM / "Scans" / "page.jpg", 2000, 2000)

        candidate = run(ALBUM)

        assert keys(candidate) == [f"folder:{ALBUM}/Scans/page.jpg"]
        assert marked(candidate) == []

    def test_embedded_when_no_images_in_root(self, incoming):
        small, large = image_bytes(200, 200), image_bytes(700, 650, color=(0, 0, 200))
        make_tracks(incoming, count=2, pictures=[small, large])
        make_image(incoming / ALBUM / "Scans" / "page.jpg", 2000, 2000)

        assert marked(run(ALBUM)) == [f"embedded:{ALBUM}/02 - Track 2.flac"]

    def test_folder_image_wins_over_embedded(self, incoming):
        make_tracks(incoming, pictures=[image_bytes(900, 900)])
        make_image(incoming / ALBUM / "scan.jpg", 100, 100)

        assert marked(run(ALBUM)) == [f"folder:{ALBUM}/scan.jpg"]

    def test_archive_when_nothing_local(self, incoming, risk, coverart):
        coverart.get(f"release/{JP_RISK}/").respond(json=coverart_json(JP_RISK))
        make_album(incoming, JAPAN_FOLDER, 13)

        assert marked(run(JAPAN_FOLDER)) == ["coverartarchive"]

    @pytest.mark.parametrize(
        ("side", "with_archive", "expected"),
        [
            (300, True, "coverartarchive"),
            (499, True, "coverartarchive"),
            (500, True, "folder"),
            (600, True, "folder"),
            (300, False, "folder"),
        ],
    )
    def test_small_local_image_loses_to_archive(
        self, incoming, risk, coverart, side, with_archive, expected
    ):
        if with_archive:
            coverart.get(f"release/{JP_RISK}/").respond(json=coverart_json(JP_RISK))
        make_album(incoming, JAPAN_FOLDER, 13)
        # Длинная сторона — 500 и больше, значит картинка годится, какой бы узкой она ни была.
        make_image(incoming / JAPAN_FOLDER / "cover.jpg", side, side // 2)

        [key] = marked(run(JAPAN_FOLDER))

        assert key.partition(":")[0] == expected

    def test_small_embedded_picture_loses_to_archive_too(self, incoming, risk, coverart):
        coverart.get(f"release/{JP_RISK}/").respond(json=coverart_json(JP_RISK))
        make_album(incoming, JAPAN_FOLDER, 13)
        make_flac(
            incoming / JAPAN_FOLDER / "01 - Track 1.flac",
            {"ARTIST": "Megadeth", "ALBUM": "Risk", "TITLE": "Track 1"},
            picture=image_bytes(100, 100),
        )

        assert marked(run(JAPAN_FOLDER)) == ["coverartarchive"]


class TestReparseKeepsChoice:
    @pytest.fixture
    def candidate(self, incoming):
        make_tracks(incoming, pictures=[image_bytes(300, 300)])
        make_image(incoming / ALBUM / "cover.jpg", 600, 600)
        make_image(incoming / ALBUM / "extra.jpg", 100, 100)
        return run(ALBUM)

    def test_auto_choice_stays_automatic(self, candidate):
        assert candidate.cover_choice == ""
        assert marked(candidate) == [f"folder:{ALBUM}/cover.jpg"]

    @pytest.mark.parametrize(
        "choice", [f"folder:{ALBUM}/extra.jpg", f"embedded:{ALBUM}/01 - Track 1.flac"]
    )
    def test_chosen_variant_stays_marked(self, candidate, choice):
        candidate.cover_choice = choice
        candidate.save()

        reparse(candidate)

        assert marked(candidate) == [choice]
        assert candidate.cover_choice == choice
        assert IssueCode.COVER_MISSING not in codes(candidate)

    def test_no_cover_stays_no_cover(self, candidate):
        candidate.cover_choice = NO_COVER
        candidate.save()

        reparse(candidate)

        assert marked(candidate) == []
        assert candidate.cover_choice == NO_COVER
        assert len(keys(candidate)) == 3
        assert IssueCode.COVER_MISSING not in codes(candidate)

    def test_vanished_file_falls_back_with_warning(self, candidate, incoming):
        candidate.cover_choice = f"folder:{ALBUM}/extra.jpg"
        candidate.save()
        (incoming / ALBUM / "extra.jpg").unlink()

        reparse(candidate)

        assert candidate.cover_choice == ""
        assert marked(candidate) == [f"folder:{ALBUM}/cover.jpg"]
        [issue] = [i for i in candidate.parse_errors if i["code"] == IssueCode.COVER_MISSING]
        assert issue["level"] == "warning"
        assert issue["path"] == f"{ALBUM}/extra.jpg"

    def test_vanished_archive_cover(self, candidate):
        candidate.cover_choice = "coverartarchive"
        candidate.save()

        reparse(candidate)

        assert candidate.cover_choice == ""
        [issue] = [i for i in candidate.parse_errors if i["code"] == IssueCode.COVER_MISSING]
        assert issue["path"] == ""


class TestEditionChange:
    @pytest.fixture
    def candidate(self, incoming, risk, coverart, anna):
        coverart.get(f"release/{JP_RISK}/").respond(json=coverart_json(JP_RISK))
        make_album(incoming, JAPAN_FOLDER, 13)
        make_image(incoming / JAPAN_FOLDER / "cover.jpg", 300, 300)
        candidate = run(JAPAN_FOLDER)
        candidate.status = CandidateStatus.IN_PROGRESS
        candidate.taken_by = anna
        candidate.taken_at = timezone.now()
        candidate.save()
        return candidate

    def test_archive_cover_of_new_edition_replaces_old(self, candidate, coverart, anna):
        coverart.get(f"release/{US_RISK}/").respond(json=coverart_json(US_RISK))
        assert marked(candidate) == ["coverartarchive"]

        releases.choose_release(candidate, anna, US_RISK)

        cover = candidate.covers.get(source=CoverSource.COVERARTARCHIVE)
        assert cover.url == f"{US_ARCHIVE}/1-1200.jpg"
        assert cover.is_selected
        assert candidate.covers.count() == 2

    def test_new_edition_without_cover_falls_back_to_local(self, candidate, anna):
        releases.choose_release(candidate, anna, US_RISK)

        assert keys(candidate) == [f"folder:{JAPAN_FOLDER}/cover.jpg"]
        assert marked(candidate) == [f"folder:{JAPAN_FOLDER}/cover.jpg"]

    def test_chosen_archive_cover_is_forgotten_when_new_edition_has_none(self, candidate, anna):
        candidate.cover_choice = "coverartarchive"
        candidate.save()

        releases.choose_release(candidate, anna, US_RISK)

        candidate.refresh_from_db()
        assert candidate.cover_choice == ""
        assert marked(candidate) == [f"folder:{JAPAN_FOLDER}/cover.jpg"]

    def test_chosen_archive_cover_follows_the_edition(self, candidate, coverart, anna):
        coverart.get(f"release/{US_RISK}/").respond(json=coverart_json(US_RISK))
        candidate.cover_choice = "coverartarchive"
        candidate.save()

        releases.choose_release(candidate, anna, US_RISK)

        candidate.refresh_from_db()
        assert candidate.cover_choice == "coverartarchive"
        assert marked(candidate) == ["coverartarchive"]

    @pytest.mark.parametrize("choice", [f"folder:{JAPAN_FOLDER}/cover.jpg", NO_COVER])
    def test_other_choices_are_not_touched(self, candidate, coverart, anna, choice):
        coverart.get(f"release/{US_RISK}/").respond(json=coverart_json(US_RISK))
        candidate.cover_choice = choice
        candidate.save()

        releases.choose_release(candidate, anna, US_RISK)

        candidate.refresh_from_db()
        assert candidate.cover_choice == choice
        assert marked(candidate) == ([] if choice == NO_COVER else [choice])
        assert candidate.covers.filter(source=CoverSource.COVERARTARCHIVE).count() == 1

    def test_unavailable_archive_does_not_block_the_choice(self, candidate, coverart, anna):
        coverart.get(f"release/{US_RISK}/").respond(503)

        releases.choose_release(candidate, anna, US_RISK)

        candidate.refresh_from_db()
        assert str(candidate.musicbrainz_release_id) == US_RISK
        assert marked(candidate) == [f"folder:{JAPAN_FOLDER}/cover.jpg"]


def picture(data):
    """Формат и размер картинки по её байтам."""
    with Image.open(io.BytesIO(data)) as image:
        return image.format, image.size


class TestCoverJpeg:
    ARCHIVE_URL = "https://coverartarchive.org/release/x/1-1200.jpg"

    def test_jpeg_is_taken_as_it_is(self, tmp_path):
        original = image_bytes(60, 40)
        (tmp_path / "Album").mkdir()
        (tmp_path / "Album" / "front.jpg").write_bytes(original)
        cover = CandidateCover(source=CoverSource.FOLDER, path="Album/front.jpg")

        assert cover_jpeg(cover, tmp_path) == original

    @pytest.mark.parametrize("kind", ["PNG", "GIF", "WEBP", "TIFF"])
    def test_other_formats_become_jpeg(self, tmp_path, kind):
        (tmp_path / "front.img").write_bytes(image_bytes(60, 40, kind))
        cover = CandidateCover(source=CoverSource.FOLDER, path="front.img")

        assert picture(cover_jpeg(cover, tmp_path)) == ("JPEG", (60, 40))

    def test_picture_from_tags(self, tmp_path):
        original = image_bytes(60, 40)
        make_flac(tmp_path / "01.flac", picture=original)
        cover = CandidateCover(source=CoverSource.EMBEDDED, path="01.flac")

        assert cover_jpeg(cover, tmp_path) == original

    def test_png_from_tags_becomes_jpeg(self, tmp_path):
        make_flac(tmp_path / "01.flac", picture=image_bytes(60, 40, "PNG"))
        cover = CandidateCover(source=CoverSource.EMBEDDED, path="01.flac")

        assert picture(cover_jpeg(cover, tmp_path)) == ("JPEG", (60, 40))

    def test_archive_image_is_downloaded(self, tmp_path, coverart):
        original = image_bytes(60, 40)
        coverart.get(url=self.ARCHIVE_URL).respond(content=original)
        cover = CandidateCover(source=CoverSource.COVERARTARCHIVE, url=self.ARCHIVE_URL)

        assert cover_jpeg(cover, tmp_path) == original

    def test_archive_failure_asks_to_choose_another(self, tmp_path, coverart):
        coverart.get(url=self.ARCHIVE_URL).respond(503)
        cover = CandidateCover(source=CoverSource.COVERARTARCHIVE, url=self.ARCHIVE_URL)

        with pytest.raises(CoverError) as error:
            cover_jpeg(cover, tmp_path)

        assert str(error.value) == (
            "Cover Art Archive ответил ошибкой 503. Выберите другую обложку или подтвердите позже."
        )

    def test_not_a_picture(self, tmp_path):
        (tmp_path / "front.jpg").write_text("не картинка")
        cover = CandidateCover(source=CoverSource.FOLDER, path="front.jpg")

        with pytest.raises(CoverError, match=r"«front\.jpg» не открывается как картинка"):
            cover_jpeg(cover, tmp_path)

    def test_picture_gone_from_tags(self, tmp_path):
        make_flac(tmp_path / "01.flac")
        cover = CandidateCover(source=CoverSource.EMBEDDED, path="01.flac")

        with pytest.raises(CoverError, match=r"«01\.flac» не открывается как картинка"):
            cover_jpeg(cover, tmp_path)


class TestEmbeddedCopy:
    def test_large_picture_shrinks_to_1000_px(self):
        result = embedded_copy(image_bytes(1500, 1000))

        assert picture(result) == ("JPEG", (1000, 667))

    @pytest.mark.parametrize("size", [(600, 400), (1000, 1000)])
    def test_small_picture_is_not_touched(self, size):
        original = image_bytes(*size)

        assert embedded_copy(original) is original

    def test_broken_picture(self):
        with pytest.raises(CoverError, match="Не удалось уменьшить обложку"):
            embedded_copy(b"not a picture")
