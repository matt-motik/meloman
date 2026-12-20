import shutil

import pytest

from apps.core.models import ServiceSettings
from apps.intake.images import ImageError, ImagePart, image_cuts
from tests.intake.test_analysis import cue, flac, run

pytestmark = pytest.mark.django_db

# Третий трек с паузой: INDEX 00 в 04:00:00, сам трек с 04:02:00.
THREE_TRACKS = """PERFORMER "Queen"
TITLE "A Kind Of Magic"
FILE "CDImage.wav" WAVE
  TRACK 01 AUDIO
    TITLE "One Vision"
    INDEX 01 00:00:00
  TRACK 02 AUDIO
    TITLE "A Kind Of Magic"
    INDEX 01 02:05:00
  TRACK 03 AUDIO
    TITLE "One Year Of Love"
    INDEX 00 04:00:00
    INDEX 01 04:02:00
"""
TWO_TRACKS = THREE_TRACKS.split("  TRACK 03")[0]
FOUR_TRACKS = (
    THREE_TRACKS + '  TRACK 04 AUDIO\n    TITLE "Pain Is So Close"\n    INDEX 01 04:30:00\n'
)
# 02:05:00 — кадр 9375, 04:02:00 — кадр 18 150.
SECOND, THIRD = 9375, 18_150


@pytest.fixture
def incoming(tmp_path):
    service = ServiceSettings.load()
    service.incoming_path = str(tmp_path)
    service.save()
    return tmp_path


def parts_of(candidate, root):
    tracks = list(candidate.tracks.order_by("disc_number", "track_number"))
    return tracks, image_cuts(root, tracks)


class TestImage:
    def test_boundaries_in_frames(self, incoming):
        flac(incoming, "Album/CDImage.flac", seconds=300)
        cue(incoming, "Album/CDImage.cue", THREE_TRACKS)
        candidate = run("Album")

        tracks, parts = parts_of(candidate, incoming)

        image = incoming / "Album/CDImage.flac"
        assert parts == {
            tracks[0].pk: ImagePart(image, 0, SECOND),
            tracks[1].pk: ImagePart(image, SECOND, THIRD),
            tracks[2].pk: ImagePart(image, THIRD, None),
        }

    @pytest.mark.parametrize("name", ["CDImage.CUE", "CDImage.cue~", "something else.cue"])
    def test_cue_the_same_way_as_analysis_finds_it(self, incoming, name):
        flac(incoming, "Album/CDImage.flac", seconds=300)
        cue(incoming, f"Album/{name}", THREE_TRACKS)
        candidate = run("Album")

        _, parts = parts_of(candidate, incoming)

        assert len(parts) == 3

    def test_image_in_the_root_of_incoming(self, incoming):
        flac(incoming, "CDImage.flac", seconds=300)
        cue(incoming, "CDImage.cue", TWO_TRACKS)
        candidate = run("")

        tracks, parts = parts_of(candidate, incoming)

        assert parts[tracks[1].pk] == ImagePart(incoming / "CDImage.flac", SECOND, None)

    def test_two_cds_side_by_side(self, incoming):
        flac(incoming, "Album/CD1.flac", seconds=300)
        flac(incoming, "Album/CD2.flac", seconds=300)
        first_disc = "REM DISCNUMBER 1\n" + TWO_TRACKS.replace("CDImage", "CD1")
        second_disc = "REM DISCNUMBER 2\n" + TWO_TRACKS.replace("CDImage", "CD2")
        cue(incoming, "Album/CD1.cue", first_disc)
        cue(incoming, "Album/CD2.cue", second_disc.replace("02:05:00", "03:10:00"))
        candidate = run("Album")

        tracks, parts = parts_of(candidate, incoming)

        assert len(tracks) == 4
        by_image = {(p.image.name, p.start_frame, p.end_frame) for p in parts.values()}
        assert by_image == {
            ("CD1.flac", 0, SECOND),
            ("CD1.flac", SECOND, None),
            ("CD2.flac", 0, 14_250),
            ("CD2.flac", 14_250, None),
        }
        assert {parts[t.pk].image.name for t in tracks if t.path.endswith("CD2.flac")} == {
            "CD2.flac"
        }

    def test_only_the_image_of_a_mixed_candidate(self, incoming):
        flac(incoming, "Album/CD1/CDImage.flac", seconds=300)
        cue(incoming, "Album/CD1/CDImage.cue", TWO_TRACKS)
        flac(incoming, "Album/CD2/01 - Song.flac", seconds=200)
        flac(incoming, "Album/CD2/02 - Song.flac", seconds=200)
        candidate = run("Album")

        tracks, parts = parts_of(candidate, incoming)

        assert len(tracks) == 4
        assert {t.path for t in tracks if t.pk in parts} == {"Album/CD1/CDImage.flac"}
        assert len(parts) == 2

    def test_cue_that_is_not_an_image_is_not_read(self, incoming):
        flac(incoming, "Album/01 - One Vision.flac", seconds=100)
        flac(incoming, "Album/02 - A Kind Of Magic.flac", seconds=100)
        cue(
            incoming,
            "Album/Queen.cue",
            'FILE "01 - One Vision.wav" WAVE\n  TRACK 01 AUDIO\n    INDEX 01 00:00:00\n'
            'FILE "02 - A Kind Of Magic.wav" WAVE\n  TRACK 02 AUDIO\n    INDEX 01 00:00:00\n',
        )
        candidate = run("Album")
        assert candidate.tracks.filter(cue_start_ms__isnull=False).count() == 2

        # Нарезать нечего, поэтому CUE может пропасть: он здесь не нужен.
        (incoming / "Album/Queen.cue").unlink()

        assert parts_of(candidate, incoming)[1] == {}

    def test_plain_tracks_without_cue(self, incoming):
        flac(incoming, "Album/01.flac")
        flac(incoming, "Album/02.flac")

        assert parts_of(run("Album"), incoming)[1] == {}

    def test_no_tracks(self, incoming):
        assert image_cuts(incoming, []) == {}


class TestCueNoLongerFits:
    @pytest.fixture
    def candidate(self, incoming):
        flac(incoming, "Album/CDImage.flac", seconds=300)
        cue(incoming, "Album/CDImage.cue", THREE_TRACKS)
        return run("Album")

    def test_cue_is_gone(self, incoming, candidate):
        (incoming / "Album/CDImage.cue").unlink()

        with pytest.raises(ImageError, match=r"Для образа «CDImage\.flac» не нашёлся CUE"):
            parts_of(candidate, incoming)

    def test_cue_is_broken(self, incoming, candidate):
        cue(incoming, "Album/CDImage.cue", 'PERFORMER "Queen"')

        with pytest.raises(ImageError) as caught:
            parts_of(candidate, incoming)

        assert "не нашёлся CUE" in str(caught.value)
        assert "CUE «CDImage.cue» не используется: В CUE нет ни одного аудиотрека." in str(
            caught.value
        )

    @pytest.mark.parametrize(("text", "now"), [(TWO_TRACKS, "1, 2"), (FOUR_TRACKS, "1, 2, 3, 4")])
    def test_number_of_tracks_changed(self, incoming, candidate, text, now):
        cue(incoming, "Album/CDImage.cue", text)

        with pytest.raises(ImageError) as caught:
            parts_of(candidate, incoming)

        assert str(caught.value) == (
            f"CUE образа «CDImage.flac» изменился после разбора: в нём треки {now}, "
            "а кандидат собран из 1, 2, 3."
        )

    def test_track_numbers_changed(self, incoming, candidate):
        cue(incoming, "Album/CDImage.cue", THREE_TRACKS.replace("TRACK 03", "TRACK 04"))

        with pytest.raises(ImageError, match="в нём треки 1, 2, 4, а кандидат собран из 1, 2, 3"):
            parts_of(candidate, incoming)

    def test_boundary_moved(self, incoming, candidate):
        cue(incoming, "Album/CDImage.cue", THREE_TRACKS.replace("02:05:00", "02:05:01"))

        with pytest.raises(ImageError, match=r"Границы трека 1 образа «CDImage\.flac»"):
            parts_of(candidate, incoming)

    def test_boundary_moved_in_the_last_track(self, incoming, candidate):
        cue(incoming, "Album/CDImage.cue", THREE_TRACKS.replace("04:02:00", "04:03:00"))

        with pytest.raises(ImageError, match="Границы трека 2"):
            parts_of(candidate, incoming)

    def test_image_got_shorter_than_the_cue(self, incoming, candidate):
        flac(incoming, "Album/CDImage.flac", seconds=100)

        with pytest.raises(ImageError, match=r"CUE «CDImage\.cue» в «Album»: .*за пределами файла"):
            parts_of(candidate, incoming)

    def test_image_is_unreadable(self, incoming, candidate):
        (incoming / "Album/CDImage.flac").write_bytes(b"not a flac")

        with pytest.raises(ImageError, match=r"Не удалось прочитать файл «CDImage\.flac»"):
            parts_of(candidate, incoming)

    def test_folder_is_gone(self, incoming, candidate):
        shutil.rmtree(incoming / "Album")

        with pytest.raises(ImageError, match="Не удалось прочитать папку «Album»"):
            parts_of(candidate, incoming)
