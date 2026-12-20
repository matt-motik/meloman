from pathlib import PurePosixPath

import pytest
from django.utils import timezone

from apps.catalog.models import AudioFormat
from apps.core.models import ServiceSettings
from apps.intake.chosen import chosen_album
from apps.intake.models import DuplicateDecision, ProposalField
from apps.intake.target import candidate_target, expected_quality, image_problem
from tests.factories import (
    AlbumFactory,
    CandidateFactory,
    CandidateTrackFactory,
    ProposalFactory,
)

pytestmark = pytest.mark.django_db

FOLDER = "The Beatles/1965 - Help! [FLAC 16-44]"
DSD_MESSAGE = (
    "Образ DSD с CUE нельзя нарезать без перекодирования — положите альбом "
    "файлами по трекам или отклоните."
)


@pytest.fixture
def collection(tmp_path):
    service = ServiceSettings.load()
    service.collection_path = str(tmp_path / "collection")
    service.save()
    (tmp_path / "collection").mkdir()
    return tmp_path / "collection"


def touch(root, path):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(b"x")


def candidate_of(*tracks, artist="The Beatles", album="Help!", year="1965", **fields):
    """Кандидат с выбранными исполнителем, альбомом, годом и названиями треков.

    Трек задаётся словарём: поля `CandidateTrackFactory` и `title`.
    """
    candidate = CandidateFactory.create(new_artist_name=artist, **fields)
    for field, value in ((ProposalField.ALBUM, album), (ProposalField.YEAR, year)):
        if value:
            ProposalFactory.create(
                candidate=candidate, field=field, proposed_value=value, is_selected=True
            )
    for number, spec in enumerate(tracks, start=1):
        spec = {"track_number": number, "title": f"Track {number}", **spec}
        title = spec.pop("title")
        track = CandidateTrackFactory.create(candidate=candidate, **spec)
        ProposalFactory.create(
            candidate=candidate,
            track=track,
            field=ProposalField.TRACK_TITLE,
            proposed_value=title,
            is_selected=True,
        )
    return candidate


def image_tracks(audio_format, count=2, **extra):
    return [
        {"path": "Album/CDImage.flac", "format": audio_format, **extra, "title": f"Song {n}"}
        for n in range(1, count + 1)
    ]


class TestRegularFiles:
    def test_flac_tracks(self, collection):
        candidate = candidate_of({"title": "Yesterday"}, {"title": "Help!"})

        target = candidate_target(candidate)

        assert target.album_folder == PurePosixPath(FOLDER)
        assert [str(path) for path in target.files.values()] == [
            f"{FOLDER}/01 - Yesterday.flac",
            f"{FOLDER}/02 - Help!.flac",
        ]
        assert set(target.files) == set(candidate.tracks.values_list("pk", flat=True))
        assert target.quality == "FLAC 16-44"
        assert target.problems == []
        assert target.image_problem is None

    def test_other_formats_keep_extension_and_format(self, collection):
        tracks = [
            {"path": "Album/01.M4A", "format": AudioFormat.ALAC, "bit_depth": 24, "title": "A"},
            {"path": "Album/02.m4a", "format": AudioFormat.ALAC, "bit_depth": 24, "title": "B"},
        ]

        target = candidate_target(candidate_of(*tracks, year=""))

        assert [path.name for path in target.files.values()] == ["01 - A.m4a", "02 - B.m4a"]
        assert target.quality == "ALAC 24-44"

    def test_lossy_quality_has_average_bitrate(self, collection):
        tracks = [
            {"path": "Album/01.mp3", "format": AudioFormat.MP3, "bit_depth": None, "bitrate": 320},
            {"path": "Album/02.mp3", "format": AudioFormat.MP3, "bit_depth": None, "bitrate": 256},
        ]

        target = candidate_target(candidate_of(*tracks, year=""))

        assert target.quality == "MP3 288"
        assert target.album_folder == PurePosixPath("The Beatles/Help! [MP3 288]")

    def test_dsd_tracks_in_separate_files(self, collection):
        tracks = [
            {
                "path": "Album/01.dsf",
                "format": AudioFormat.DSF,
                "sample_rate": 2_822_400,
                "bit_depth": None,
            }
        ]

        target = candidate_target(candidate_of(*tracks, year=""))

        assert target.image_problem is None
        assert target.quality == "DSD64"
        assert [path.name for path in target.files.values()] == ["01 - Track 1.dsf"]

    def test_candidate_without_tracks(self, collection):
        target = candidate_target(candidate_of())

        assert target.album_folder == PurePosixPath("The Beatles/1965 - Help!")
        assert target.quality == ""
        assert target.files == {}

    def test_passed_values_are_used(self, collection, django_assert_num_queries):
        candidate = candidate_of({})
        chosen = chosen_album(candidate)

        # Альбом ищется в базе одним запросом: значения кандидата заново не читаются.
        with django_assert_num_queries(2):
            target = candidate_target(candidate, chosen)

        assert target.problems == []


class TestImage:
    @pytest.mark.parametrize(
        "audio_format",
        [
            AudioFormat.FLAC,
            AudioFormat.APE,
            AudioFormat.WAVPACK,
            AudioFormat.WAV,
            AudioFormat.AIFF,
            AudioFormat.ALAC,
        ],
    )
    def test_lossless_image_is_cut_into_flac(self, collection, audio_format):
        tracks = image_tracks(audio_format, bit_depth=24, sample_rate=96_000)

        target = candidate_target(candidate_of(*tracks, year=""))

        assert target.quality == "FLAC 24-96"
        assert target.album_folder == PurePosixPath("The Beatles/Help! [FLAC 24-96]")
        assert [path.name for path in target.files.values()] == [
            "01 - Song 1.flac",
            "02 - Song 2.flac",
        ]

    def test_single_track_of_a_file_is_not_an_image(self, collection):
        tracks = [{"path": "Album/01.wv", "format": AudioFormat.WAVPACK, "title": "A"}]

        target = candidate_target(candidate_of(*tracks, year=""))

        assert [path.name for path in target.files.values()] == ["01 - A.wv"]
        assert target.quality == "WV 16-44"

    def test_image_and_files_in_one_album(self, collection):
        tracks = [
            *image_tracks(AudioFormat.WAV, bit_depth=24, sample_rate=96_000),
            {"path": "Album/03.m4a", "format": AudioFormat.ALAC, "title": "Bonus"},
        ]

        target = candidate_target(candidate_of(*tracks, year=""))

        # Качество альбома — самое частое среди будущих файлов.
        assert target.quality == "FLAC 24-96"
        assert [path.suffix for path in target.files.values()] == [".flac", ".flac", ".m4a"]

    def test_image_on_each_disc(self, collection):
        tracks = [
            {"disc_number": 1, "track_number": 1, "path": "CD1/image.flac", "title": "A"},
            {"disc_number": 1, "track_number": 2, "path": "CD1/image.flac", "title": "B"},
            {"disc_number": 2, "track_number": 1, "path": "CD2/image.flac", "title": "C"},
            {"disc_number": 2, "track_number": 2, "path": "CD2/image.flac", "title": "D"},
        ]

        target = candidate_target(candidate_of(*tracks, year=""))

        assert target.problems == []
        assert {path.suffix for path in target.files.values()} == {".flac"}
        assert len(target.files) == 4

    def test_dsd_image_is_not_laid_out(self, collection):
        tracks = image_tracks(AudioFormat.DSF, sample_rate=2_822_400, bit_depth=None)
        candidate = candidate_of(*tracks)

        target = candidate_target(candidate)

        assert target.image_problem == DSD_MESSAGE
        assert target.album_folder is None
        assert target.files == {}
        assert target.problems == []
        assert image_problem(chosen_album(candidate)) == DSD_MESSAGE

    def test_dff_image_too(self, collection):
        tracks = image_tracks(AudioFormat.DFF, sample_rate=5_644_800, bit_depth=None)

        assert image_problem(chosen_album(candidate_of(*tracks))) == DSD_MESSAGE

    @pytest.mark.parametrize(
        ("audio_format", "name"),
        [
            (AudioFormat.MP3, "MP3"),
            (AudioFormat.VORBIS, "OGG"),
            (AudioFormat.AAC, "AAC"),
            (AudioFormat.OPUS, "Opus"),
        ],
    )
    def test_lossy_image_is_not_laid_out(self, collection, audio_format, name):
        tracks = image_tracks(audio_format, bit_depth=None, bitrate=192)
        candidate = candidate_of(*tracks)

        target = candidate_target(candidate)

        assert target.image_problem == (
            f"Образ {name} с CUE нельзя точно нарезать без перекодирования — "
            "положите альбом файлами по трекам или отклоните."
        )
        assert target.album_folder is None
        assert target.files == {}

    def test_first_bad_image_is_named(self, collection):
        tracks = [
            {"path": "CD1/image.mp3", "format": AudioFormat.MP3, "bit_depth": None},
            {"path": "CD1/image.mp3", "format": AudioFormat.MP3, "bit_depth": None},
            {"path": "CD2/image.dsf", "format": AudioFormat.DSF, "bit_depth": None},
            {"path": "CD2/image.dsf", "format": AudioFormat.DSF, "bit_depth": None},
        ]

        problem = image_problem(chosen_album(candidate_of(*tracks)))

        assert problem is not None
        assert problem.startswith("Образ MP3 с CUE")

    def test_lossless_image_is_fine(self, collection):
        for audio_format in (AudioFormat.FLAC, AudioFormat.APE, AudioFormat.WAVPACK):
            tracks = image_tracks(audio_format)

            assert image_problem(chosen_album(candidate_of(*tracks))) is None

    def test_lossy_in_separate_files_is_fine(self, collection):
        tracks = [
            {"path": "Album/01.mp3", "format": AudioFormat.MP3, "bit_depth": None, "bitrate": 320},
            {"path": "Album/02.mp3", "format": AudioFormat.MP3, "bit_depth": None, "bitrate": 320},
        ]

        candidate = candidate_of(*tracks)
        target = candidate_target(candidate)

        assert image_problem(chosen_album(candidate)) is None
        assert target.image_problem is None
        assert [path.suffix for path in target.files.values()] == [".mp3", ".mp3"]


class TestExpectedQuality:
    def test_image_becomes_flac(self):
        tracks = image_tracks(AudioFormat.APE, bit_depth=24, sample_rate=96_000)

        assert expected_quality(chosen_album(candidate_of(*tracks))) == "FLAC 24-96"

    def test_files_keep_their_quality(self):
        tracks = [{"path": "Album/01.ape", "format": AudioFormat.APE}]

        assert expected_quality(chosen_album(candidate_of(*tracks))) == "APE 16-44"

    def test_no_tracks(self):
        assert expected_quality(chosen_album(candidate_of())) == ""


class TestDiscs:
    def test_two_discs_go_to_subfolders(self, collection):
        candidate = candidate_of(
            {"disc_number": 1, "track_number": 1, "title": "A"},
            {"disc_number": 2, "track_number": 1, "title": "B"},
        )

        target = candidate_target(candidate)

        assert [str(path) for path in target.files.values()] == [
            f"{FOLDER}/CD1/01 - A.flac",
            f"{FOLDER}/CD2/01 - B.flac",
        ]
        assert target.album_folder == PurePosixPath(FOLDER)

    def test_one_disc_has_no_subfolder(self, collection):
        target = candidate_target(candidate_of({"disc_number": 2}))

        assert len(next(iter(target.files.values())).parts) == 3

    def test_disc_in_template_needs_no_subfolder(self, collection):
        service = ServiceSettings.load()
        service.folder_template = "{artist}/{album}/{disc}-{track:02} - {title}"
        service.save()
        candidate = candidate_of(
            {"disc_number": 1, "track_number": 1, "title": "A"},
            {"disc_number": 2, "track_number": 1, "title": "B"},
        )

        target = candidate_target(candidate)

        assert [str(path) for path in target.files.values()] == [
            "The Beatles/Help!/1-01 - A.flac",
            "The Beatles/Help!/2-01 - B.flac",
        ]


class TestLayoutErrors:
    def test_error_becomes_a_problem(self, collection):
        service = ServiceSettings.load()
        service.folder_template = "{genre}/{artist}/{album}/{title}"
        service.save()

        target = candidate_target(candidate_of({}))

        assert target.album_folder is None
        assert target.files == {}
        assert target.quality == "FLAC 16-44"
        assert target.problems == [
            "В шаблоне папок часть пути «{genre}» получается пустой — укажите жанр."
        ]

    def test_same_file_twice(self, collection):
        candidate = candidate_of(
            {"track_number": 1, "title": "A"}, {"track_number": 1, "title": "A"}
        )

        target = candidate_target(candidate)

        assert len(target.problems) == 1
        assert "один файл" in target.problems[0]


class TestOccupied:
    def test_folder_on_disk(self, collection):
        touch(collection, f"{FOLDER}/01 - Other.flac")

        target = candidate_target(candidate_of({}))

        assert target.problems == [
            f"Папка «{FOLDER}» в коллекции уже есть — файлы не сливаются. "
            "Укажите издание или выберите «заменить»."
        ]
        # Раскладка при этом построена: по ней видно, что именно занято.
        assert target.album_folder == PurePosixPath(FOLDER)
        assert len(target.files) == 1

    def test_active_album_in_database(self, collection):
        AlbumFactory.create(path=FOLDER)

        target = candidate_target(candidate_of({}))

        assert len(target.problems) == 1
        assert FOLDER in target.problems[0]

    def test_disk_and_database_give_one_problem(self, collection):
        AlbumFactory.create(path=FOLDER)
        touch(collection, f"{FOLDER}/01.flac")

        assert len(candidate_target(candidate_of({})).problems) == 1

    def test_trashed_album_does_not_block(self, collection):
        AlbumFactory.create(path=FOLDER, deleted_at=timezone.now())

        assert candidate_target(candidate_of({})).problems == []

    def test_other_path_does_not_block(self, collection):
        touch(collection, "The Beatles/1965 - Help! [FLAC 24-96]/01.flac")
        AlbumFactory.create(path="The Beatles/Help!")

        assert candidate_target(candidate_of({})).problems == []

    def test_no_collection_folder(self, tmp_path):
        service = ServiceSettings.load()
        service.collection_path = str(tmp_path / "missing")
        service.save()

        assert candidate_target(candidate_of({})).problems == []

    def test_new_edition_with_same_folder(self, collection):
        album = AlbumFactory.create(path=FOLDER)
        candidate = candidate_of(
            {}, duplicate_decision=DuplicateDecision.NEW_EDITION, duplicate_album=album
        )

        target = candidate_target(candidate)

        assert "Укажите издание или выберите «заменить»" in target.problems[0]


class TestReplace:
    def test_own_folder_of_replaced_album_is_free(self, collection):
        album = AlbumFactory.create(path=FOLDER)
        touch(collection, f"{FOLDER}/01 - Old.flac")
        candidate = candidate_of(
            {}, duplicate_decision=DuplicateDecision.REPLACE, duplicate_album=album
        )

        target = candidate_target(candidate)

        assert target.problems == []
        assert target.album_folder == PurePosixPath(FOLDER)

    def test_other_folder_of_replaced_album_stays_busy(self, collection):
        album = AlbumFactory.create(path="The Beatles/Help! (old)")
        touch(collection, f"{FOLDER}/01.flac")
        candidate = candidate_of(
            {}, duplicate_decision=DuplicateDecision.REPLACE, duplicate_album=album
        )

        target = candidate_target(candidate)

        assert target.problems == [
            f"Папка «{FOLDER}» в коллекции уже есть — файлы не сливаются. Укажите другое издание."
        ]

    def test_other_album_in_database_blocks(self, collection):
        album = AlbumFactory.create(path="The Beatles/Help! (old)")
        AlbumFactory.create(path=FOLDER)
        candidate = candidate_of(
            {}, duplicate_decision=DuplicateDecision.REPLACE, duplicate_album=album
        )

        assert len(candidate_target(candidate).problems) == 1

    def test_replace_without_album_is_an_ordinary_add(self, collection):
        touch(collection, f"{FOLDER}/01.flac")
        candidate = candidate_of({}, duplicate_decision=DuplicateDecision.REPLACE)

        assert len(candidate_target(candidate).problems) == 1


class TestExtend:
    @pytest.fixture
    def album(self):
        return AlbumFactory.create(path="The Beatles/Help! (Box)")

    def extend(self, album, *tracks):
        return candidate_of(
            *tracks, duplicate_decision=DuplicateDecision.EXTEND, duplicate_album=album
        )

    def test_new_discs_go_into_the_album_folder(self, collection, album):
        candidate = self.extend(
            album,
            {"disc_number": 2, "track_number": 1, "title": "A"},
            {"disc_number": 3, "track_number": 1, "title": "B"},
        )

        target = candidate_target(candidate)

        assert target.album_folder == PurePosixPath("The Beatles/Help! (Box)")
        assert [str(path) for path in target.files.values()] == [
            "The Beatles/Help! (Box)/CD2/01 - A.flac",
            "The Beatles/Help! (Box)/CD3/01 - B.flac",
        ]
        assert target.problems == []

    def test_one_new_disc_still_gets_a_subfolder(self, collection, album):
        target = candidate_target(self.extend(album, {"disc_number": 2, "title": "A"}))

        assert str(next(iter(target.files.values()))) == "The Beatles/Help! (Box)/CD2/01 - A.flac"

    def test_existing_album_folder_is_not_a_conflict(self, collection, album):
        touch(collection, "The Beatles/Help! (Box)/CD1/01 - A.flac")
        AlbumFactory.create(path=FOLDER)

        target = candidate_target(self.extend(album, {"disc_number": 2}))

        assert target.problems == []

    def test_existing_disc_folder_is_a_conflict(self, collection, album):
        touch(collection, "The Beatles/Help! (Box)/CD2/01 - Other.flac")
        candidate = self.extend(
            album,
            {"disc_number": 2, "track_number": 1, "title": "A"},
            {"disc_number": 2, "track_number": 2, "title": "B"},
            {"disc_number": 3, "track_number": 1, "title": "C"},
        )

        target = candidate_target(candidate)

        # Папка диска одна на два трека — и сообщение одно; свободный диск 3 не мешает.
        assert target.problems == [
            "Папка «The Beatles/Help! (Box)/CD2» в коллекции уже есть — "
            "«Дополнить» не заменяет и не сливает файлы."
        ]

    def test_existing_file_is_a_conflict_when_disc_is_in_the_name(self, collection, album):
        service = ServiceSettings.load()
        service.folder_template = "{artist}/{album}/{disc}-{track:02} - {title}"
        service.save()
        touch(collection, "The Beatles/Help! (Box)/2-01 - A.flac")
        candidate = self.extend(
            album,
            {"disc_number": 2, "track_number": 1, "title": "A"},
            {"disc_number": 3, "track_number": 1, "title": "B"},
        )

        target = candidate_target(candidate)

        assert target.problems == [
            "Файл «The Beatles/Help! (Box)/2-01 - A.flac» в коллекции уже есть — "
            "«Дополнить» не заменяет и не сливает файлы."
        ]

    def test_template_album_part_is_not_needed(self, collection, album):
        service = ServiceSettings.load()
        service.folder_template = "{genre}/{artist}/{title}"
        service.save()

        target = candidate_target(self.extend(album, {"disc_number": 2, "title": "A"}))

        assert target.problems == []
        assert target.album_folder == PurePosixPath("The Beatles/Help! (Box)")

    def test_extend_without_album_is_an_ordinary_add(self, collection):
        candidate = candidate_of({}, duplicate_decision=DuplicateDecision.EXTEND)

        assert candidate_target(candidate).album_folder == PurePosixPath(FOLDER)
