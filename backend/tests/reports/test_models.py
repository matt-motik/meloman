import pytest
from django.db import IntegrityError, transaction

from apps.reports.models import Report, ReportStatus
from tests.factories import AlbumFactory, ReportFactory, TrackFactory, UserFactory

pytestmark = pytest.mark.django_db


def assert_integrity_error(create):
    with pytest.raises(IntegrityError), transaction.atomic():
        create()


def test_report_about_track():
    report = ReportFactory.create(album=None, track=TrackFactory.create())

    assert report.track is not None


def test_report_needs_album_or_track():
    assert_integrity_error(lambda: ReportFactory.create(album=None))


def test_report_cannot_point_to_both():
    assert_integrity_error(lambda: ReportFactory.create(track=TrackFactory.create()))


def test_in_progress_requires_owner():
    assert_integrity_error(lambda: ReportFactory.create(status=ReportStatus.IN_PROGRESS))


def test_in_progress_with_owner():
    report = ReportFactory.create(status=ReportStatus.IN_PROGRESS, taken_by=UserFactory.create())

    assert report.status == ReportStatus.IN_PROGRESS


def test_reports_removed_with_album():
    album = AlbumFactory.create()
    ReportFactory.create(album=album)

    album.delete()

    assert not Report.objects.exists()


def test_str_for_album():
    album = AlbumFactory.build(artist__name="The Beatles", title="Help!", year=1965)
    report = ReportFactory.build(album=album, description="Неверный год")

    assert str(report) == "The Beatles — Help! (1965): Неверный год"


def test_str_for_track_cuts_long_description():
    track = TrackFactory.build(track_number=7, title="Yesterday")
    report = ReportFactory.build(album=None, track=track, description="x" * 80)

    assert str(report) == f"1-07. Yesterday: {'x' * 50}"
