"""Картинки в браузере по подписанной ссылке: обложки, миниатюры, превью вариантов.

Тег `<img>` не умеет присылать токен, поэтому карточки отдают ссылку с подписью. В отличие
от ссылки на трек, она без срока и не привязана к пользователю: подпись стоит на адресе
и времени изменения файла. Пока файл тот же, ссылка та же и браузер берёт картинку из кэша,
а новый файл получает новую ссылку.
"""

from pathlib import Path
from urllib.parse import urlencode

from django.core.signing import BadSignature, Signer
from django.http import HttpResponseBase
from django.urls import reverse
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request

DENIED = "Ссылка неверна — откройте карточку заново."
# Ссылка меняется вместе с картинкой, поэтому браузер может держать её хоть год.
CACHE_CONTROL = "private, max-age=31536000"

signer = Signer(salt="picture")


def picture_url(request: Request, route: str, kwargs: dict[str, int], file: Path) -> str:
    """Подписанная ссылка на картинку; меняется, когда меняется файл.

    Args:
        request: Запрос: по нему строится абсолютный адрес.
        route: Имя маршрута, который отдаёт картинку.
        kwargs: Параметры маршрута: ID альбома, кандидата, варианта.
        file: Файл, из которого сделана картинка. Если его нет, версия нулевая.

    Returns:
        Абсолютная ссылка с `?sign=`.
    """
    path = reverse(route, kwargs=kwargs)
    try:
        version = file.stat().st_mtime_ns
    except OSError:
        version = 0
    sign = signer.sign(f"{path}:{version}")
    return request.build_absolute_uri(f"{path}?{urlencode({'sign': sign})}")


def check_picture_sign(request: Request) -> None:
    """Пускает по подписи из `?sign=`, если она выдана на этот самый адрес.

    Версию файла из подписи не сверяют: старая ссылка откроет нынешнюю картинку.

    Args:
        request: Запрос без токена.

    Raises:
        PermissionDenied: Подписи нет, она испорчена или выдана на другую картинку.
    """
    try:
        value = signer.unsign(request.query_params.get("sign", ""))
    except BadSignature:
        raise PermissionDenied(DENIED) from None
    if value.rpartition(":")[0] != request.path:
        raise PermissionDenied(DENIED)


def cacheable[R: HttpResponseBase](response: R) -> R:
    """Разрешает браузеру хранить ответ с картинкой."""
    response["Cache-Control"] = CACHE_CONTROL
    return response
