import re

import pytest
from drf_spectacular.generators import SchemaGenerator
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory

from apps.core.pagination import PageNumberPagination

# Методы, которые работают без токена.
PUBLIC_ENDPOINTS = {
    ("post", "/api/v1/auth/token/"),
    ("post", "/api/v1/auth/token/refresh/"),
    # Прослушивание и картинки открывает подпись в ссылке, а не токен.
    ("get", "/api/v1/tracks/{id}/audio/"),
    ("get", "/api/v1/candidates/{id}/tracks/{track_id}/audio/"),
    ("get", "/api/v1/albums/{id}/cover/"),
    ("get", "/api/v1/albums/{id}/thumb/"),
    ("get", "/api/v1/candidates/{id}/covers/{cover_id}/"),
}


def paginate(query: str) -> list[int]:
    request = Request(APIRequestFactory().get(f"/items/{query}"))
    page = PageNumberPagination().paginate_queryset(list(range(500)), request)
    assert page is not None
    return page


def test_default_page_size_is_50():
    assert len(paginate("")) == 50


def test_client_can_ask_for_bigger_page():
    assert len(paginate("?page_size=120")) == 120


def test_page_size_is_capped_at_200():
    assert len(paginate("?page_size=1000")) == 200


@pytest.mark.django_db
def test_every_api_method_requires_token(api_client):
    schema = SchemaGenerator().get_schema(request=None, public=True)

    for path, methods in schema["paths"].items():
        url = re.sub(r"\{[^}]+\}", "1", path)
        for method in methods:
            if (method, path) in PUBLIC_ENDPOINTS:
                continue
            response = getattr(api_client, method)(url)
            assert response.status_code == 401, f"{method.upper()} {path}"


@pytest.mark.django_db
def test_cors_allows_only_trusted_origin(client, settings):
    settings.CORS_ALLOWED_ORIGINS = ["http://tv.local:5173"]

    trusted = client.options(
        "/api/schema/",
        HTTP_ORIGIN="http://tv.local:5173",
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
    )
    stranger = client.options(
        "/api/schema/",
        HTTP_ORIGIN="http://evil.example",
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
    )

    assert trusted["Access-Control-Allow-Origin"] == "http://tv.local:5173"
    assert "Access-Control-Allow-Origin" not in stranger
