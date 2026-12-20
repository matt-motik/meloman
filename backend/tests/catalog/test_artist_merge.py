import pytest
from django.utils import timezone
from rest_framework import status

from apps.audit.models import JournalAction, JournalEntry
from apps.catalog import tasks
from apps.catalog.models import Artist, ArtistAlias, TrackArtist
from apps.core.models import ServiceSettings
from apps.users.roles import Role
from tests.factories import (
    AlbumFactory,
    ArtistAliasFactory,
    ArtistFactory,
    TrackArtistFactory,
    TrackFactory,
)

pytestmark = pytest.mark.django_db

ARTISTS = "/api/v1/artists/"
SAME_EDITION = "У «Beatles» уже есть «Help!» с тем же изданием и качеством."


@pytest.fixture
def editor(make_user):
    return make_user(Role.EDITOR, username="elena")


@pytest.fixture
def api(editor, client_for):
    return client_for(editor)


@pytest.fixture
def collection(tmp_path):
    service = ServiceSettings.load()
    service.collection_path = str(tmp_path)
    service.save()
    return tmp_path


@pytest.fixture
def sync(mocker):
    return mocker.patch.object(tasks.sync_album_files, "delay")


@pytest.fixture
def source():
    return ArtistFactory.create(name="Fab Four")


@pytest.fixture
def target():
    return ArtistFactory.create(name="Beatles")


def url(artist):
    return f"{ARTISTS}{artist.pk}/merge/"


def merge(api, source, target):
    return api.post(url(source), {"into": target.pk}, format="json")


def album_of(artist, **fields):
    fields.setdefault("quality", "FLAC 16-44")
    album = AlbumFactory.create(artist=artist, **fields)
    TrackFactory.create(album=album)
    return album


def credit(album, display, *artists):
    """Трек альбома с исполнителями по порядку."""
    track = TrackFactory.create(album=album, artist_display=display)
    for position, artist in enumerate(artists):
        TrackArtistFactory.create(track=track, artist=artist, position=position)
    return track


def display_of(track):
    track.refresh_from_db()
    return track.artist_display


def journal():
    return JournalEntry.objects.filter(action=JournalAction.MERGE)


def assert_nothing_changed(source, target, *albums):
    assert Artist.objects.filter(pk=source.pk).exists()
    for album in albums:
        album.refresh_from_db()
        assert album.artist == source
    assert not ArtistAlias.objects.exists()
    assert not journal().exists()


class TestMerge:
    def test_card_of_the_target(self, api, source, target, sync):
        help_album = album_of(source, title="Help!", year=1965)
        revolver = album_of(target, title="Revolver", year=1966)
        ArtistAliasFactory.create(artist=source, name="Four Lads")

        response = merge(api, source, target)

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["id"] == target.pk
        assert data["name"] == "Beatles"
        assert data["album_count"] == 2
        assert [album["id"] for album in data["albums"]] == [help_album.pk, revolver.pk]
        assert [alias["name"] for alias in data["aliases"]] == ["Fab Four", "Four Lads"]

    def test_source_is_deleted(self, api, source, target, sync):
        merge(api, source, target)

        assert not Artist.objects.filter(pk=source.pk).exists()
        assert api.get(f"{ARTISTS}{source.pk}/").status_code == status.HTTP_404_NOT_FOUND

    def test_albums_move_including_the_trashed_ones(self, api, source, target, sync):
        active = album_of(source, title="Help!")
        trashed = album_of(source, title="Revolver", deleted_at=timezone.now())

        merge(api, source, target)

        active.refresh_from_db()
        trashed.refresh_from_db()
        assert active.artist == target
        assert trashed.artist == target

    def test_track_credits_move_and_keep_their_position(self, api, source, target, sync):
        guest = ArtistFactory.create(name="Billy Preston")
        album = AlbumFactory.create()
        track = credit(album, "Billy Preston feat. Fab Four", guest, source)

        merge(api, source, target)

        [first, second] = TrackArtist.objects.filter(track=track)
        assert (first.artist, first.position) == (guest, 0)
        assert (second.artist, second.position) == (target, 1)

    def test_credit_of_the_target_is_not_doubled(self, api, source, target, sync):
        track = credit(AlbumFactory.create(), "Fab Four & Beatles", source, target)
        only_source = credit(AlbumFactory.create(), "Fab Four", source)

        merge(api, source, target)

        [link] = TrackArtist.objects.filter(track=track)
        assert (link.artist, link.position) == (target, 1)
        assert TrackArtist.objects.get(track=only_source).artist == target
        assert TrackArtist.objects.count() == 2

    def test_aliases_move(self, api, source, target, sync):
        ArtistAliasFactory.create(artist=source, name="Four Lads")
        ArtistAliasFactory.create(artist=target, name="Mersey Beat")

        merge(api, source, target)

        assert sorted(ArtistAlias.objects.values_list("name", "artist")) == [
            ("Fab Four", target.pk),
            ("Four Lads", target.pk),
            ("Mersey Beat", target.pk),
        ]

    def test_name_of_the_source_becomes_an_alias(self, api, source, target, sync):
        merge(api, source, target)

        alias = ArtistAlias.objects.get()
        assert (alias.artist, alias.name, alias.name_key) == (target, "Fab Four", "fab four")

    def test_no_alias_when_the_key_is_the_name_of_the_target(self, api, target, sync):
        source = ArtistFactory.create(name="The Beatles", disambiguation="кавер-группа")

        response = merge(api, source, target)

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["aliases"] == []
        assert not ArtistAlias.objects.exists()

    def test_no_alias_when_the_name_is_an_alias_already(self, api, source, target, sync):
        other = ArtistFactory.create(name="Mersey Beat")
        alias = ArtistAliasFactory.create(artist=other, name="fab four")

        merge(api, source, target)

        assert list(ArtistAlias.objects.all()) == [alias]

    def test_only_the_exact_name_is_replaced_in_tracks(self, api, source, target, sync):
        album = AlbumFactory.create(artist=source)
        exact = credit(album, "Fab Four", source)
        feat = credit(album, "Fab Four feat. Eric Clapton", source)
        sorted_name = credit(album, "Four, Fab", source)
        stranger = credit(AlbumFactory.create(), "Fab Four", ArtistFactory.create())

        merge(api, source, target)

        assert display_of(exact) == "Beatles"
        assert display_of(feat) == "Fab Four feat. Eric Clapton"
        assert display_of(sorted_name) == "Four, Fab"
        assert display_of(stranger) == "Fab Four"

    def test_files_are_queued_after_the_commit(
        self, api, source, target, sync, django_capture_on_commit_callbacks
    ):
        moved = album_of(source, title="Help!")
        album_of(source, title="Rubber Soul", deleted_at=timezone.now())
        album_of(target, title="Revolver")
        various = AlbumFactory.create(artist=ArtistFactory.create(name="Various"))
        credit(various, "Fab Four", various.artist, source)
        # Запись в теге другая: файлам этого альбома ничего не нужно.
        credit(AlbumFactory.create(), "Fab Four feat. Eric Clapton", source)
        trashed_various = AlbumFactory.create(deleted_at=timezone.now())
        credit(trashed_various, "Fab Four", trashed_various.artist, source)

        with django_capture_on_commit_callbacks(execute=True):
            response = merge(api, source, target)
            sync.assert_not_called()

        assert response.status_code == status.HTTP_200_OK
        assert sorted(call.args[0] for call in sync.call_args_list) == sorted(
            [moved.pk, various.pk]
        )

    def test_journal(self, api, editor, source, target, sync):
        active = album_of(source, title="Help!")
        trashed = album_of(source, title="Revolver", deleted_at=timezone.now())
        album_of(target, title="Rubber Soul")

        merge(api, source, target)

        [entry] = journal()
        assert entry.user == editor
        assert (entry.object_id, entry.object_repr) == (target.pk, "Beatles")
        assert entry.message == "Исполнитель «Fab Four» влит в «Beatles»."
        assert entry.details == {
            "merged": {"id": source.pk, "name": "Fab Four"},
            "albums": [active.pk, trashed.pk],
        }

    def test_artist_without_anything_is_merged(self, api, source, target, sync):
        response = merge(api, source, target)

        assert response.status_code == status.HTTP_200_OK
        assert not Artist.objects.filter(pk=source.pk).exists()
        sync.assert_not_called()

    def test_other_edition_is_not_a_twin(self, api, source, target, sync):
        moved = album_of(source, title="Help!", edition="2009 Remaster")
        album_of(target, title="Help!", edition="1987", path="Beatles/Help! 1987")
        album_of(
            target,
            title="Help!",
            edition="2009 Remaster",
            quality="FLAC 24-96",
            path="Beatles/Help! 2009 Hi-Res",
        )

        response = merge(api, source, target)

        assert response.status_code == status.HTTP_200_OK
        moved.refresh_from_db()
        assert moved.artist == target

    def test_trashed_album_of_the_target_is_not_a_twin(self, api, source, target, sync):
        album_of(source, title="Help!")
        album_of(target, title="Help!", deleted_at=timezone.now())

        assert merge(api, source, target).status_code == status.HTTP_200_OK


class TestRefusal:
    def test_same_edition_is_listed_and_nothing_changes(self, api, source, target, sync):
        moved = album_of(source, title="Help!", year=1965)
        album_of(target, title="HELP!", year=1965)
        track = credit(moved, "Fab Four", source)

        response = merge(api, source, target)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {"non_field_errors": [SAME_EDITION]}
        assert_nothing_changed(source, target, moved)
        assert display_of(track) == "Fab Four"
        assert TrackArtist.objects.get(track=track).artist == source
        sync.assert_not_called()

    def test_taken_folder(self, api, source, target, collection, sync):
        moved = album_of(source, title="Help!", year=1965)
        (collection / "Beatles/1965 - Help! [FLAC 16-44]").mkdir(parents=True)

        response = api.post(url(source), {"into": target.pk}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {
            "non_field_errors": ["Папка «Beatles/1965 - Help! [FLAC 16-44]» уже занята."]
        }
        assert_nothing_changed(source, target, moved)
        sync.assert_not_called()

    def test_every_problem_is_listed(self, api, source, target, collection, sync):
        album_of(source, title="Help!", year=1965)
        album_of(source, title="Revolver", year=1966)
        album_of(source, title="Rubber Soul", year=1965)
        album_of(target, title="Help!", year=1965)
        (collection / "Beatles/1966 - Revolver [FLAC 16-44]").mkdir(parents=True)

        response = merge(api, source, target)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json()["non_field_errors"] == [
            SAME_EDITION,
            "Папка «Beatles/1966 - Revolver [FLAC 16-44]» уже занята.",
        ]

    def test_trashed_albums_of_the_source_do_not_block(self, api, source, target, collection, sync):
        album_of(source, title="Help!", year=1965, deleted_at=timezone.now())
        album_of(target, title="Help!", year=1965)
        (collection / "Beatles/1965 - Help! [FLAC 16-44]").mkdir(parents=True)

        assert merge(api, source, target).status_code == status.HTTP_200_OK

    def test_the_artist_itself(self, api, source, sync):
        response = merge(api, source, source)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {"into": ["Исполнителя нельзя слить с самим собой."]}
        assert_nothing_changed(source, source)

    def test_deleted_target(self, api, source, sync):
        deleted = ArtistFactory.create(name="Silver Beatles", deleted_at=timezone.now())

        response = merge(api, source, deleted)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {"into": ["Такого исполнителя в словаре нет."]}
        assert_nothing_changed(source, deleted)

    def test_missing_target(self, api, source, target, sync):
        response = api.post(url(source), {"into": target.pk + 1000}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {"into": ["Такого исполнителя в словаре нет."]}

    def test_target_is_required(self, api, source, sync):
        response = api.post(url(source), {}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert list(response.json()) == ["into"]
        assert Artist.objects.filter(pk=source.pk).exists()

    def test_deleted_source_is_not_found(self, api, target, sync):
        deleted = ArtistFactory.create(name="Silver Beatles", deleted_at=timezone.now())

        assert merge(api, deleted, target).status_code == status.HTTP_404_NOT_FOUND

    def test_missing_source_is_not_found(self, api, source, target, sync):
        response = api.post(f"{ARTISTS}{source.pk + 1000}/merge/", {"into": target.pk})

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_only_post(self, api, source, sync):
        assert api.get(url(source)).status_code == status.HTTP_405_METHOD_NOT_ALLOWED


class TestPermissions:
    @pytest.mark.parametrize("role", [Role.EDITOR, Role.OWNER])
    def test_editor_and_owner_merge(self, make_user, client_for, source, target, sync, role):
        client = client_for(make_user(role))

        assert merge(client, source, target).status_code == status.HTTP_200_OK

    @pytest.mark.parametrize("role", [Role.LISTENER, Role.INTAKE, Role.DELETION])
    def test_others_cannot(self, make_user, client_for, source, target, sync, role):
        album = album_of(source)
        client = client_for(make_user(role))

        response = merge(client, source, target)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert_nothing_changed(source, target, album)
        sync.assert_not_called()

    def test_anonymous_needs_a_token(self, api_client, source, target):
        response = merge(api_client, source, target)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert Artist.objects.filter(pk=source.pk).exists()
