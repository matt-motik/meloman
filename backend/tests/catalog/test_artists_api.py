import uuid

import pytest
from django.utils import timezone
from rest_framework import status

from apps.audit.models import JournalAction, JournalEntry
from apps.catalog import tasks
from apps.catalog.models import Artist, ArtistAlias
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
TAKEN = "Исполнитель «AC/DC» уже есть в словаре. Если это другой исполнитель, добавьте уточнение."
PATH = "Beatles/1965 - Help! [FLAC 16-44]"


@pytest.fixture
def listener(make_user, client_for):
    return client_for(make_user(Role.LISTENER))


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
def beatles():
    return ArtistFactory.create(name="Beatles")


def url(artist):
    return f"{ARTISTS}{artist.pk}/"


def results(response):
    assert response.status_code == status.HTTP_200_OK
    return response.json()["results"]


def names(response):
    return [artist["name"] for artist in results(response)]


def album_of(artist, **fields):
    fields.setdefault("quality", "FLAC 16-44")
    album = AlbumFactory.create(artist=artist, **fields)
    TrackFactory.create(album=album)
    return album


def journal(action):
    return JournalEntry.objects.filter(action=action)


class TestList:
    def test_format(self, listener):
        artist = ArtistFactory.create(
            name="The Beatles", disambiguation="группа", sort_name="Beatles, The"
        )
        AlbumFactory.create_batch(2, artist=artist)

        [item] = results(listener.get(ARTISTS))

        assert item.pop("created_at")
        assert item == {
            "id": artist.pk,
            "name": "The Beatles",
            "disambiguation": "группа",
            "sort_name": "Beatles, The",
            "album_count": 2,
        }

    def test_pagination(self, listener):
        ArtistFactory.create_batch(51)

        first = listener.get(ARTISTS).json()
        small = listener.get(ARTISTS, {"page_size": 10}).json()

        assert first["count"] == 51
        assert len(first["results"]) == 50
        assert len(small["results"]) == 10

    def test_deleted_artist_is_hidden(self, listener):
        ArtistFactory.create(name="Есть")
        ArtistFactory.create(name="Удалён", deleted_at=timezone.now())

        response = listener.get(ARTISTS)

        assert names(response) == ["Есть"]
        assert response.json()["count"] == 1

    def test_album_count_skips_trashed_albums(self, listener, beatles):
        AlbumFactory.create(artist=beatles)
        AlbumFactory.create(artist=beatles, deleted_at=timezone.now())
        ArtistFactory.create(name="Без альбомов")

        counts = {item["name"]: item["album_count"] for item in results(listener.get(ARTISTS))}

        assert counts == {"Beatles": 1, "Без альбомов": 0}


class TestSearch:
    def test_by_name_ignoring_case(self, listener, beatles):
        ArtistFactory.create(name="Cream")

        assert names(listener.get(ARTISTS, {"search": "BEAT"})) == ["Beatles"]

    def test_by_alias(self, listener, beatles):
        ArtistAliasFactory.create(artist=beatles, name="Fab Four")
        ArtistFactory.create(name="Cream")

        assert names(listener.get(ARTISTS, {"search": "fab"})) == ["Beatles"]

    def test_two_matching_aliases_give_one_artist_and_the_right_count(self, listener, beatles):
        ArtistAliasFactory.create(artist=beatles, name="The Beatles")
        ArtistAliasFactory.create(artist=beatles, name="Beatles, The")
        AlbumFactory.create_batch(3, artist=beatles)

        [item] = results(listener.get(ARTISTS, {"search": "beatles"}))

        assert item["name"] == "Beatles"
        assert item["album_count"] == 3

    def test_every_word_must_be_found(self, listener, beatles):
        ArtistAliasFactory.create(artist=beatles, name="Fab Four")
        ArtistFactory.create(name="Fab Cream")

        assert names(listener.get(ARTISTS, {"search": "beatles four"})) == ["Beatles"]

    def test_deleted_artist_is_not_found_by_alias(self, listener):
        gone = ArtistFactory.create(name="Удалён", deleted_at=timezone.now())
        ArtistAliasFactory.create(artist=gone, name="Старое имя")

        assert names(listener.get(ARTISTS, {"search": "старое"})) == []


class TestOrdering:
    def test_sort_name_wins_over_name(self, listener):
        ArtistFactory.create(name="Cream")
        ArtistFactory.create(name="The Beatles", sort_name="Beatles, The")
        ArtistFactory.create(name="Abba")

        assert names(listener.get(ARTISTS, {"ordering": "artist_sort"})) == [
            "Abba",
            "The Beatles",
            "Cream",
        ]

    def test_without_sort_name_by_name_ignoring_case(self, listener):
        for name in ("cream", "Beck", "ABBA"):
            ArtistFactory.create(name=name)

        assert names(listener.get(ARTISTS, {"ordering": "artist_sort"})) == [
            "ABBA",
            "Beck",
            "cream",
        ]

    def test_default_is_by_sort_name(self, listener):
        ArtistFactory.create(name="Cream")
        ArtistFactory.create(name="Beck")

        assert names(listener.get(ARTISTS)) == ["Beck", "Cream"]

    def test_descending(self, listener):
        ArtistFactory.create(name="Beck")
        ArtistFactory.create(name="Cream")

        assert names(listener.get(ARTISTS, {"ordering": "-artist_sort"})) == ["Cream", "Beck"]

    def test_by_album_count(self, listener):
        many = ArtistFactory.create(name="Много")
        one = ArtistFactory.create(name="Один")
        ArtistFactory.create(name="Нет")
        AlbumFactory.create_batch(2, artist=many)
        AlbumFactory.create(artist=one)
        AlbumFactory.create(artist=one, deleted_at=timezone.now())
        AlbumFactory.create(artist=one, deleted_at=timezone.now())

        assert names(listener.get(ARTISTS, {"ordering": "album_count"})) == [
            "Нет",
            "Один",
            "Много",
        ]
        assert names(listener.get(ARTISTS, {"ordering": "-album_count"})) == [
            "Много",
            "Один",
            "Нет",
        ]


class TestCard:
    def test_aliases_and_albums(self, listener):
        mbid = uuid.uuid4()
        artist = ArtistFactory.create(name="Beck", musicbrainz_id=mbid)
        ArtistAliasFactory.create(artist=artist, name="Бек")
        ArtistAliasFactory.create(artist=artist, name="Beck Hansen")
        late = AlbumFactory.create(
            artist=artist,
            title="Odelay",
            year=1996,
            edition="1996, DGC, US",
            quality="FLAC 16-44",
            has_cover=True,
        )
        early = AlbumFactory.create(artist=artist, title="Mellow Gold", year=1994)
        AlbumFactory.create(artist=artist, title="Дубль", year=1994)
        AlbumFactory.create(artist=artist, title="Из корзины", year=1990, deleted_at=timezone.now())
        AlbumFactory.create()

        response = listener.get(url(artist))

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data.pop("created_at")
        assert data["albums"][0] == {
            "id": early.pk,
            "title": "Mellow Gold",
            "year": 1994,
            "edition": "",
            "quality": "",
            "has_cover": False,
        }
        assert data["albums"][2] == {
            "id": late.pk,
            "title": "Odelay",
            "year": 1996,
            "edition": "1996, DGC, US",
            "quality": "FLAC 16-44",
            "has_cover": True,
        }
        assert [album["title"] for album in data.pop("albums")] == [
            "Mellow Gold",
            "Дубль",
            "Odelay",
        ]
        assert [alias["name"] for alias in data.pop("aliases")] == ["Beck Hansen", "Бек"]
        assert data == {
            "id": artist.pk,
            "name": "Beck",
            "disambiguation": "",
            "sort_name": "",
            "musicbrainz_id": str(mbid),
            "album_count": 3,
        }

    def test_artist_without_albums_and_aliases(self, listener, beatles):
        data = listener.get(url(beatles)).json()

        assert (data["aliases"], data["albums"], data["musicbrainz_id"]) == ([], [], None)
        assert data["album_count"] == 0

    def test_deleted_artist_is_not_found(self, listener):
        artist = ArtistFactory.create(deleted_at=timezone.now())

        assert listener.get(url(artist)).status_code == status.HTTP_404_NOT_FOUND


class TestCreate:
    def test_artist_is_added_and_the_card_returned(self, make_user, client_for):
        intake = client_for(make_user(Role.INTAKE, username="ivan"))

        response = intake.post(
            ARTISTS,
            {"name": "The Beatles", "disambiguation": "группа", "sort_name": "Beatles, The"},
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED
        artist = Artist.objects.get()
        assert artist.name_key == "beatles"
        assert response.json() == {
            "id": artist.pk,
            "name": "The Beatles",
            "disambiguation": "группа",
            "sort_name": "Beatles, The",
            "musicbrainz_id": None,
            "album_count": 0,
            "aliases": [],
            "albums": [],
            "created_at": response.json()["created_at"],
        }

    def test_only_the_name_is_required(self, api):
        response = api.post(ARTISTS, {"name": "Cream"}, format="json")

        assert response.status_code == status.HTTP_201_CREATED
        artist = Artist.objects.get()
        assert (artist.disambiguation, artist.sort_name) == ("", "")

    def test_journal(self, api, editor):
        api.post(ARTISTS, {"name": "Beck", "disambiguation": "американский музыкант"})

        [entry] = journal(JournalAction.CREATE)
        assert entry.user == editor
        assert entry.object_id == Artist.objects.get().pk
        assert entry.message == "Исполнитель «Beck (американский музыкант)» добавлен в словарь."

    @pytest.mark.parametrize("name", ["AC/DC", "ac/dc", "Ac/Dc"])
    def test_taken_name_without_disambiguation(self, api, name):
        ArtistFactory.create(name="AC/DC")

        response = api.post(ARTISTS, {"name": name}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {
            "non_field_errors": [
                f"Исполнитель «{name}» уже есть в словаре. "
                "Если это другой исполнитель, добавьте уточнение."
            ]
        }
        assert Artist.objects.count() == 1
        assert not journal(JournalAction.CREATE).exists()

    def test_disambiguation_makes_it_another_artist(self, api):
        ArtistFactory.create(name="AC/DC")

        response = api.post(
            ARTISTS, {"name": "ac/dc", "disambiguation": "австралийская группа"}, format="json"
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert Artist.objects.count() == 2

    def test_name_of_a_deleted_artist_is_taken(self, api):
        ArtistFactory.create(name="AC/DC", deleted_at=timezone.now())

        response = api.post(ARTISTS, {"name": "AC/DC"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json()["non_field_errors"] == [TAKEN]

    @pytest.mark.parametrize("body", [{}, {"name": ""}, {"name": "   "}])
    def test_name_is_required(self, api, body):
        response = api.post(ARTISTS, body, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "name" in response.json()
        assert not Artist.objects.exists()

    def test_listener_cannot(self, listener):
        response = listener.post(ARTISTS, {"name": "Cream"}, format="json")

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert not Artist.objects.exists()


@pytest.fixture
def help_album(beatles, collection):
    """Альбом Beatles: его папка по шаблону зависит от имени исполнителя."""
    return album_of(beatles, title="Help!", year=1965, path=PATH)


class TestRename:
    def test_card_with_the_new_name_and_alias(self, api, beatles, help_album, sync):
        response = api.patch(url(beatles), {"name": "Fab Four"}, format="json")

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["name"] == "Fab Four"
        # Псевдоним уже в ответе, хотя карточку правили, а не открывали заново.
        assert [alias["name"] for alias in data["aliases"]] == ["Beatles"]
        assert [album["id"] for album in data["albums"]] == [help_album.pk]
        beatles.refresh_from_db()
        assert (beatles.name, beatles.name_key) == ("Fab Four", "fab four")
        assert ArtistAlias.objects.get().artist == beatles

    def test_alias_is_not_added_for_the_same_key(self, api, beatles, help_album, sync):
        response = api.patch(url(beatles), {"name": "The Beatles"}, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["aliases"] == []
        assert not ArtistAlias.objects.exists()

    def test_alias_is_not_added_when_it_is_taken(self, api, beatles, help_album, sync):
        other = ArtistFactory.create(name="Mersey Beat")
        ArtistAliasFactory.create(artist=other, name="beatles")

        response = api.patch(url(beatles), {"name": "Fab Four"}, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["aliases"] == []
        assert ArtistAlias.objects.get().artist == other

    def test_only_exact_old_name_is_replaced_in_tracks(self, api, beatles, help_album, sync):
        exact = TrackFactory.create(album=help_album, artist_display="Beatles")
        feat = TrackFactory.create(album=help_album, artist_display="Beatles feat. Eric Clapton")
        stranger = TrackFactory.create(album=AlbumFactory.create(), artist_display="Beatles")
        for track in (exact, feat):
            TrackArtistFactory.create(track=track, artist=beatles)

        api.patch(url(beatles), {"name": "Fab Four"}, format="json")

        exact.refresh_from_db()
        feat.refresh_from_db()
        stranger.refresh_from_db()
        assert exact.artist_display == "Fab Four"
        assert feat.artist_display == "Beatles feat. Eric Clapton"
        assert stranger.artist_display == "Beatles"

    def test_files_of_the_albums_are_queued_after_the_commit(
        self, api, beatles, help_album, sync, django_capture_on_commit_callbacks
    ):
        other = album_of(beatles, title="Revolver", year=1966, path="Beatles/1966 - Revolver")
        trashed = album_of(beatles, title="Rubber Soul", deleted_at=timezone.now())
        various = AlbumFactory.create(artist=ArtistFactory.create(name="Various"))
        credited = TrackFactory.create(album=various, artist_display="Beatles")
        TrackArtistFactory.create(track=credited, artist=beatles, position=1)
        untouched = AlbumFactory.create()
        TrackArtistFactory.create(track=TrackFactory.create(album=untouched), artist=beatles)

        with django_capture_on_commit_callbacks(execute=True):
            api.patch(url(beatles), {"name": "Fab Four"}, format="json")
            sync.assert_not_called()

        queued = {call.args[0] for call in sync.call_args_list}
        assert queued == {help_album.pk, other.pk, various.pk}
        assert sync.call_count == 3
        assert trashed.pk not in queued

    def test_taken_folder_stops_the_rename(self, api, beatles, help_album, collection, sync):
        track = TrackFactory.create(album=help_album, artist_display="Beatles")
        TrackArtistFactory.create(track=track, artist=beatles)
        (collection / "Fab Four/1965 - Help! [FLAC 16-44]").mkdir(parents=True)

        response = api.patch(url(beatles), {"name": "Fab Four"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {
            "non_field_errors": ["Папка «Fab Four/1965 - Help! [FLAC 16-44]» уже занята."]
        }
        beatles.refresh_from_db()
        track.refresh_from_db()
        assert (beatles.name, track.artist_display) == ("Beatles", "Beatles")
        assert not ArtistAlias.objects.exists()
        assert not journal(JournalAction.UPDATE).exists()
        sync.assert_not_called()

    def test_every_problem_is_listed(self, api, beatles, help_album, collection, sync):
        album_of(beatles, title="Revolver", year=1966, path="Beatles/1966 - Revolver")
        (collection / "Fab Four/1965 - Help! [FLAC 16-44]").mkdir(parents=True)
        (collection / "Fab Four/1966 - Revolver [FLAC 16-44]").mkdir(parents=True)

        response = api.patch(url(beatles), {"name": "Fab Four"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert sorted(response.json()["non_field_errors"]) == [
            "Папка «Fab Four/1965 - Help! [FLAC 16-44]» уже занята.",
            "Папка «Fab Four/1966 - Revolver [FLAC 16-44]» уже занята.",
        ]

    def test_trashed_albums_do_not_block(self, api, beatles, help_album, collection, sync):
        trashed = album_of(
            beatles,
            title="Revolver",
            path="Beatles/1966 - Revolver",
            deleted_at=timezone.now(),
        )
        (collection / "Fab Four/1966 - Revolver [FLAC 16-44]").mkdir(parents=True)

        response = api.patch(url(beatles), {"name": "Fab Four"}, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert trashed.pk not in {call.args[0] for call in sync.call_args_list}

    def test_taken_name_is_refused(self, api, beatles, sync):
        ArtistFactory.create(name="AC/DC")

        response = api.patch(url(beatles), {"name": "ac/dc"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json()["non_field_errors"] == [TAKEN.replace("AC/DC", "ac/dc")]
        beatles.refresh_from_db()
        assert beatles.name == "Beatles"

    def test_taken_name_with_disambiguation_is_refused(self, api, sync):
        ArtistFactory.create(name="Beck", disambiguation="американский музыкант")
        other = ArtistFactory.create(name="Бек", disambiguation="американский музыкант")

        response = api.patch(url(other), {"name": "beck"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_disambiguation_frees_the_name(self, api, sync):
        ArtistFactory.create(name="Beck")
        other = ArtistFactory.create(name="Бек")

        response = api.patch(
            url(other), {"name": "Beck", "disambiguation": "американский музыкант"}, format="json"
        )

        assert response.status_code == status.HTTP_200_OK

    def test_name_of_a_deleted_artist_is_taken(self, api, beatles, sync):
        ArtistFactory.create(name="AC/DC", deleted_at=timezone.now())

        response = api.patch(url(beatles), {"name": "AC/DC"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_own_name_in_another_case_is_fine(self, api, beatles, help_album, sync):
        response = api.patch(url(beatles), {"name": "BEATLES"}, format="json")

        assert response.status_code == status.HTTP_200_OK
        beatles.refresh_from_db()
        assert beatles.name == "BEATLES"
        assert not ArtistAlias.objects.exists()

    def test_deleted_artist_is_not_found(self, api):
        artist = ArtistFactory.create(deleted_at=timezone.now())

        response = api.patch(url(artist), {"name": "Другое"}, format="json")

        assert response.status_code == status.HTTP_404_NOT_FOUND


class TestOtherFields:
    def test_sort_name_queues_the_albums_of_the_artist(
        self, api, beatles, help_album, sync, django_capture_on_commit_callbacks
    ):
        album_of(beatles, title="Rubber Soul", deleted_at=timezone.now())
        track = TrackFactory.create(album=help_album, artist_display="Beatles")
        TrackArtistFactory.create(track=track, artist=beatles)
        various = AlbumFactory.create()
        TrackArtistFactory.create(track=TrackFactory.create(album=various), artist=beatles)

        with django_capture_on_commit_callbacks(execute=True):
            response = api.patch(url(beatles), {"sort_name": "Beatles, The"}, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["sort_name"] == "Beatles, The"
        sync.assert_called_once_with(help_album.pk)
        track.refresh_from_db()
        assert track.artist_display == "Beatles"
        assert not ArtistAlias.objects.exists()

    def test_disambiguation_touches_no_files(
        self, api, beatles, help_album, sync, django_capture_on_commit_callbacks
    ):
        with django_capture_on_commit_callbacks(execute=True) as callbacks:
            response = api.patch(url(beatles), {"disambiguation": "группа"}, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["disambiguation"] == "группа"
        assert callbacks == []
        sync.assert_not_called()
        [entry] = journal(JournalAction.UPDATE)
        assert entry.details == {
            "before": {"disambiguation": ""},
            "after": {"disambiguation": "группа"},
        }

    def test_disambiguation_cannot_repeat_another_artist(self, api, beatles, sync):
        ArtistFactory.create(name="Beatles", disambiguation="группа")

        response = api.patch(url(beatles), {"disambiguation": "группа"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_one_field_is_enough(self, api, beatles, sync):
        response = api.patch(url(beatles), {"sort_name": "Beatles, The"}, format="json")

        assert response.status_code == status.HTTP_200_OK
        beatles.refresh_from_db()
        assert (beatles.name, beatles.sort_name) == ("Beatles", "Beatles, The")

    def test_musicbrainz_id_cannot_be_edited(self, api, beatles, sync):
        api.patch(url(beatles), {"musicbrainz_id": str(uuid.uuid4()), "sort_name": "B"})

        beatles.refresh_from_db()
        assert beatles.musicbrainz_id is None


class TestJournal:
    def test_only_changed_fields_with_before_and_after(
        self, api, editor, beatles, help_album, sync
    ):
        response = api.patch(
            url(beatles),
            {"name": "Fab Four", "disambiguation": "", "sort_name": "Fab Four, The"},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK
        [entry] = journal(JournalAction.UPDATE)
        assert entry.user == editor
        assert entry.object_id == beatles.pk
        assert entry.message == "Изменён исполнитель"
        assert entry.details == {
            "before": {"name": "Beatles", "sort_name": ""},
            "after": {"name": "Fab Four", "sort_name": "Fab Four, The"},
        }

    def test_nothing_changed(
        self, api, beatles, help_album, sync, django_capture_on_commit_callbacks
    ):
        with django_capture_on_commit_callbacks(execute=True) as callbacks:
            response = api.patch(
                url(beatles),
                {"name": "Beatles", "disambiguation": "", "sort_name": ""},
                format="json",
            )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["name"] == "Beatles"
        assert not journal(JournalAction.UPDATE).exists()
        assert not ArtistAlias.objects.exists()
        assert callbacks == []
        sync.assert_not_called()

    def test_empty_request(self, api, beatles, sync):
        response = api.patch(url(beatles), {}, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert not journal(JournalAction.UPDATE).exists()
        sync.assert_not_called()

    def test_current_folder_is_not_checked_when_the_name_stays(
        self, api, beatles, help_album, collection, sync
    ):
        # Шаблон с тех пор поменяли, и новая папка занята, но имя не меняется.
        (collection / PATH).mkdir(parents=True)

        response = api.patch(url(beatles), {"name": "Beatles"}, format="json")

        assert response.status_code == status.HTTP_200_OK


class TestPermissions:
    def test_editor_edits(self, api, beatles, sync):
        assert api.patch(url(beatles), {"sort_name": "B"}, format="json").status_code == 200

    @pytest.mark.parametrize("role", [Role.LISTENER, Role.INTAKE])
    def test_others_cannot(self, make_user, client_for, beatles, sync, role):
        client = client_for(make_user(role))

        response = client.patch(url(beatles), {"name": "Fab Four"}, format="json")

        assert response.status_code == status.HTTP_403_FORBIDDEN
        beatles.refresh_from_db()
        assert beatles.name == "Beatles"
        assert not journal(JournalAction.UPDATE).exists()
        sync.assert_not_called()

    def test_put_and_delete_are_not_allowed(self, make_user, client_for, beatles, sync):
        owner = client_for(make_user(Role.OWNER))

        assert owner.put(url(beatles), {"name": "Fab Four"}, format="json").status_code == 405
        assert owner.delete(url(beatles)).status_code == 405
        assert Artist.objects.filter(pk=beatles.pk, deleted_at__isnull=True).exists()


class TestAnonymous:
    def test_every_method_needs_a_token(self, api_client, beatles):
        assert api_client.get(ARTISTS).status_code == status.HTTP_401_UNAUTHORIZED
        assert api_client.get(url(beatles)).status_code == status.HTTP_401_UNAUTHORIZED
        post = api_client.post(ARTISTS, {"name": "Cream"}, format="json")
        assert post.status_code == status.HTTP_401_UNAUTHORIZED
        patch = api_client.patch(url(beatles), {"name": "Cream"}, format="json")
        assert patch.status_code == status.HTTP_401_UNAUTHORIZED
