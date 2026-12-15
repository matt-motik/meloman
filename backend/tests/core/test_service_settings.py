import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError

from apps.core.models import CaseStyle, ServiceSettings, validate_folder_template

pytestmark = pytest.mark.django_db


def test_load_creates_settings_with_defaults():
    settings = ServiceSettings.load()

    assert settings.pk == 1
    assert settings.incoming_path == "/music/incoming"
    assert settings.case_style == CaseStyle.TITLE
    assert settings.settle_minutes == 5
    assert ServiceSettings.objects.count() == 1


def test_second_load_comes_from_cache(django_assert_num_queries):
    ServiceSettings.load()

    with django_assert_num_queries(0):
        ServiceSettings.load()


def test_save_resets_cache():
    settings = ServiceSettings.load()
    settings.case_style = CaseStyle.AS_IS
    settings.save()

    assert ServiceSettings.load().case_style == CaseStyle.AS_IS


def test_save_always_writes_single_row():
    ServiceSettings(pk=2, lms_url="http://nas.local:9000").save()

    assert ServiceSettings.objects.count() == 1
    assert ServiceSettings.load().lms_url == "http://nas.local:9000"


def test_second_row_rejected_by_database():
    with pytest.raises(IntegrityError):
        ServiceSettings.objects.bulk_create([ServiceSettings(pk=2)])


def test_settings_cannot_be_deleted():
    with pytest.raises(ValidationError):
        ServiceSettings.load().delete()


def test_defaults_pass_validation():
    ServiceSettings.load().full_clean()


def test_relative_path_rejected():
    settings = ServiceSettings.load()
    settings.incoming_path = "music/incoming"

    with pytest.raises(ValidationError) as error:
        settings.full_clean()

    assert "incoming_path" in error.value.message_dict


def test_same_folder_twice_rejected():
    settings = ServiceSettings.load()
    settings.trash_path = settings.collection_path

    with pytest.raises(ValidationError):
        settings.full_clean()


@pytest.mark.parametrize(
    "template",
    [
        "{artist}/{year} - {album}/{track:02} - {title}",
        "{artist}/{album} ({edition})/{disc}-{track:02} {title}",
    ],
)
def test_valid_folder_template(template):
    validate_folder_template(template)


@pytest.mark.parametrize(
    "template",
    [
        "{artist}/{album}/{unknown}",
        "{artist}/{album}",
        "/{artist}/{track:02} - {title}",
        "{artist}/../{title}",
        "{artist}/{track:zz} - {title}",
        "{artist}/{title",
    ],
)
def test_invalid_folder_template(template):
    with pytest.raises(ValidationError):
        validate_folder_template(template)


def test_str():
    assert str(ServiceSettings.load()) == "Настройки сервиса"


def test_admin_list_opens_settings_form(admin_client):
    response = admin_client.get("/admin/core/servicesettings/")

    assert response.status_code == 302
    assert response.url == "/admin/core/servicesettings/1/change/"


def test_admin_save_records_who_changed(admin_client, admin_user):
    data = {
        field: value
        for field, value in vars(ServiceSettings.load()).items()
        if not field.startswith("_") and field not in {"id", "updated_by_id", "updated_at"}
    }
    data["case_style"] = CaseStyle.SENTENCE

    response = admin_client.post("/admin/core/servicesettings/1/change/", data)

    assert response.status_code == 302
    settings = ServiceSettings.load()
    assert settings.case_style == CaseStyle.SENTENCE
    assert settings.updated_by == admin_user
