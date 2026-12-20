"""Прослушивание трека в браузере по подписанной ссылке.

Тег `<audio>` не умеет присылать токен, поэтому карточка трека отдаёт ссылку с подписью.
Ссылка открывает один трек одному пользователю и живёт два часа. Права проверяет Django,
а сам файл в Docker отдаёт Nginx.
"""

import logging
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote, urlencode

from django.conf import settings
from django.core.signing import BadSignature, TimestampSigner
from django.http import FileResponse, Http404, HttpResponse, HttpResponseBase
from django.urls import reverse
from rest_framework.exceptions import PermissionDenied, UnsupportedMediaType
from rest_framework.request import Request

from apps.catalog.models import PLAYABLE_TYPES, AudioFormat, Track
from apps.intake.models import CandidateTrack
from apps.users.models import User

logger = logging.getLogger(__name__)

# Альбом целиком успевает доиграть, а карточка при каждом открытии выдаёт свежую ссылку.
LINK_LIFETIME = timedelta(hours=2)
DENIED = "Ссылка неверна или устарела — откройте карточку трека заново."
# Адрес внутренней папки Nginx, откуда он отдаёт файлы (`location ... internal` в его конфиге).
ACCEL_PREFIX = "/protected-music/"

signer = TimestampSigner(salt="audio-preview")


def audio_url(request: Request | None, track: Track | CandidateTrack) -> str | None:
    """Ссылка на прослушивание трека; пусто без запроса или если браузер формат не играет."""
    if request is None or not track.playable:
        return None
    if isinstance(track, CandidateTrack):
        kind = "candidate"
        route = reverse(
            "candidate-track-audio", kwargs={"pk": track.candidate_id, "track_id": track.pk}
        )
    else:
        kind = "track"
        route = reverse("track-audio", kwargs={"pk": track.pk})
    sign = signer.sign(f"{kind}:{track.pk}:{request.user.pk}")
    return request.build_absolute_uri(f"{route}?{urlencode({'sign': sign})}")


def check_sign(request: Request, kind: str, track_id: str, permission: str) -> None:
    """Пускает по подписи из `?sign=`, если ссылка годится для этого трека и права ещё есть.

    Args:
        request: Запрос без токена: пользователь берётся из подписи.
        kind: Чей трек: `"track"` — коллекции, `"candidate"` — кандидата.
        track_id: ID трека из адреса.
        permission: Право, которое должно быть у пользователя из подписи.

    Raises:
        PermissionDenied: Подписи нет, она неверна, просрочена или выдана на другой трек,
            пользователя заблокировали или у него больше нет права.
    """
    user = _signed_user(request.query_params.get("sign", ""), kind, track_id)
    if user is None or not user.has_perm(permission):
        raise PermissionDenied(DENIED)


def _signed_user(sign: str, kind: str, track_id: str) -> User | None:
    """Пользователь, которому выдана ссылка на этот трек; пусто, если ссылка не годится."""
    try:
        value = signer.unsign(sign, max_age=LINK_LIFETIME)
    except BadSignature:
        return None
    signed_kind, signed_track, user_id = value.split(":")
    if (signed_kind, signed_track) != (kind, track_id):
        return None
    return User.objects.filter(pk=user_id, is_active=True).first()


def audio_response(file: Path, audio_format: str) -> HttpResponseBase:
    """Файл трека для тега `<audio>`.

    С `AUDIO_ACCEL_ROOT` ответ пустой, а файл с перемоткой отдаёт Nginx по заголовку
    `X-Accel-Redirect`; без неё файл отдаёт сам Django.

    Raises:
        UnsupportedMediaType: Браузер этот формат не играет.
        Http404: Файла нет на диске или он лежит вне `AUDIO_ACCEL_ROOT`.
    """
    if audio_format not in PLAYABLE_TYPES:
        label = AudioFormat(audio_format).label
        raise UnsupportedMediaType(audio_format, detail=f"Формат {label} браузер не играет.")
    if not file.is_file():
        raise Http404
    content_type = PLAYABLE_TYPES[audio_format]
    if not settings.AUDIO_ACCEL_ROOT:
        return FileResponse(file.open("rb"), content_type=content_type)
    root = Path(settings.AUDIO_ACCEL_ROOT)
    if not file.is_relative_to(root):
        logger.error(
            "Файл %s лежит вне папки %s, которую отдаёт Nginx: проверьте пути в настройках "
            "сервиса и AUDIO_ACCEL_ROOT",
            file,
            root,
        )
        raise Http404
    # Content-Type обязателен: Nginx берёт его из ответа Django, иначе будет text/html.
    response = HttpResponse(content_type=content_type)
    # В именах бывают `;`, `#`, `?` и `%`; Nginx раскодирует адрес сам.
    response["X-Accel-Redirect"] = ACCEL_PREFIX + quote(file.relative_to(root).as_posix())
    return response
