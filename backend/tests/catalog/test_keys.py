import importlib

import pytest
from django.apps import apps

from apps.catalog.keys import artist_key
from apps.catalog.models import Artist, ArtistAlias
from tests.factories import ArtistAliasFactory, ArtistFactory

pytestmark = pytest.mark.django_db

migration = importlib.import_module("apps.catalog.migrations.0005_artist_name_key")

NAMES = [
    "The Beatles",
    "BEATLES",
    "  Pink   Floyd ",
    "Simon & Garfunkel",
    "Santana feat. Rob Thomas",
    "The The",
    "Ария",
]


@pytest.mark.parametrize("name", NAMES)
def test_migration_keeps_same_rule(name):
    assert migration.name_key(name) == artist_key(name)


def test_key_filled_on_create():
    artist = ArtistFactory.create(name="The Beatles")
    alias = ArtistAliasFactory.create(artist=artist, name="BEATLES")

    assert artist.name_key == alias.name_key == "beatles"


def test_key_follows_rename():
    artist = ArtistFactory.create(name="Beatles")

    artist.name = "Simon & Garfunkel"
    artist.save()

    assert Artist.objects.get().name_key == "simon and garfunkel"


def test_key_follows_partial_save():
    alias = ArtistAliasFactory.create(name="Beatles")

    alias.name = "The Rolling Stones"
    alias.save(update_fields=["name"])

    assert ArtistAlias.objects.get().name_key == "rolling stones"


def test_migration_fills_existing_records():
    artist = ArtistFactory.create(name="The Beatles")
    ArtistAliasFactory.create(artist=artist, name="Beatles feat. Billy Preston")
    Artist.objects.update(name_key="")
    ArtistAlias.objects.update(name_key="")

    migration.fill_name_keys(apps, None)

    assert Artist.objects.get().name_key == "beatles"
    assert ArtistAlias.objects.get().name_key == "beatles"
