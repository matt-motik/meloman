from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework_simplejwt.token_blacklist.models import OutstandingToken

from apps.users.tasks import flush_expired_tokens
from tests.factories import UserFactory

pytestmark = pytest.mark.django_db


def make_token(jti: str, expires_in: timedelta) -> OutstandingToken:
    return OutstandingToken.objects.create(
        user=UserFactory.create(),
        jti=jti,
        token=jti,
        expires_at=timezone.now() + expires_in,
    )


def test_flush_removes_only_expired_tokens():
    make_token("expired", timedelta(days=-1))
    make_token("valid", timedelta(days=1))

    flush_expired_tokens()

    assert list(OutstandingToken.objects.values_list("jti", flat=True)) == ["valid"]
