from datetime import timedelta

import pytest
from django.core.cache import cache
from django.utils import timezone

from apps.core.models import ServiceSettings
from apps.intake import tasks
from apps.intake.models import Candidate, CandidateStatus
from tests.audio_files import make_flac
from tests.factories import CandidateFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def delay(mocker):
    return mocker.patch.object(tasks.scan_incoming, "delay")


def set_interval(minutes: int) -> None:
    service = ServiceSettings.load()
    service.scan_interval_minutes = minutes
    service.save()


class TestScanTick:
    def test_starts_first_scan(self, delay):
        set_interval(60)

        tasks.scan_tick()

        delay.assert_called_once_with()

    def test_waits_until_interval_passes(self, delay):
        set_interval(60)
        cache.set(tasks.LAST_SCAN_KEY, timezone.now() - timedelta(minutes=59))

        tasks.scan_tick()

        delay.assert_not_called()

    def test_starts_when_interval_passed(self, delay):
        set_interval(60)
        cache.set(tasks.LAST_SCAN_KEY, timezone.now() - timedelta(minutes=61))

        tasks.scan_tick()

        delay.assert_called_once_with()

    def test_new_interval_applies_without_restart(self, delay):
        set_interval(60)
        cache.set(tasks.LAST_SCAN_KEY, timezone.now() - timedelta(minutes=20))
        tasks.scan_tick()

        set_interval(15)
        tasks.scan_tick()

        delay.assert_called_once_with()

    def test_zero_interval_disables_schedule(self, delay):
        set_interval(0)

        tasks.scan_tick()

        delay.assert_not_called()


class TestScanIncoming:
    def test_marks_start_and_releases_lock(self):
        tasks.scan_incoming()

        assert tasks.last_scan_started() is not None
        assert not tasks.is_scan_running()

    def test_second_scan_skipped_while_first_runs(self):
        with tasks.scan_lock() as acquired:
            assert acquired
            assert tasks.is_scan_running()

            tasks.scan_incoming(user_id=1)

            assert tasks.last_scan_started() is None

    def test_lock_released_after_error(self):
        with pytest.raises(RuntimeError), tasks.scan_lock():
            raise RuntimeError

        assert not tasks.is_scan_running()

    def test_failed_lock_does_not_release_foreign_lock(self):
        with tasks.scan_lock(), tasks.scan_lock() as second:
            assert not second

        assert not tasks.is_scan_running()


class TestAnalysisQueue:
    def test_scan_then_analysis(self, tmp_path):
        service = ServiceSettings.load()
        service.incoming_path = str(tmp_path)
        service.settle_minutes = 0
        service.save()
        (tmp_path / "Help!").mkdir()
        make_flac(tmp_path / "Help!/01.flac", {"ALBUM": "Help!", "ARTIST": "The Beatles"})

        tasks.scan_incoming()

        assert Candidate.objects.get().status == CandidateStatus.READY

    def test_only_waiting_candidates_queued(self, mocker):
        delay = mocker.patch.object(tasks.analyze_candidate, "delay")
        waiting = CandidateFactory.create(status=CandidateStatus.NEW)
        CandidateFactory.create(status=CandidateStatus.READY)
        CandidateFactory.create(status=CandidateStatus.ERROR)

        tasks.queue_analysis()

        delay.assert_called_once_with(waiting.pk)

    def test_stuck_analysis_queued_again(self, mocker):
        delay = mocker.patch.object(tasks.analyze_candidate, "delay")
        stuck = CandidateFactory.create(status=CandidateStatus.ANALYZING)
        Candidate.objects.filter(pk=stuck.pk).update(updated_at=timezone.now() - timedelta(hours=1))

        tasks.queue_analysis()

        delay.assert_called_once_with(stuck.pk)
