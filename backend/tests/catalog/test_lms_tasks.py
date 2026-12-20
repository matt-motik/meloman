import httpx
import pytest
import respx
from celery.exceptions import Retry
from django.core.cache import cache

from apps.audit.models import JournalAction, JournalEntry
from apps.catalog import tasks
from apps.core.models import ServiceSettings
from apps.integrations.lms import LmsError
from config.celery import app as celery_app

pytestmark = pytest.mark.django_db

URL = "http://lms.test:9000"
LATER = "изменения в коллекции появятся в LMS после его следующего сканирования"


@pytest.fixture
def lms_url():
    service = ServiceSettings.load()
    service.lms_url = URL
    service.save()


@pytest.fixture
def scanning(mocker):
    """Состояние LMS: что он ответит на вопрос «идёт ли сканирование»."""
    return mocker.patch.object(tasks, "is_scanning", return_value=False)


@pytest.fixture
def rescan(mocker):
    return mocker.patch.object(tasks, "start_rescan")


@pytest.fixture
def retries_run_at_once():
    """Повторы задачи идут сразу, без пауз, и до конца: видна вся цепочка до отказа.

    Пока настройка `task_eager_propagates` включена, первый же повтор прерывает цепочку
    исключением, поэтому на время теста её приходится выключить.
    """
    celery_app.conf.task_eager_propagates = False
    yield
    celery_app.conf.task_eager_propagates = True


@pytest.fixture
def apply_async(mocker):
    return mocker.patch.object(tasks.rescan_lms, "apply_async")


def pending() -> bool:
    return cache.get(tasks.LMS_PENDING_KEY) is not None


def journal() -> list[JournalEntry]:
    return list(JournalEntry.objects.filter(action=JournalAction.LMS_RESCAN))


class TestRequest:
    def test_schedules_the_task_with_a_pause(self, apply_async):
        tasks.request_lms_rescan()

        apply_async.assert_called_once_with(countdown=30)
        assert pending()

    def test_albums_in_a_row_share_one_task(self, apply_async):
        tasks.request_lms_rescan()
        tasks.request_lms_rescan()
        tasks.request_lms_rescan()

        apply_async.assert_called_once_with(countdown=30)

    def test_request_after_the_task_ran_schedules_again(self, apply_async):
        tasks.request_lms_rescan()
        tasks.rescan_lms()
        assert not pending()

        tasks.request_lms_rescan()

        assert apply_async.call_count == 2

    def test_broker_failure_does_not_block_next_requests(self, apply_async):
        apply_async.side_effect = OSError("Redis недоступен")
        with pytest.raises(OSError, match="Redis"):
            tasks.request_lms_rescan()
        assert not pending()

        apply_async.side_effect = None
        tasks.request_lms_rescan()

        assert pending()
        assert apply_async.call_count == 2

    def test_mark_outlives_the_longest_wait(self):
        longest = tasks.LMS_RESCAN_DELAY + tasks.LMS_BUSY_RETRIES * tasks.LMS_BUSY_RETRY_SECONDS
        assert longest < tasks.LMS_PENDING_SECONDS

    def test_eager_celery_does_nothing_without_address(self, mocker):
        # В тестах Celery выполняет задачи сразу, не выжидая паузу. Так проходят все
        # тесты, где альбом добавляется по-настоящему, а адреса LMS нет.
        spy = mocker.spy(tasks.rescan_lms, "apply_async")

        tasks.request_lms_rescan()

        spy.assert_called_once_with(countdown=30)
        assert not pending()
        assert journal() == []


class TestNoLms:
    def test_empty_address_does_nothing(self, scanning, rescan):
        assert ServiceSettings.load().lms_url == ""
        cache.add(tasks.LMS_PENDING_KEY, True)

        with respx.mock(assert_all_called=False) as router:
            tasks.rescan_lms()

        assert router.calls.call_count == 0
        scanning.assert_not_called()
        rescan.assert_not_called()
        assert journal() == []
        assert not pending()


class TestRescan:
    def test_idle_lms_gets_the_command(self, lms_url, scanning, rescan):
        cache.add(tasks.LMS_PENDING_KEY, True)

        tasks.rescan_lms()

        scanning.assert_called_once_with(URL)
        rescan.assert_called_once_with(URL)
        (entry,) = journal()
        assert entry.message == "LMS начал обновлять библиотеку — изменения скоро появятся в ней."
        assert entry.details == {"url": URL}
        assert entry.user is None
        assert entry.content_type is None
        assert entry.object_id is None
        assert not pending()

    def test_address_is_read_when_the_task_runs(self, scanning, rescan):
        service = ServiceSettings.load()
        service.lms_url = "http://other.test:9000"
        service.save()

        tasks.rescan_lms()

        rescan.assert_called_once_with("http://other.test:9000")

    def test_busy_lms_is_asked_again_in_a_minute(self, lms_url, scanning, rescan, mocker):
        scanning.return_value = True
        retry = mocker.patch.object(tasks.rescan_lms, "retry", side_effect=Retry())
        cache.add(tasks.LMS_PENDING_KEY, True)

        with pytest.raises(Retry):
            tasks.rescan_lms()

        retry.assert_called_once_with(countdown=60, max_retries=10)
        rescan.assert_not_called()
        assert journal() == []
        # Пока задача ждёт, новые просьбы второй задачи не ставят.
        assert pending()

    def test_waits_for_the_scan_to_end(self, lms_url, scanning, rescan, retries_run_at_once):
        scanning.side_effect = [True, True, True, False]

        tasks.rescan_lms.apply().get()

        assert scanning.call_count == 4
        rescan.assert_called_once_with(URL)
        assert len(journal()) == 1
        assert not pending()

    def test_gives_up_after_ten_retries(self, lms_url, scanning, rescan, retries_run_at_once):
        scanning.return_value = True
        cache.add(tasks.LMS_PENDING_KEY, True)

        tasks.rescan_lms.apply().get()

        # Первая проверка и десять повторов.
        assert scanning.call_count == 11
        rescan.assert_not_called()
        (entry,) = journal()
        assert entry.message == (
            f"LMS занят сканированием уже больше 10 минут — обновление не запущено: {LATER}."
        )
        assert entry.details == {"url": URL, "busy": True}
        assert not pending()


class TestLmsUnavailable:
    def test_switched_off_streamer(self, lms_url, scanning, rescan, mocker):
        scanning.side_effect = LmsError(f"LMS не отвечает по адресу {URL}")
        retry = mocker.patch.object(tasks.rescan_lms, "retry")
        cache.add(tasks.LMS_PENDING_KEY, True)

        tasks.rescan_lms()

        retry.assert_not_called()
        rescan.assert_not_called()
        (entry,) = journal()
        assert entry.message == f"LMS не отвечает по адресу {URL} — {LATER}."
        assert entry.details == {"url": URL, "error": f"LMS не отвечает по адресу {URL}"}
        assert not pending()

    def test_error_on_the_command_itself(self, lms_url, scanning, rescan):
        rescan.side_effect = LmsError(f"LMS по адресу {URL} ответил ошибкой 500")

        tasks.rescan_lms()

        (entry,) = journal()
        assert entry.message == f"LMS по адресу {URL} ответил ошибкой 500 — {LATER}."
        assert not pending()

    def test_switched_off_while_waiting(self, lms_url, scanning, rescan, retries_run_at_once):
        scanning.side_effect = [True, True, LmsError(f"LMS не отвечает по адресу {URL}")]

        tasks.rescan_lms.apply().get()

        assert scanning.call_count == 3
        rescan.assert_not_called()
        (entry,) = journal()
        assert entry.message.startswith("LMS не отвечает по адресу")
        assert not pending()

    def test_through_the_real_client(self, lms_url):
        with respx.mock() as router:
            router.post(f"{URL}/jsonrpc.js").mock(side_effect=httpx.ConnectError("нет связи"))

            tasks.rescan_lms()

        (entry,) = journal()
        assert entry.message == f"LMS не отвечает по адресу {URL} — {LATER}."
