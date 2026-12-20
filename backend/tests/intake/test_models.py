import pytest
from django.db import IntegrityError, transaction

from apps.intake.models import CandidateStatus, CoverSource, Proposal, ProposalField, ProposalSource
from tests.factories import (
    AlbumFactory,
    CandidateCoverFactory,
    CandidateFactory,
    CandidateTrackFactory,
    ProposalFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db


def assert_integrity_error(create):
    with pytest.raises(IntegrityError), transaction.atomic():
        create()


class TestCandidate:
    @pytest.mark.parametrize("owned", [CandidateStatus.IN_PROGRESS, CandidateStatus.ADDING])
    def test_owned_status_requires_owner(self, owned):
        assert_integrity_error(lambda: CandidateFactory.create(status=owned))

    @pytest.mark.parametrize("owned", [CandidateStatus.IN_PROGRESS, CandidateStatus.ADDING])
    def test_owned_status_with_owner(self, owned):
        candidate = CandidateFactory.create(status=owned, taken_by=UserFactory.create())

        assert candidate.taken_by is not None

    def test_candidate_being_added_blocks_folder(self):
        CandidateFactory.create(
            path="Beatles/Help!", status=CandidateStatus.ADDING, taken_by=UserFactory.create()
        )

        assert_integrity_error(lambda: CandidateFactory.create(path="Beatles/Help!"))

    def test_two_open_candidates_for_same_folder_rejected(self):
        CandidateFactory.create(path="Beatles/Help!")

        assert_integrity_error(lambda: CandidateFactory.create(path="Beatles/Help!"))

    @pytest.mark.parametrize("closed", [CandidateStatus.ACCEPTED, CandidateStatus.REJECTED])
    def test_closed_candidate_does_not_block_folder(self, closed):
        CandidateFactory.create(path="Beatles/Help!", status=closed)
        CandidateFactory.create(path="Beatles/Help!")

    def test_duplicate_is_album_or_candidate_not_both(self):
        other = CandidateFactory.create()

        assert_integrity_error(
            lambda: CandidateFactory.create(
                duplicate_album=AlbumFactory.create(), duplicate_candidate=other
            )
        )

    def test_confidence_over_100_rejected(self):
        assert_integrity_error(lambda: CandidateFactory.create(confidence=101))

    def test_new_candidate_has_no_failed_attempts(self):
        candidate = CandidateFactory.create()

        assert candidate.analysis_attempts == 0
        assert candidate.musicbrainz_releases == []

    def test_str(self):
        assert str(CandidateFactory.build(path="Beatles/Help!")) == "Beatles/Help!"

    def test_str_for_incoming_root(self):
        assert str(CandidateFactory.build(path="")) == "Incoming (корень)"

    def test_delete_removes_tracks_and_proposals(self):
        track = CandidateTrackFactory.create()
        ProposalFactory.create(candidate=track.candidate)

        track.candidate.delete()

        assert not Proposal.objects.exists()


class TestCandidateTrack:
    def test_image_tracks_share_one_file(self):
        candidate = CandidateFactory.create()
        CandidateTrackFactory.create(
            candidate=candidate, path="Help!/Help!.flac", cue_start_ms=0, cue_end_ms=140_000
        )
        CandidateTrackFactory.create(
            candidate=candidate, path="Help!/Help!.flac", cue_start_ms=140_000, cue_end_ms=290_000
        )

        assert candidate.tracks.count() == 2

    def test_cue_end_before_start_rejected(self):
        assert_integrity_error(
            lambda: CandidateTrackFactory.create(cue_start_ms=60_000, cue_end_ms=30_000)
        )

    def test_quality_from_audio_properties(self):
        track = CandidateTrackFactory.build(bit_depth=24, sample_rate=96_000)

        assert track.quality == "FLAC 24-96"

    def test_str(self):
        track = CandidateTrackFactory.build(disc_number=1, track_number=7, path="a/07.flac")

        assert str(track) == "1-07. a/07.flac"

    def test_str_without_number(self):
        track = CandidateTrackFactory.build(track_number=None, path="a/x.flac")

        assert str(track) == "1-??. a/x.flac"


class TestProposal:
    def test_track_field_requires_track(self):
        assert_integrity_error(lambda: ProposalFactory.create(field=ProposalField.TRACK_TITLE))

    @pytest.mark.parametrize("field", [ProposalField.ARTIST, ProposalField.CATALOG_NUMBER])
    def test_album_field_must_not_have_track(self, field):
        track = CandidateTrackFactory.create()

        assert_integrity_error(
            lambda: ProposalFactory.create(candidate=track.candidate, track=track, field=field)
        )

    def test_edition_fields_belong_to_album(self):
        candidate = CandidateFactory.create()
        for field, value in [
            (ProposalField.EDITION, "Japan, TOCP-65272"),
            (ProposalField.RELEASE_YEAR, "1999"),
            (ProposalField.COUNTRY, "JP"),
            (ProposalField.LABEL, "Toshiba EMI"),
            (ProposalField.CATALOG_NUMBER, "TOCP-65272"),
        ]:
            ProposalFactory.create(
                candidate=candidate, field=field, proposed_value=value, source=ProposalSource.FOLDER
            )

        assert candidate.proposals.filter(track__isnull=True).count() == 5

    def test_several_variants_of_one_field(self):
        candidate = CandidateFactory.create()
        ProposalFactory.create(candidate=candidate, proposed_value="BEATLES", is_selected=False)
        ProposalFactory.create(
            candidate=candidate,
            proposed_value="The Beatles",
            source=ProposalSource.DICTIONARY,
            is_selected=True,
        )

        assert candidate.proposals.count() == 2

    def test_two_selected_variants_of_album_field_rejected(self):
        candidate = CandidateFactory.create()
        ProposalFactory.create(candidate=candidate, is_selected=True)

        assert_integrity_error(
            lambda: ProposalFactory.create(candidate=candidate, is_selected=True)
        )

    def test_two_selected_variants_of_track_field_rejected(self):
        track = CandidateTrackFactory.create()
        ProposalFactory.create(
            candidate=track.candidate,
            track=track,
            field=ProposalField.TRACK_TITLE,
            is_selected=True,
        )

        assert_integrity_error(
            lambda: ProposalFactory.create(
                candidate=track.candidate,
                track=track,
                field=ProposalField.TRACK_TITLE,
                is_selected=True,
            )
        )

    def test_selected_titles_of_different_tracks_allowed(self):
        candidate = CandidateFactory.create()
        for track in CandidateTrackFactory.create_batch(2, candidate=candidate):
            ProposalFactory.create(
                candidate=candidate,
                track=track,
                field=ProposalField.TRACK_TITLE,
                is_selected=True,
            )

        assert candidate.proposals.filter(is_selected=True).count() == 2

    def test_confidence_over_100_rejected(self):
        assert_integrity_error(lambda: ProposalFactory.create(confidence=101))

    def test_str(self):
        proposal = ProposalFactory.build(
            field=ProposalField.ARTIST,
            proposed_value="The Beatles",
            source=ProposalSource.MUSICBRAINZ,
            confidence=95,
        )

        assert str(proposal) == "Исполнитель: The Beatles (MusicBrainz, 95%)"


class TestCandidateCover:
    def test_one_selected_cover_per_candidate(self):
        candidate = CandidateFactory.create()
        CandidateCoverFactory.create(candidate=candidate, is_selected=True)
        CandidateCoverFactory.create(candidate=candidate)

        assert_integrity_error(
            lambda: CandidateCoverFactory.create(candidate=candidate, is_selected=True)
        )

    def test_other_candidate_has_its_own_selected_cover(self):
        CandidateCoverFactory.create(is_selected=True)
        CandidateCoverFactory.create(is_selected=True)

    def test_key(self):
        folder = CandidateCoverFactory.build(path="Album/Scans/cover.jpg")
        embedded = CandidateCoverFactory.build(source=CoverSource.EMBEDDED, path="Album/01.flac")
        archive = CandidateCoverFactory.build(source=CoverSource.COVERARTARCHIVE, path="")

        assert folder.key == "folder:Album/Scans/cover.jpg"
        assert embedded.key == "embedded:Album/01.flac"
        assert archive.key == "coverartarchive"

    def test_str(self):
        folder = CandidateCoverFactory.build(path="Album/cover.jpg")
        archive = CandidateCoverFactory.build(source=CoverSource.COVERARTARCHIVE, path="")

        assert str(folder) == "Папка альбома: Album/cover.jpg"
        assert str(archive) == "Cover Art Archive"
