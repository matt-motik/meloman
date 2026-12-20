import pytest
from django.utils import timezone
from rest_framework import status

from apps.audit.models import JournalAction, JournalEntry
from apps.catalog.models import AudioFormat
from apps.intake import workflow
from apps.intake.models import (
    NO_COVER,
    Candidate,
    CandidateStatus,
    CoverSource,
    DuplicateDecision,
    Proposal,
    ProposalField,
    ProposalSource,
)
from apps.intake.selection import FieldChoice, Selection, save_selection
from apps.users.roles import Role
from tests.factories import (
    AlbumFactory,
    ArtistAliasFactory,
    ArtistFactory,
    CandidateCoverFactory,
    CandidateFactory,
    CandidateTrackFactory,
    ProposalFactory,
    TrackFactory,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def anna(make_user):
    return make_user(Role.INTAKE, username="anna")


@pytest.fixture
def candidate(anna):
    return CandidateFactory.create(
        status=CandidateStatus.IN_PROGRESS,
        taken_by=anna,
        taken_at=timezone.now(),
        quality="FLAC 16-44",
    )


@pytest.fixture
def put(anna, client_for):
    """PUT набора выбора от имени того, кто взял кандидата."""

    def send(candidate, data, user=None):
        client = client_for(user or anna)
        return client.put(f"/api/v1/candidates/{candidate.pk}/selection/", data, format="json")

    return send


def variant(candidate, value, *, field=ProposalField.ARTIST, source=ProposalSource.TAG, **extra):
    return ProposalFactory.create(
        candidate=candidate, field=field, proposed_value=value, source=source, **extra
    )


def selected(candidate, field, track=None):
    return Proposal.objects.filter(
        candidate=candidate, field=field, track=track, is_selected=True
    ).first()


def edits():
    return JournalEntry.objects.filter(action=JournalAction.CANDIDATE_EDIT)


class TestFields:
    def test_select_variant(self, candidate, put):
        tag = variant(candidate, "Хелависа", is_selected=True, current_value="Хелависа")
        folder = variant(candidate, "Мельница", source=ProposalSource.FOLDER)

        response = put(candidate, {"fields": [{"field": "artist", "proposal": folder.pk}]})

        assert response.status_code == status.HTTP_200_OK
        assert selected(candidate, ProposalField.ARTIST) == folder
        tag.refresh_from_db()
        assert not tag.is_selected
        entry = edits().get()
        assert entry.message == "Исполнитель: «Хелависа» → «Мельница»."
        assert entry.details["source"] == ProposalSource.FOLDER
        # Ответ — карточка с уже отмеченным вариантом.
        card = {p["id"]: p for p in response.json()["proposals"]}
        assert card[folder.pk]["is_selected"]

    def test_own_value(self, candidate, put, anna):
        variant(candidate, "Хелависа", is_selected=True, current_value="Хелависа")

        put(candidate, {"fields": [{"field": "artist", "value": "  Мельница  "}]})

        own = selected(candidate, ProposalField.ARTIST)
        assert own.source == ProposalSource.USER
        assert own.proposed_value == "Мельница"
        assert own.confidence == 100
        assert own.created_by == anna
        # «Сейчас в файле» берётся у вариантов из файла.
        assert own.current_value == "Хелависа"

    def test_own_value_updated_not_duplicated(self, candidate, put):
        put(candidate, {"fields": [{"field": "album", "value": "Risk"}]})
        put(candidate, {"fields": [{"field": "album", "value": "Risk (Japan)"}]})

        own = Proposal.objects.filter(candidate=candidate, source=ProposalSource.USER)
        assert [p.proposed_value for p in own] == ["Risk (Japan)"]
        assert [e.message for e in edits().order_by("pk")] == [
            "Альбом: «как в файле» → «Risk».",
            "Альбом: «Risk» → «Risk (Japan)».",
        ]

    def test_own_value_selected_again(self, candidate, put):
        own = variant(candidate, "Мельница", source=ProposalSource.USER)
        tag = variant(candidate, "Хелависа", is_selected=True)

        put(candidate, {"fields": [{"field": "artist", "value": "Мельница"}]})

        assert selected(candidate, ProposalField.ARTIST) == own
        tag.refresh_from_db()
        assert not tag.is_selected

    def test_as_is(self, candidate, put):
        variant(candidate, "Rock", field=ProposalField.GENRE, is_selected=True)

        put(candidate, {"fields": [{"field": "genre", "as_is": True}]})

        assert selected(candidate, ProposalField.GENRE) is None
        assert edits().get().message == "Жанр: «Rock» → «как в файле»."

    def test_track_field(self, candidate, put):
        track = CandidateTrackFactory.create(candidate=candidate, disc_number=2, track_number=3)
        title = variant(
            candidate, "Insomnia", field=ProposalField.TRACK_TITLE, track=track, is_selected=True
        )
        other = variant(candidate, "Insomnia (Remix)", field=ProposalField.TRACK_TITLE, track=track)

        put(
            candidate,
            {"fields": [{"field": "track_title", "track": track.pk, "proposal": other.pk}]},
        )

        assert selected(candidate, ProposalField.TRACK_TITLE, track) == other
        title.refresh_from_db()
        assert not title.is_selected
        entry = edits().get()
        assert entry.message == "Трек 2-03, название трека: «Insomnia» → «Insomnia (Remix)»."
        assert entry.details["track"] == track.pk

    def test_track_without_number_in_journal(self, candidate, put):
        track = CandidateTrackFactory.create(candidate=candidate, track_number=None)

        put(candidate, {"fields": [{"field": "track_title", "track": track.pk, "value": "Intro"}]})

        assert edits().get().message.startswith("Трек 1-??, название трека:")

    def test_same_set_twice_writes_journal_once(self, candidate, put):
        folder = variant(candidate, "Мельница", source=ProposalSource.FOLDER)
        data = {
            "fields": [
                {"field": "artist", "proposal": folder.pk},
                {"field": "album", "value": "Люцифераза"},
                {"field": "genre", "as_is": True},
            ]
        }

        put(candidate, data)
        response = put(candidate, data)

        assert response.status_code == status.HTTP_200_OK
        assert edits().count() == 2

    def test_fields_outside_set_untouched(self, candidate, put):
        artist = variant(candidate, "Queen", is_selected=True)

        put(candidate, {"fields": [{"field": "album", "value": "A Kind Of Magic"}]})

        assert selected(candidate, ProposalField.ARTIST) == artist

    @pytest.mark.parametrize(
        ("field", "value", "saved"),
        [
            ("year", "1986", "1986"),
            ("release_year", "02004", "2004"),
            ("country", "jp", "JP"),
            ("label", "Toshiba EMI", "Toshiba EMI"),
        ],
    )
    def test_value_normalized(self, candidate, put, field, value, saved):
        put(candidate, {"fields": [{"field": field, "value": value}]})

        assert selected(candidate, field).proposed_value == saved


class TestFieldErrors:
    @pytest.fixture
    def track(self, candidate):
        return CandidateTrackFactory.create(candidate=candidate)

    def test_variant_of_other_candidate(self, candidate, put):
        foreign = variant(CandidateFactory.create(), "Queen")

        response = put(candidate, {"fields": [{"field": "artist", "proposal": foreign.pk}]})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {
            "fields": {"0": {"proposal": ["У этого поля нет такого варианта."]}}
        }

    def test_variant_of_other_field(self, candidate, put):
        album = variant(candidate, "Risk", field=ProposalField.ALBUM)

        response = put(candidate, {"fields": [{"field": "artist", "proposal": album.pk}]})

        assert "proposal" in response.json()["fields"]["0"]

    def test_variant_of_other_track(self, candidate, put, track):
        other = CandidateTrackFactory.create(candidate=candidate)
        title = variant(candidate, "Intro", field=ProposalField.TRACK_TITLE, track=other)

        response = put(
            candidate,
            {"fields": [{"field": "track_title", "track": track.pk, "proposal": title.pk}]},
        )

        assert "proposal" in response.json()["fields"]["0"]

    def test_track_of_other_candidate(self, candidate, put):
        foreign = CandidateTrackFactory.create()

        response = put(
            candidate, {"fields": [{"field": "track_title", "track": foreign.pk, "value": "X"}]}
        )

        assert response.json() == {"fields": {"0": {"track": ["У кандидата нет такого трека."]}}}

    def test_error_path_points_to_item(self, candidate, put):
        response = put(
            candidate,
            {
                "fields": [
                    {"field": "album", "value": "Risk"},
                    {"field": "album", "value": "Risk Live"},
                ]
            },
        )

        assert response.json() == {"fields": {"1": {"field": ["Это поле уже есть в наборе."]}}}

    @pytest.mark.parametrize(
        ("item", "error_key"),
        [
            ({"field": "track_title", "value": "X"}, "track"),
            ({"field": "album", "track": 1, "value": "X"}, "track"),
            ({"field": "album"}, "non_field_errors"),
            ({"field": "album", "value": "X", "as_is": True}, "non_field_errors"),
            ({"field": "year", "value": "19x9"}, "value"),
            ({"field": "year", "value": "999"}, "value"),
            ({"field": "country", "value": "Japan"}, "value"),
            ({"field": "country", "value": "ЯП"}, "value"),
            ({"field": "label", "value": "x" * 256}, "value"),
            ({"field": "album", "value": "   "}, "value"),
        ],
    )
    def test_bad_item(self, candidate, put, item, error_key):
        response = put(candidate, {"fields": [item]})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert error_key in response.json()["fields"]["0"]

    def test_nothing_saved_on_error(self, candidate, put):
        folder = variant(candidate, "Мельница", source=ProposalSource.FOLDER)

        put(
            candidate,
            {
                "fields": [
                    {"field": "artist", "proposal": folder.pk},
                    {"field": "year", "value": "999"},
                ]
            },
        )

        assert selected(candidate, ProposalField.ARTIST) is None
        assert not edits().exists()


class TestArtist:
    def test_existing(self, candidate, put):
        artist = ArtistFactory.create(name="The Beatles")

        response = put(candidate, {"artist": {"id": artist.pk}})

        assert response.status_code == status.HTTP_200_OK
        candidate.refresh_from_db()
        assert candidate.chosen_artist == artist
        assert response.json()["chosen_artist"]["name"] == "The Beatles"
        assert edits().get().message == "Исполнитель: не выбран → «The Beatles»."

    def test_same_artist_twice_writes_journal_once(self, candidate, put):
        artist = ArtistFactory.create()

        put(candidate, {"artist": {"id": artist.pk}})
        put(candidate, {"artist": {"id": artist.pk}})

        assert edits().count() == 1

    def test_artist_in_trash(self, candidate, put):
        artist = ArtistFactory.create(deleted_at=timezone.now())

        response = put(candidate, {"artist": {"id": artist.pk}})

        assert response.json() == {"artist": {"id": ["Такого исполнителя в словаре нет."]}}

    def test_new_replaces_existing(self, candidate, put):
        candidate.chosen_artist = ArtistFactory.create(name="Хелависа")
        candidate.save()

        put(candidate, {"artist": {"name": "Мельница"}})

        candidate.refresh_from_db()
        assert candidate.chosen_artist is None
        assert (candidate.new_artist_name, candidate.new_artist_disambiguation) == ("Мельница", "")
        assert edits().get().message == "Исполнитель: «Хелависа» → новый «Мельница»."

    def test_new_namesake_needs_disambiguation(self, candidate, put):
        ArtistFactory.create(name="Beck", disambiguation="американский музыкант")

        response = put(candidate, {"artist": {"name": "BECK"}})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        message = response.json()["artist"]["disambiguation"][0]
        assert "«Beck (американский музыкант)»" in message

    def test_new_namesake_found_by_alias(self, candidate, put):
        ArtistAliasFactory.create(artist=ArtistFactory.create(name="The Beatles"), name="Битлз")

        response = put(candidate, {"artist": {"name": "битлз"}})

        assert "disambiguation" in response.json()["artist"]

    def test_new_namesake_with_disambiguation(self, candidate, put):
        ArtistFactory.create(name="Beck", disambiguation="американский музыкант")

        put(candidate, {"artist": {"name": "Beck", "disambiguation": "японская манга"}})

        candidate.refresh_from_db()
        assert candidate.new_artist_disambiguation == "японская манга"
        assert edits().get().message == "Исполнитель: не выбран → новый «Beck (японская манга)»."

    def test_same_name_and_disambiguation_even_in_trash(self, candidate, put):
        ArtistFactory.create(name="Beck", disambiguation="манга", deleted_at=timezone.now())

        response = put(candidate, {"artist": {"name": "beck", "disambiguation": "манга"}})

        assert response.json() == {
            "artist": {"disambiguation": ["Исполнитель с таким именем и уточнением уже есть."]}
        }

    @pytest.mark.parametrize(
        "artist",
        [{}, {"id": 1, "name": "Beck"}, {"id": 1, "disambiguation": "манга"}],
    )
    def test_bad_artist(self, candidate, put, artist):
        response = put(candidate, {"artist": artist})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "artist" in response.json()

    def test_null_clears_choice(self, candidate, put):
        candidate.new_artist_name = "Мельница"
        candidate.save()

        put(candidate, {"artist": None})

        candidate.refresh_from_db()
        assert candidate.new_artist_name == ""
        assert edits().get().message == "Исполнитель: новый «Мельница» → не выбран."


class TestDuplicate:
    @pytest.fixture
    def album(self):
        return AlbumFactory.create(title="Risk", edition="", quality="FLAC 16-44")

    @pytest.fixture
    def flac_track(self, candidate):
        # Качество сравнивается по файлам кандидата: FLAC 16-44.
        return CandidateTrackFactory.create(candidate=candidate)

    def image(self, candidate, audio_format):
        # Качество, записанное при разборе, — исходное: сравнивать нужно не его.
        Candidate.objects.filter(pk=candidate.pk).update(quality="APE 16-44")
        candidate.tracks.all().delete()
        for number in (1, 2):
            CandidateTrackFactory.create(
                candidate=candidate,
                path="Album/CDImage",
                format=audio_format,
                track_number=number,
            )

    def test_new_edition_other_quality(self, candidate, put, album, flac_track):
        album.quality = "FLAC 24-192"
        album.save()

        response = put(candidate, {"duplicate": {"decision": "new_edition", "album": album.pk}})

        assert response.status_code == status.HTTP_200_OK
        candidate.refresh_from_db()
        assert candidate.duplicate_decision == DuplicateDecision.NEW_EDITION
        assert candidate.duplicate_album == album
        assert "«Добавить отдельным изданием»" in edits().get().message

    def test_new_edition_same_edition_and_quality(self, candidate, put, album, flac_track):
        response = put(candidate, {"duplicate": {"decision": "new_edition", "album": album.pk}})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "decision" in response.json()["duplicate"]

    def test_new_edition_image_is_compared_as_flac(self, candidate, put, album):
        # Образ APE нарежется на FLAC той же частоты и разрядности: качество то же.
        self.image(candidate, AudioFormat.APE)

        response = put(candidate, {"duplicate": {"decision": "new_edition", "album": album.pk}})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "FLAC 16-44" in response.json()["duplicate"]["decision"][0]

    def test_new_edition_ape_files_keep_their_quality(self, candidate, put, album, flac_track):
        candidate.tracks.update(format=AudioFormat.APE)

        response = put(candidate, {"duplicate": {"decision": "new_edition", "album": album.pk}})

        assert response.status_code == status.HTTP_200_OK

    def test_new_edition_with_edition_from_file(self, candidate, put, album, flac_track):
        # Ничего не отмечено — издание такое, как в файле, и оно не совпадает с коллекцией.
        variant(candidate, "Japan", field=ProposalField.EDITION, current_value="Japan")

        response = put(candidate, {"duplicate": {"decision": "new_edition", "album": album.pk}})

        assert response.status_code == status.HTTP_200_OK

    def test_new_edition_as_is_in_set_takes_file_value(self, candidate, put, album, flac_track):
        variant(
            candidate,
            "Japan",
            field=ProposalField.EDITION,
            current_value="Japan",
            is_selected=True,
        )
        album.edition = "Japan"
        album.save()

        response = put(
            candidate,
            {
                "fields": [{"field": "edition", "as_is": True}],
                "duplicate": {"decision": "new_edition", "album": album.pk},
            },
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_new_edition_with_own_edition_in_same_set(self, candidate, put, album, flac_track):
        response = put(
            candidate,
            {
                "fields": [{"field": "edition", "value": "Japan, TOCP-65272"}],
                "duplicate": {"decision": "new_edition", "album": album.pk},
            },
        )

        assert response.status_code == status.HTTP_200_OK

    def test_new_edition_with_selected_variant(self, candidate, put, album, flac_track):
        variant(candidate, "Japan", field=ProposalField.EDITION, is_selected=True)

        response = put(candidate, {"duplicate": {"decision": "new_edition", "album": album.pk}})

        assert response.status_code == status.HTTP_200_OK

    @pytest.mark.parametrize("way", ["proposal", "as_is"])
    def test_new_edition_with_edition_chosen_in_set(self, candidate, put, album, flac_track, way):
        japan = variant(candidate, "Japan", field=ProposalField.EDITION)
        item = {"field": "edition", "proposal": japan.pk} if way == "proposal" else None
        item = item or {"field": "edition", "as_is": True}

        response = put(
            candidate,
            {"fields": [item], "duplicate": {"decision": "new_edition", "album": album.pk}},
        )

        expected = status.HTTP_200_OK if way == "proposal" else status.HTTP_400_BAD_REQUEST
        assert response.status_code == expected

    def test_replace_needs_deletion_right(self, candidate, put, album):
        response = put(candidate, {"duplicate": {"decision": "replace", "album": album.pk}})

        assert response.status_code == status.HTTP_403_FORBIDDEN
        candidate.refresh_from_db()
        assert candidate.duplicate_decision == ""

    def test_replace_with_deletion_right(self, make_user, client_for, album):
        user = make_user(Role.INTAKE, Role.DELETION)
        candidate = CandidateFactory.create(status=CandidateStatus.IN_PROGRESS, taken_by=user)

        response = client_for(user).put(
            f"/api/v1/candidates/{candidate.pk}/selection/",
            {"duplicate": {"decision": "replace", "album": album.pk}},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK

    def test_extend_with_missing_disc(self, candidate, put, album):
        TrackFactory.create(album=album, disc_number=1)
        CandidateTrackFactory.create(candidate=candidate, disc_number=2)

        response = put(candidate, {"duplicate": {"decision": "extend", "album": album.pk}})

        assert response.status_code == status.HTTP_200_OK

    def test_extend_with_existing_disc(self, candidate, put, album):
        TrackFactory.create(album=album, disc_number=1)
        TrackFactory.create(album=album, disc_number=2)
        CandidateTrackFactory.create(candidate=candidate, disc_number=2)

        response = put(candidate, {"duplicate": {"decision": "extend", "album": album.pk}})

        assert "Диски 2 уже есть" in response.json()["duplicate"]["decision"][0]

    def test_same_decision_twice_writes_journal_once(self, candidate, put, album):
        album.quality = "FLAC 24-192"
        album.save()
        data = {
            "fields": [{"field": "album", "value": "Risk"}],
            "duplicate": {"decision": "new_edition", "album": album.pk},
        }

        put(candidate, data)
        put(candidate, data)

        assert edits().count() == 2

    def test_reject_keeps_found_album(self, candidate, put, album):
        candidate.duplicate_album = album
        candidate.save()

        put(candidate, {"duplicate": {"decision": "reject"}})

        candidate.refresh_from_db()
        assert candidate.duplicate_decision == DuplicateDecision.REJECT
        assert candidate.duplicate_album == album

    def test_album_in_trash(self, candidate, put):
        trashed = AlbumFactory.create(deleted_at=timezone.now())

        response = put(candidate, {"duplicate": {"decision": "extend", "album": trashed.pk}})

        assert response.json() == {"duplicate": {"album": ["Такого альбома в коллекции нет."]}}

    def test_album_required(self, candidate, put):
        response = put(candidate, {"duplicate": {"decision": "replace"}})

        assert response.json() == {"duplicate": {"album": ["Укажите альбом коллекции."]}}

    def test_null_clears_decision(self, candidate, put, album):
        candidate.duplicate_decision = DuplicateDecision.REJECT
        candidate.save()

        put(candidate, {"duplicate": None})

        candidate.refresh_from_db()
        assert candidate.duplicate_decision == ""
        assert edits().get().message == "Похожий альбом: «Отклонить» → решения нет."


class TestCover:
    @pytest.fixture
    def folder(self, candidate):
        return CandidateCoverFactory.create(
            candidate=candidate, path="Album/cover.jpg", is_selected=True
        )

    @pytest.fixture
    def archive(self, candidate):
        return CandidateCoverFactory.create(
            candidate=candidate,
            source=CoverSource.COVERARTARCHIVE,
            path="",
            url="https://coverartarchive.org/release/x/1-1200.jpg",
            preview_url="https://coverartarchive.org/release/x/1-500.jpg",
        )

    @pytest.fixture
    def embedded(self, candidate):
        return CandidateCoverFactory.create(
            candidate=candidate, source=CoverSource.EMBEDDED, path="Album/01 - Track.flac"
        )

    def test_choose_variant(self, candidate, put, folder, archive):
        response = put(candidate, {"cover": archive.pk})

        assert response.status_code == status.HTTP_200_OK
        folder.refresh_from_db()
        archive.refresh_from_db()
        assert (folder.is_selected, archive.is_selected) == (False, True)
        candidate.refresh_from_db()
        assert candidate.cover_choice == "coverartarchive"
        cards = {cover["id"]: cover for cover in response.json()["covers"]}
        assert cards[archive.pk]["is_selected"]
        assert not cards[folder.pk]["is_selected"]
        entry = edits().get()
        assert entry.message == "Обложка: из папки «cover.jpg» → Cover Art Archive."
        assert entry.details == {
            "field": "cover",
            "before": "из папки «cover.jpg»",
            "after": "Cover Art Archive",
        }

    def test_choose_embedded(self, candidate, put, embedded):
        put(candidate, {"cover": embedded.pk})

        candidate.refresh_from_db()
        assert candidate.cover_choice == f"embedded:{embedded.path}"
        assert edits().get().message == "Обложка: без обложки → из тегов «01 - Track.flac»."

    def test_null_means_no_cover(self, candidate, put, folder):
        response = put(candidate, {"cover": None})

        assert response.status_code == status.HTTP_200_OK
        folder.refresh_from_db()
        assert not folder.is_selected
        candidate.refresh_from_db()
        assert candidate.cover_choice == NO_COVER
        assert edits().get().message == "Обложка: из папки «cover.jpg» → без обложки."

    def test_same_choice_twice_writes_journal_once(self, candidate, put, folder, archive):
        put(candidate, {"cover": archive.pk})
        put(candidate, {"cover": archive.pk})

        assert edits().count() == 1

    def test_confirming_marked_cover_remembers_it(self, candidate, put, folder):
        # Обложку отметил разбор. Человек с ней согласился — повторный разбор её не меняет.
        response = put(candidate, {"cover": folder.pk})

        assert response.status_code == status.HTTP_200_OK
        candidate.refresh_from_db()
        assert candidate.cover_choice == f"folder:{folder.path}"
        assert not edits().exists()

    def test_absent_item_leaves_choice(self, candidate, put, folder, archive):
        put(candidate, {"cover": archive.pk})

        put(candidate, {"fields": []})

        archive.refresh_from_db()
        assert archive.is_selected
        candidate.refresh_from_db()
        assert candidate.cover_choice == "coverartarchive"
        assert edits().count() == 1

    def test_cover_of_other_candidate(self, candidate, put, folder):
        foreign = CandidateCoverFactory.create()

        response = put(candidate, {"cover": foreign.pk})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json() == {"cover": ["У кандидата нет такой обложки."]}
        folder.refresh_from_db()
        assert folder.is_selected
        assert not edits().exists()

    def test_not_a_number(self, candidate, put):
        response = put(candidate, {"cover": "cover.jpg"})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "cover" in response.json()

    def test_candidate_without_covers(self, candidate, put):
        assert put(candidate, {"fields": []}).json()["covers"] == []


class TestAccess:
    def test_not_in_progress(self, put, anna):
        candidate = CandidateFactory.create(status=CandidateStatus.READY)

        response = put(candidate, {"fields": []})

        assert response.status_code == status.HTTP_409_CONFLICT
        assert "Сначала возьмите его в работу" in response.json()["detail"]

    def test_someone_elses_candidate(self, candidate, put, make_user):
        boris = make_user(Role.INTAKE, username="boris")

        response = put(candidate, {"fields": [{"field": "album", "value": "X"}]}, user=boris)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.json() == {
            "detail": "Кандидат в работе у anna — править его может только тот, кто взял."
        }

    def test_listener(self, candidate, put, make_user):
        response = put(candidate, {"fields": []}, user=make_user(Role.LISTENER))

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_unknown_candidate(self, anna, client_for):
        response = client_for(anna).put("/api/v1/candidates/999999/selection/", {}, format="json")

        assert response.status_code == status.HTTP_404_NOT_FOUND


class TestSaveSelection:
    def test_rechecks_status_under_lock(self, candidate, anna):
        # Кандидата успели вернуть в очередь между проверкой набора и записью.
        stale = type(candidate).objects.get(pk=candidate.pk)
        candidate.status = CandidateStatus.READY
        candidate.taken_by = None
        candidate.save()

        with pytest.raises(workflow.WrongStatusError):
            save_selection(stale, anna, Selection([FieldChoice(ProposalField.ALBUM, value="X")]))

    def test_no_permission(self, candidate, make_user):
        listener = make_user(Role.LISTENER)

        with pytest.raises(workflow.NotAllowedError):
            save_selection(candidate, listener, Selection())

    def test_empty_selection_changes_nothing(self, candidate, anna):
        assert save_selection(candidate, anna, Selection()) == []
