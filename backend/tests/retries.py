"""Настоящий повтор задачи Celery — без брокера и воркера."""

from contextlib import contextmanager
from unittest.mock import patch

import pytest
from celery import Task
from celery.exceptions import Retry

# С большим запасом: по умолчанию Celery сдаётся уже после третьей попытки.
ATTEMPTS = 100


@contextmanager
def expect_retry(task: Task, *, countdown: int):
    """Ждёт, что задача, у которой позади уже сто попыток, встанет в очередь снова.

    `self.retry` здесь настоящий, вместе с его подсчётом попыток, подменена только
    отправка в очередь. Внутри блока задачу вызывают через `task.run(...)`: обычный
    вызов начал бы счёт попыток заново.
    """
    task.push_request(retries=ATTEMPTS, called_directly=False, is_eager=False, args=(), kwargs={})
    try:
        with patch("celery.canvas.Signature.apply_async") as queued:
            with pytest.raises(Retry) as retry:
                yield
            queued.assert_called_once_with()
    finally:
        task.pop_request()
    assert retry.value.when == countdown
