import pytest
from django.contrib.auth import get_user_model

from apps.users.models import User
from tests.factories import DEFAULT_PASSWORD, UserFactory


def test_project_uses_custom_user_model():
    assert get_user_model() is User


@pytest.mark.django_db
def test_user_factory_creates_user_with_usable_password():
    user = UserFactory.create()

    assert User.objects.filter(pk=user.pk).exists()
    assert user.check_password(DEFAULT_PASSWORD)


@pytest.mark.django_db
def test_admin_login_page_opens(client):
    response = client.get("/admin/login/")

    assert response.status_code == 200


def test_admin_index_opens_for_superuser(admin_client):
    response = admin_client.get("/admin/")

    assert response.status_code == 200
