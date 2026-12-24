from datetime import timedelta
from pathlib import PurePosixPath

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.audit.models import JournalAction, JournalEntry
from apps.core.models import CaseStyle, ServiceSettings
from apps.intake import analysis
from apps.intake.issues import IssueCode
from apps.intake.models import (
    Candidate,
    CandidateStatus,
    Proposal,
    ProposalField,
    ProposalSource,
)
from tests.audio_files import make_dsf, make_flac
from tests.factories import (
    AlbumFactory,
    ArtistFactory,
    CandidateFactory,
    ProposalFactory,
    TrackFactory,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def incoming(tmp_path):
    service = ServiceSettings.load()
    service.incoming_path = str(tmp_path)
    service.save()
    return tmp_path


def flac(root, path, *, seconds=10.0, bits=16, sample_rate=44_100, picture=False, **tags):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    return make_flac(
        file, tags, seconds=seconds, bits=bits, sample_rate=sample_rate, picture=picture
    )


def cue(root, path, text, encoding="utf-8"):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(text.encode(encoding))


def mojibake(text):
    return text.encode("cp1251").decode("latin-1")


def run(path):
    candidate = CandidateFactory.create(path=path, status=CandidateStatus.NEW)
    analysis.run_analysis(candidate.pk)
    candidate.refresh_from_db()
    return candidate


def codes(candidate):
    return [issue["code"] for issue in candidate.parse_errors]


def selected(candidate, field, track=None):
    proposal = candidate.proposals.get(field=field, track=track, is_selected=True)
    return proposal.proposed_value, proposal.source


def variants(candidate, field, track=None):
    return {
        p.source: (p.proposed_value, p.confidence)
        for p in candidate.proposals.filter(field=field, track=track)
    }


DEMO_CUE = """REM GENRE "Британский рок"
REM DATE 1965
PERFORMER "BEATLES"
TITLE "Помощь!"
FILE "CDImage.wav" WAVE
  TRACK 01 AUDIO
    TITLE "Вчера"
    PERFORMER "BEATLES"
    INDEX 01 00:00:00
  TRACK 02 AUDIO
    TITLE "Помогите!"
    PERFORMER "BEATLES"
    INDEX 01 02:05:00
"""


class TestDemoAlbum:
    def test_dirty_image_with_cue(self, incoming):
        ArtistFactory.create(name="The Beatles")
        flac(
            incoming,
            "BEATLES - Помощь!/CDImage.flac",
            seconds=300,
            ARTIST="BEATLES",
            ALBUM=mojibake("Помощь!"),
            GENRE=mojibake("Британский рок"),
            COMMENT=mojibake("Переиздание с оригинальных плёнок"),
            DATE="1965",
        )
        cue(incoming, "BEATLES - Помощь!/CDImage.cue", DEMO_CUE, "cp1251")

        candidate = run("BEATLES - Помощь!")

        assert candidate.status == CandidateStatus.READY
        assert selected(candidate, ProposalField.ARTIST) == (
            "The Beatles",
            ProposalSource.DICTIONARY,
        )
        assert selected(candidate, ProposalField.ALBUM)[0] == "Помощь!"
        tag_album = candidate.proposals.get(field=ProposalField.ALBUM, source=ProposalSource.TAG)
        assert tag_album.current_value == mojibake("Помощь!")
        assert tag_album.proposed_value == "Помощь!"
        assert IssueCode.ENCODING_FIXED in codes(candidate)

        first, second = candidate.tracks.order_by("track_number")
        assert (first.cue_start_ms, first.cue_end_ms) == (0, 125_000)
        assert (second.cue_start_ms, second.cue_end_ms) == (125_000, 300_000)
        assert second.duration_ms == 175_000
        assert selected(candidate, ProposalField.TRACK_TITLE, first) == (
            "Вчера",
            ProposalSource.CUE,
        )

        assert candidate.detected_artist == "The Beatles"
        assert candidate.quality == "FLAC 16-44"
        entry = JournalEntry.objects.get(action=JournalAction.CANDIDATE_PARSED)
        assert entry.object_id == candidate.pk
        assert "достоверность" in entry.message


class TestTracks:
    def test_tracks_from_tags(self, incoming):
        flac(incoming, "Help!/b.flac", TITLE="Help!", TRACKNUMBER="2/14", ARTIST="The Beatles")
        flac(incoming, "Help!/a.flac", TITLE="The Night Before", TRACKNUMBER="1")

        candidate = run("Help!")

        tracks = list(candidate.tracks.order_by("track_number"))
        assert [t.track_number for t in tracks] == [1, 2]
        assert tracks[0].path == "Help!/a.flac"
        assert selected(candidate, ProposalField.TRACK_TITLE, tracks[1]) == (
            "Help!",
            ProposalSource.TAG,
        )
        assert tracks[1].raw_tags["artist"] == ["The Beatles"]

    def test_numbers_and_titles_from_file_names(self, incoming):
        flac(incoming, "Help!/02 - Yesterday.flac")
        flac(incoming, "Help!/01 - Help!.flac")

        candidate = run("Help!")

        track = candidate.tracks.get(track_number=2)
        assert selected(candidate, ProposalField.TRACK_TITLE, track) == (
            "Yesterday",
            ProposalSource.FILENAME,
        )

    def test_vinyl_positions_become_numbers(self, incoming):
        flac(incoming, "Raise The Roof/B1. Trouble With My Lover.flac")
        flac(incoming, "Raise The Roof/A2. The Price Of Love.flac")
        flac(incoming, "Raise The Roof/A10. Go Your Way.flac")
        flac(incoming, "Raise The Roof/A1. Quattro.flac")

        candidate = run("Raise The Roof")

        names = {
            track.track_number: PurePosixPath(track.path).name for track in candidate.tracks.all()
        }
        assert names == {
            1: "A1. Quattro.flac",
            2: "A2. The Price Of Love.flac",
            3: "A10. Go Your Way.flac",
            4: "B1. Trouble With My Lover.flac",
        }

    def test_vinyl_position_does_not_override_tag_number(self, incoming):
        flac(incoming, "Raise The Roof/A1. Quattro.flac", TRACKNUMBER="7")

        assert run("Raise The Roof").tracks.get().track_number == 7

    def test_disc_numbers(self, incoming):
        flac(incoming, "White Album/CD1/01.flac")
        flac(incoming, "White Album/CD2/01.flac")
        flac(incoming, "Abbey Road/01.flac", DISCNUMBER="2/2")
        flac(incoming, "Let It Be/2-01 Two Of Us.flac")

        assert sorted(run("White Album").tracks.values_list("disc_number", flat=True)) == [1, 2]
        assert run("Abbey Road").tracks.get().disc_number == 2
        assert run("Let It Be").tracks.get().disc_number == 2

    def test_unreadable_file(self, incoming):
        flac(incoming, "Help!/01.flac")
        (incoming / "Help!/02.flac").write_bytes(b"not a flac")

        candidate = run("Help!")

        assert candidate.status == CandidateStatus.ERROR
        assert IssueCode.UNREADABLE_FILE in codes(candidate)
        assert candidate.tracks.count() == 1

    def test_nothing_readable(self, incoming):
        (incoming / "Help!").mkdir()
        (incoming / "Help!/01.flac").write_bytes(b"not a flac")

        candidate = run("Help!")

        assert IssueCode.NO_AUDIO in codes(candidate)
        assert candidate.quality == ""
        assert candidate.confidence == 0

    def test_folder_missing(self, incoming):
        candidate = run("Help!")

        assert candidate.status == CandidateStatus.ERROR
        assert codes(candidate) == [IssueCode.FOLDER_MISSING]
        entry = JournalEntry.objects.get(action=JournalAction.CANDIDATE_PARSE_FAILED)
        assert entry.message == "Папки кандидата нет в Incoming."

    def test_loose_tracks_in_root(self, incoming):
        flac(incoming, "01 - Yesterday.flac", ARTIST="The Beatles")

        candidate = run("")

        assert IssueCode.LOOSE_TRACKS in codes(candidate)
        assert not candidate.proposals.filter(source=ProposalSource.FOLDER).exists()


class TestCue:
    def test_stale_cue_ignored(self, incoming):
        # Образ уже нарезан, а CUE от него остался.
        flac(incoming, "Hill/01-Running Up That Hill.flac")
        flac(incoming, "Hill/02-Deceiver Of Fools.flac")
        cue(
            incoming,
            "Hill/Hill.cue~",
            'FILE "Hill.ape" WAVE\n  TRACK 01 AUDIO\n    INDEX 01 00:00:00\n',
        )

        candidate = run("Hill")

        assert candidate.status == CandidateStatus.READY
        assert codes(candidate) == [IssueCode.CUE_IGNORED]
        assert not candidate.tracks.filter(cue_start_ms__isnull=False).exists()

    def test_cue_without_some_files(self, incoming):
        flac(incoming, "Live/CD1.flac")
        flac(incoming, "Live/Bonus.flac")
        cue(
            incoming,
            "Live/Live.cue",
            'FILE "CD1.flac" WAVE\n  TRACK 01 AUDIO\n    INDEX 01 00:00:00\n'
            'FILE "CD2.flac" WAVE\n  TRACK 02 AUDIO\n    INDEX 01 00:00:00\n',
        )

        candidate = run("Live")

        assert IssueCode.CUE_ERROR in codes(candidate)
        assert candidate.status == CandidateStatus.ERROR

    def test_track_beyond_file(self, incoming):
        flac(incoming, "Live/Live.flac", seconds=60)
        cue(
            incoming,
            "Live/Live.cue",
            'FILE "Live.flac" WAVE\n  TRACK 01 AUDIO\n    INDEX 01 00:00:00\n'
            "  TRACK 02 AUDIO\n    INDEX 01 05:00:00\n",
        )

        candidate = run("Live")

        assert IssueCode.CUE_ERROR in codes(candidate)
        assert "за пределами" in candidate.parse_errors[0]["message"]


class TestChecks:
    def test_mixed_albums(self, incoming):
        flac(incoming, "Flash/01.flac", ALBUM="Lionheart", ALBUMARTIST="Saxon")
        flac(incoming, "Flash/02.flac", ALBUM="Nine Destinies", ALBUMARTIST="Sirenia")

        candidate = run("Flash")

        assert candidate.status == CandidateStatus.ERROR
        assert IssueCode.MIXED_ALBUMS in codes(candidate)

    def test_guest_on_some_tracks_is_one_album(self, incoming):
        flac(incoming, "Peterson/01.flac", ALBUM="Sound", ALBUMARTIST="Oscar Peterson")
        flac(incoming, "Peterson/02.flac", ALBUM="Sound", ALBUMARTIST="Oscar Peterson")
        flac(
            incoming,
            "Peterson/03.flac",
            ALBUM="Sound",
            ALBUMARTIST="Ella Fitzgerald/Oscar Peterson",
        )

        candidate = run("Peterson")

        assert candidate.status == CandidateStatus.READY
        assert selected(candidate, ProposalField.ARTIST) == ("Oscar Peterson", ProposalSource.TAG)

    def test_compilation_is_various_artists(self, incoming):
        for number, artist in enumerate(["Lianne La Havas", "Keziah Jones", "Hindi Zahra"], 1):
            flac(incoming, f"Nina/{number:02}.flac", ALBUM="Autour de Nina", ARTIST=artist)

        candidate = run("Nina")

        assert candidate.status == CandidateStatus.READY
        assert selected(candidate, ProposalField.ARTIST) == ("Various Artists", ProposalSource.TAG)

    def test_compilation_found_in_dictionary(self, incoming):
        ArtistFactory.create(name="Various Artists")
        ArtistFactory.create(name="Keziah Jones")
        flac(incoming, "Nina/01.flac", ALBUM="Autour de Nina", ALBUMARTIST="Keziah Jones")
        flac(incoming, "Nina/02.flac", ALBUM="Autour de Nina", ALBUMARTIST="Hindi Zahra")
        flac(incoming, "Nina/03.flac", ALBUM="Autour de Nina", ALBUMARTIST="Lianne La Havas")

        candidate = run("Nina")

        assert selected(candidate, ProposalField.ARTIST) == (
            "Various Artists",
            ProposalSource.DICTIONARY,
        )

    @pytest.mark.parametrize("prefix", ["VA", "V.A.", "Various Artists"])
    def test_va_folder_is_various_artists(self, incoming, prefix):
        flac(incoming, f"{prefix} - Jazz Loves Disney (2016)/01.flac", ALBUM="Jazz Loves Disney")

        candidate = run(f"{prefix} - Jazz Loves Disney (2016)")

        assert variants(candidate, ProposalField.ARTIST)[ProposalSource.FOLDER][0] == (
            "Various Artists"
        )

    def test_disc_titles_are_one_album(self, incoming):
        flac(incoming, "Trilogy/CD1/01.flac", ALBUM="Trilogy (Disc 1)")
        flac(incoming, "Trilogy/CD2/01.flac", ALBUM="Trilogy (Disc 2)")

        candidate = run("Trilogy")

        assert candidate.status == CandidateStatus.READY
        assert selected(candidate, ProposalField.ALBUM) == ("Trilogy", ProposalSource.TAG)

    def test_mixed_quality(self, incoming):
        flac(incoming, "Help!/01.flac")
        flac(incoming, "Help!/02.flac")
        flac(incoming, "Help!/03.flac", bits=24, sample_rate=96_000)

        candidate = run("Help!")

        assert candidate.quality == "FLAC 16-44"
        assert IssueCode.MIXED_QUALITY in codes(candidate)

    @pytest.mark.parametrize(
        ("folder", "mismatch"),
        [
            ("Help! [16-44]", False),
            ("Help! [FLAC]", False),
            ("Help! [24-96]", True),
            ("Help! [16-48]", True),
            ("Help! [24Bit-44.1kHz]", True),
            ("Help! [MP3]", True),
        ],
    )
    def test_quality_marker(self, incoming, folder, mismatch):
        flac(incoming, f"{folder}/01.flac")

        candidate = run(folder)

        assert (IssueCode.QUALITY_MISMATCH in codes(candidate)) is mismatch

    @pytest.mark.parametrize(("marker", "mismatch"), [("DSD64", False), ("DSD128", True)])
    def test_dsd_marker(self, incoming, marker, mismatch):
        (incoming / f"Magic [{marker}]").mkdir()
        make_dsf(incoming / f"Magic [{marker}]/01.dsf")

        candidate = run(f"Magic [{marker}]")

        assert candidate.quality == "DSD64"
        assert (IssueCode.QUALITY_MISMATCH in codes(candidate)) is mismatch

    def test_marker_from_artist_folder(self, incoming):
        flac(incoming, "Queen [DSD]/1986 - A Kind Of Magic/01.flac")

        candidate = run("Queen [DSD]/1986 - A Kind Of Magic")

        assert IssueCode.QUALITY_MISMATCH in codes(candidate)


class TestAlbumVariants:
    def test_from_folder_names(self, incoming):
        risk = "Megadeth/1999 - Risk (1999 Toshiba _ EMI, TOCP-65272, Japan)"
        flac(incoming, f"{risk}/01.flac")

        candidate = run(risk)

        assert selected(candidate, ProposalField.ARTIST) == ("Megadeth", ProposalSource.FOLDER)
        assert selected(candidate, ProposalField.ALBUM)[0] == "Risk"
        assert selected(candidate, ProposalField.YEAR)[0] == "1999"
        assert selected(candidate, ProposalField.COUNTRY)[0] == "JP"
        assert selected(candidate, ProposalField.CATALOG_NUMBER)[0] == "TOCP-65272"
        assert selected(candidate, ProposalField.RELEASE_YEAR)[0] == "1999"
        assert "Japan" in selected(candidate, ProposalField.EDITION)[0]

    def test_edition_from_artist_folder(self, incoming):
        flac(incoming, "Sirenia [restored]/2007 - Nine Destinies/01.flac")

        candidate = run("Sirenia [restored]/2007 - Nine Destinies")

        assert selected(candidate, ProposalField.ARTIST)[0] == "Sirenia"
        assert selected(candidate, ProposalField.EDITION)[0] == "restored"

    def test_first_release_and_edition_years(self, incoming):
        flac(
            incoming,
            "Risk/01.flac",
            ORIGINALDATE="1999",
            DATE="2004-05-10",
            RELEASEDATE="2004",
            LABEL="Capitol",
            CATALOGNUMBER="7243 5 79878 20",
            RELEASECOUNTRY="XE",
        )

        candidate = run("Risk")

        assert variants(candidate, ProposalField.YEAR) == {ProposalSource.TAG: ("1999", 80)}
        assert selected(candidate, ProposalField.RELEASE_YEAR) == ("2004", ProposalSource.TAG)
        assert selected(candidate, ProposalField.LABEL)[0] == "Capitol"
        assert selected(candidate, ProposalField.CATALOG_NUMBER)[0] == "7243 5 79878 20"
        assert selected(candidate, ProposalField.COUNTRY)[0] == "XE"

    @pytest.mark.parametrize(("tag", "code"), [("Japan", "JP"), ("jp", "JP"), ("Mars", None)])
    def test_country_from_tag(self, incoming, tag, code):
        flac(incoming, "Risk/01.flac", RELEASECOUNTRY=tag)

        candidate = run("Risk")

        found = candidate.proposals.filter(field=ProposalField.COUNTRY, source=ProposalSource.TAG)
        assert [p.proposed_value for p in found] == ([code] if code else [])

    def test_genre_spelling_from_collection(self, incoming):
        AlbumFactory.create(genre="Rock")
        TrackFactory.create(genre="Folk-Rock")
        flac(incoming, "A/01.flac", GENRE="rock")
        flac(incoming, "B/01.flac", GENRE="FOLK-ROCK")
        flac(incoming, "C/01.flac", GENRE="Synthwave")

        assert selected(run("A"), ProposalField.GENRE)[0] == "Rock"
        assert selected(run("B"), ProposalField.GENRE)[0] == "Folk-Rock"
        assert selected(run("C"), ProposalField.GENRE)[0] == "Synthwave"

    def test_album_spelling_of_genre_wins(self, incoming):
        TrackFactory.create(genre="heavy metal")
        AlbumFactory.create(genre="Heavy Metal")
        flac(incoming, "A/01.flac", GENRE="HEAVY METAL")

        assert selected(run("A"), ProposalField.GENRE)[0] == "Heavy Metal"

    def test_queries_do_not_grow_with_tracks(self, incoming):
        AlbumFactory.create(genre="Rock")
        for number in range(1, 3):
            flac(incoming, f"Short/{number:02}.flac", ARTIST="Queen", GENRE="rock")
        for number in range(1, 13):
            flac(incoming, f"Long/{number:02}.flac", ARTIST="Queen", GENRE="rock")

        ServiceSettings.load()  # настройки кэшируются — чтобы не считать их чтение
        counts = []
        for path in ("Short", "Long"):
            with CaptureQueriesContext(connection) as queries:
                analysis._collect(path)
            counts.append(len(queries))

        # Жанры коллекции читаются один раз на разбор, а не на каждый трек.
        assert counts[0] == counts[1]

    def test_case_style_for_new_artist_and_broken_title(self, incoming):
        flac(incoming, "Magic/01.flac", ARTIST="QUEEN", ALBUM="A KIND OF MAGIC")

        candidate = run("Magic")

        tag_artist = candidate.proposals.get(field=ProposalField.ARTIST, source=ProposalSource.TAG)
        assert (tag_artist.current_value, tag_artist.proposed_value) == ("QUEEN", "Queen")
        assert selected(candidate, ProposalField.ALBUM)[0] == "A Kind Of Magic"
        assert candidate.detected_album == "A KIND OF MAGIC"

    def test_style_off(self, incoming):
        service = ServiceSettings.load()
        service.case_style = CaseStyle.AS_IS
        service.save()
        flac(incoming, "Magic/01.flac", ARTIST="QUEEN")

        assert selected(run("Magic"), ProposalField.ARTIST)[0] == "QUEEN"

    def test_ambiguous_artist(self, incoming):
        ArtistFactory.create(name="Beck", disambiguation="американский музыкант")
        ArtistFactory.create(name="BECK", disambiguation="японская группа")
        flac(incoming, "Odelay/01.flac", ARTIST="BECK")

        candidate = run("Odelay")

        assert IssueCode.AMBIGUOUS_ARTIST in codes(candidate)
        assert not candidate.proposals.filter(source=ProposalSource.DICTIONARY).exists()
        # Известное имя не переписывается стилем регистра.
        assert selected(candidate, ProposalField.ARTIST)[0] == "BECK"

    def test_agreement_raises_confidence(self, incoming):
        flac(incoming, "Queen - A Kind Of Magic/01.flac", ARTIST="Queen", ALBUM="A Kind Of Magic")

        candidate = run("Queen - A Kind Of Magic")

        found = variants(candidate, ProposalField.ALBUM)
        assert found[ProposalSource.TAG] == ("A Kind Of Magic", 85)
        assert found[ProposalSource.FOLDER] == ("A Kind Of Magic", 45)

    def test_confidence_from_weakest_field(self, incoming):
        flac(incoming, "Something/01 - Song.flac")

        candidate = run("Something")

        # Исполнителя ни в тегах, ни в имени папки нет.
        assert candidate.confidence == 0
        assert candidate.detected_artist == ""

    def test_track_artist_from_tags_and_file_name(self, incoming):
        flac(incoming, "Hits/01 Queen - One Vision.flac", ARTIST="QUEEN")

        candidate = run("Hits")

        track = candidate.tracks.get()
        assert variants(candidate, ProposalField.TRACK_ARTIST, track) == {
            ProposalSource.TAG: ("Queen", 85),
            ProposalSource.FILENAME: ("Queen", 35),
        }


class TestCollectionAlbum:
    def test_most_similar_album_recorded(self, incoming):
        queen = ArtistFactory.create(name="Queen")
        AlbumFactory.create(artist=queen, title="A Kind of Magic (Remastered)", year=2011)
        closest = AlbumFactory.create(artist=queen, title="A Kind Of Magic", path="magic")
        flac(incoming, "Magic/01.flac", ARTIST="Queen", ALBUM="A Kind Of Magic")

        candidate = run("Magic")

        assert candidate.duplicate_album == closest
        assert candidate.duplicate_decision == ""

    def test_nothing_in_collection(self, incoming):
        flac(incoming, "Magic/01.flac", ARTIST="Queen", ALBUM="A Kind Of Magic")

        assert run("Magic").duplicate_album is None


class TestReanalysis:
    def test_user_choice_kept(self, incoming):
        flac(incoming, "Magic/01.flac", ALBUM="A Kind Of Magic")
        candidate = CandidateFactory.create(path="Magic", status=CandidateStatus.NEW)
        ProposalFactory.create(
            candidate=candidate,
            field=ProposalField.ALBUM,
            proposed_value="A Kind of Magic",
            source=ProposalSource.USER,
            confidence=100,
            is_selected=True,
        )

        analysis.run_analysis(candidate.pk)

        album = candidate.proposals.filter(field=ProposalField.ALBUM)
        assert album.get(is_selected=True).source == ProposalSource.USER
        assert album.filter(source=ProposalSource.TAG).exists()

    def test_old_tracks_and_proposals_replaced(self, incoming):
        flac(incoming, "Magic/01.flac", ALBUM="A Kind Of Magic")
        candidate = run("Magic")
        Candidate.objects.filter(pk=candidate.pk).update(status=CandidateStatus.NEW)

        analysis.run_analysis(candidate.pk)

        assert candidate.tracks.count() == 1
        assert candidate.proposals.filter(field=ProposalField.ALBUM).count() == 2


class TestRunAnalysis:
    def test_only_new_candidates(self, incoming):
        candidate = CandidateFactory.create(status=CandidateStatus.READY)

        assert analysis.run_analysis(candidate.pk) is False

    @pytest.mark.parametrize("phase", ["_collect", "_save"])
    def test_failure_counted(self, incoming, mocker, phase):
        flac(incoming, "Help!/01.flac", ALBUM="Help!")
        mocker.patch.object(analysis, phase, side_effect=RuntimeError("сбой"))
        candidate = CandidateFactory.create(path="Help!", status=CandidateStatus.NEW)

        analysis.run_analysis(candidate.pk)

        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.ERROR
        assert candidate.analysis_attempts == 1
        assert codes(candidate) == [IssueCode.ANALYSIS_FAILED]
        assert not candidate.tracks.exists()
        assert JournalEntry.objects.filter(action=JournalAction.CANDIDATE_PARSE_FAILED).exists()

    def test_time_limit(self, incoming, mocker):
        mocker.patch.object(analysis, "_collect", side_effect=SoftTimeLimitExceeded())
        candidate = CandidateFactory.create(status=CandidateStatus.NEW)

        analysis.run_analysis(candidate.pk)

        candidate.refresh_from_db()
        assert codes(candidate) == [IssueCode.ANALYSIS_INTERRUPTED]

    def test_changed_during_collection_not_overwritten(self, incoming, mocker):
        flac(incoming, "Help!/01.flac", ALBUM="Help!")
        candidate = CandidateFactory.create(path="Help!", status=CandidateStatus.NEW)
        collect = analysis._collect

        def collect_while_rejected(path, kept_release):
            result = collect(path, kept_release)
            # Пока шёл сбор, кандидата отклонили.
            Candidate.objects.filter(pk=candidate.pk).update(status=CandidateStatus.REJECTED)
            return result

        mocker.patch.object(analysis, "_collect", collect_while_rejected)

        assert analysis.run_analysis(candidate.pk) is True

        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.REJECTED
        assert not candidate.tracks.exists()
        assert not candidate.proposals.exists()
        assert not JournalEntry.objects.filter(
            action__in=[JournalAction.CANDIDATE_PARSED, JournalAction.CANDIDATE_PARSE_FAILED]
        ).exists()

    def test_collection_runs_outside_transaction(self, incoming, mocker):
        # Внутри transaction.atomic() Django открывает точку сохранения: тест сам
        # обёрнут в транзакцию, поэтому считаются именно точки сохранения.
        flac(incoming, "Help!/01.flac", ALBUM="Help!")
        candidate = CandidateFactory.create(path="Help!", status=CandidateStatus.NEW)
        outside = len(connection.savepoint_ids)
        depth = {}
        read_files = analysis._read_files

        def read_files_measured(*args):
            depth["collect"] = len(connection.savepoint_ids)
            return read_files(*args)

        save = analysis._save

        def save_measured(*args):
            depth["save"] = len(connection.savepoint_ids)
            return save(*args)

        mocker.patch.object(analysis, "_read_files", read_files_measured)
        mocker.patch.object(analysis, "_save", save_measured)

        analysis.run_analysis(candidate.pk)

        assert depth == {"collect": outside, "save": outside + 1}


class TestResetStuck:
    def make_stuck(self, attempts=0, minutes=30):
        candidate = CandidateFactory.create(
            status=CandidateStatus.ANALYZING, analysis_attempts=attempts
        )
        Candidate.objects.filter(pk=candidate.pk).update(
            updated_at=timezone.now() - timedelta(minutes=minutes)
        )
        return candidate

    def test_stuck_candidate_queued_again(self):
        candidate = self.make_stuck()

        analysis.reset_stuck()

        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.NEW
        assert candidate.analysis_attempts == 1

    def test_gives_up_after_second_failure(self):
        candidate = self.make_stuck(attempts=1)

        analysis.reset_stuck()

        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.ERROR
        assert codes(candidate) == [IssueCode.ANALYSIS_INTERRUPTED]

    def test_running_analysis_not_touched(self):
        candidate = self.make_stuck(minutes=1)

        analysis.reset_stuck()

        candidate.refresh_from_db()
        assert candidate.status == CandidateStatus.ANALYZING


def test_proposals_without_track_for_album_fields(incoming):
    flac(incoming, "Magic/01.flac", ARTIST="Queen")

    candidate = run("Magic")

    assert not Proposal.objects.filter(
        candidate=candidate, field=ProposalField.ARTIST, track__isnull=False
    ).exists()
