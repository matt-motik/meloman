import pytest
from rest_framework import status

from apps.users.roles import Role
from tests.factories import AlbumFactory, TrackFactory

pytestmark = pytest.mark.django_db

GENRES = "/api/v1/genres/"


def test_listener_sees_collection_genres(make_user, client_for):
    AlbumFactory.create(genre="Heavy Metal")
    TrackFactory.create(genre="heavy metal")
    TrackFactory.create(genre="Folk-Rock")
    AlbumFactory.create(genre="")

    response = client_for(make_user(Role.LISTENER)).get(GENRES)

    assert response.status_code == status.HTTP_200_OK
    # Одно написание на жанр, и это написание альбомов.
    assert response.json() == ["Folk-Rock", "Heavy Metal"]


def test_sorted_ignoring_case(make_user, client_for):
    for genre in ("rock", "Blues", "jazz"):
        AlbumFactory.create(genre=genre)

    response = client_for(make_user(Role.LISTENER)).get(GENRES)

    assert response.json() == ["Blues", "jazz", "rock"]


def test_needs_view_right(make_user, client_for):
    response = client_for(make_user()).get(GENRES)

    assert response.status_code == status.HTTP_403_FORBIDDEN
