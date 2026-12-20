import json

import httpx
import pytest
import respx

from apps.integrations import lms

URL = "http://lms.test:9000"


@pytest.fixture
def jsonrpc():
    """Адрес команд LMS; запрос не по нему падает — в сеть тесты не ходят."""
    with respx.mock(base_url=URL, assert_all_called=False) as router:
        yield router.post("/jsonrpc.js")


def sent(route) -> dict:
    """Тело последнего запроса к LMS."""
    body: dict = json.loads(route.calls.last.request.content)
    return body


class TestCommands:
    def test_rescan_asks_only_for_changes(self, jsonrpc):
        jsonrpc.respond(json={"id": 1, "result": {}})

        lms.start_rescan(URL)

        assert sent(jsonrpc) == {"id": 1, "method": "slim.request", "params": ["", ["rescan"]]}

    def test_status_is_a_query(self, jsonrpc):
        jsonrpc.respond(json={"id": 1, "result": {"_rescan": 0}})

        lms.is_scanning(URL)

        assert sent(jsonrpc) == {"id": 1, "method": "slim.request", "params": ["", ["rescan", "?"]]}

    def test_trailing_slash_is_ignored(self, jsonrpc):
        jsonrpc.respond(json={"result": {"_rescan": 0}})

        lms.is_scanning(f"{URL}/")

        assert jsonrpc.call_count == 1

    def test_short_timeout(self, jsonrpc):
        jsonrpc.respond(json={"result": {}})

        lms.start_rescan(URL)

        timeout = jsonrpc.calls.last.request.extensions["timeout"]
        assert timeout == dict.fromkeys(("connect", "read", "write", "pool"), lms.TIMEOUT)


class TestIsScanning:
    @pytest.mark.parametrize(
        ("result", "expected"),
        [
            ({"_rescan": 1}, True),
            ({"_rescan": "1"}, True),
            ({"_rescan": 0}, False),
            ({"_rescan": "0"}, False),
            ({}, False),
        ],
    )
    def test_value_of_the_flag(self, jsonrpc, result, expected):
        jsonrpc.respond(json={"id": 1, "result": result})

        assert lms.is_scanning(URL) is expected


class TestErrors:
    @pytest.fixture(params=[lms.is_scanning, lms.start_rescan], ids=["status", "rescan"])
    def call(self, request):
        return request.param

    @pytest.mark.parametrize("error", [httpx.ReadTimeout, httpx.ConnectTimeout, httpx.ConnectError])
    def test_no_answer(self, jsonrpc, call, error):
        jsonrpc.mock(side_effect=error("нет ответа"))

        with pytest.raises(lms.LmsError) as caught:
            call(URL)

        assert str(caught.value) == f"LMS не отвечает по адресу {URL}"
        assert isinstance(caught.value.__cause__, error)

    @pytest.mark.parametrize("status", [401, 404, 500, 503])
    def test_error_status(self, jsonrpc, call, status):
        jsonrpc.respond(status)

        with pytest.raises(lms.LmsError) as caught:
            call(URL)

        assert str(caught.value) == f"LMS по адресу {URL} ответил ошибкой {status}"

    @pytest.mark.parametrize(
        "content",
        [
            b"<html>Not LMS</html>",
            b"",
            b"[]",
            b'{"id": 1, "error": "unknown"}',
            b'{"id": 1, "result": "ok"}',
        ],
    )
    def test_answer_is_not_a_result(self, jsonrpc, call, content):
        jsonrpc.respond(200, content=content)

        with pytest.raises(lms.LmsError) as caught:
            call(URL)

        assert str(caught.value) == f"LMS по адресу {URL} ответил непонятно"
