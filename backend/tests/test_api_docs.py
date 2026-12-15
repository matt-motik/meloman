import tomllib

import pytest
from django.conf import settings


@pytest.mark.django_db
def test_schema_is_openapi(client):
    response = client.get("/api/schema/", HTTP_ACCEPT="application/json")

    assert response.status_code == 200
    schema = response.json()
    assert schema["openapi"].startswith("3.")
    assert schema["info"]["title"] == "Meloman API"


@pytest.mark.django_db
@pytest.mark.parametrize("url", ["/api/docs/", "/api/redoc/"])
def test_docs_pages_open(client, url):
    response = client.get(url)

    assert response.status_code == 200


@pytest.mark.django_db
def test_schema_version_comes_from_pyproject(client):
    with (settings.BASE_DIR / "pyproject.toml").open("rb") as pyproject:
        version = tomllib.load(pyproject)["project"]["version"]

    schema = client.get("/api/schema/", HTTP_ACCEPT="application/json").json()

    assert schema["info"]["version"] == version == "0.2.0"
