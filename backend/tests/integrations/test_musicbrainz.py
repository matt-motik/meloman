import httpx
import pytest
from django.core.cache import cache

from apps.integrations import musicbrainz as mb
from tests.conftest import musicbrainz_json

JP_RISK = "1d78017f-eeca-45ab-9bf2-681b67dfd464"


def queries(route) -> list[str]:
    return [call.request.url.params["query"] for call in route.calls]


class TestSearch:
    def test_catalog_number_first_then_title(self, musicbrainz):
        route = musicbrainz.get("release/").mock(
            side_effect=[
                httpx.Response(200, json=musicbrainz_json("search_catno_tocp_65272")),
                httpx.Response(200, json=musicbrainz_json("search_risk")),
            ]
        )

        releases = mb.search_releases("Megadeth", "Risk", catalog_number="TOCP-65272")

        assert queries(route) == [
            'catno:"TOCP-65272"',
            'release:"Risk" AND artist:"Megadeth"',
        ]
        assert releases[0].id == JP_RISK
        assert len(releases) == 6

    def test_release_fields(self, musicbrainz):
        musicbrainz.get("release/").respond(json=musicbrainz_json("search_catno_tocp_65272"))

        [release] = mb.search_releases("", "", catalog_number="TOCP-65272")

        assert release == mb.Release(
            id=JP_RISK,
            title="Risk",
            artist="Megadeth",
            country="JP",
            date="1999-08-18",
            label="Capitol Records",
            catalog_number="TOCP-65272",
            track_count=13,
            disc_count=1,
            media="CD",
            release_group_id="49e5d092-0e76-3d60-a994-160a50bd2b7e",
            score=100,
        )

    def test_duplicates_merged(self, musicbrainz):
        musicbrainz.get("release/").respond(json=musicbrainz_json("search_risk"))

        releases = mb.search_releases("Megadeth", "Risk", catalog_number="7243-5-79878-20")

        assert len(releases) == len({r.id for r in releases}) == 5

    def test_quotes_escaped(self, musicbrainz):
        route = musicbrainz.get("release/").respond(json={"releases": []})

        mb.search_releases('Guns N" Roses', 'Use \\ "Your" Illusion')

        assert queries(route) == [
            'release:"Use \\\\ \\"Your\\" Illusion" AND artist:"Guns N\\" Roses"'
        ]

    def test_without_artist(self, musicbrainz):
        route = musicbrainz.get("release/").respond(json={"releases": []})

        assert mb.search_releases("", "Risk") == []
        assert queries(route) == ['release:"Risk"']

    def test_nothing_to_search(self, musicbrainz):
        route = musicbrainz.get("release/").respond(json={"releases": []})

        assert mb.search_releases("Megadeth", "") == []
        assert not route.called

    @pytest.mark.parametrize("number", ["none", "[none]", "None"])
    def test_none_is_not_a_catalog_number(self, musicbrainz, number):
        musicbrainz.get("release/").respond(
            json={
                "releases": [
                    {
                        "id": "a",
                        "title": "Trilogy",
                        "label-info": [
                            {"catalog-number": number, "label": {"name": "Ana Popovic Music"}}
                        ],
                    }
                ]
            }
        )

        [release] = mb.search_releases("", "Trilogy")

        assert (release.label, release.catalog_number) == ("Ana Popovic Music", "")

    def test_media_and_missing_fields(self, musicbrainz):
        musicbrainz.get("release/").respond(
            json={
                "releases": [
                    {
                        "id": "a",
                        "title": "Box",
                        "media": [{"format": "CD"}, {"format": "CD"}, {"format": "DVD-Video"}],
                    },
                    {"id": "b", "title": "Digital", "label-info": [{"catalog-number": None}]},
                ]
            }
        )

        box, digital = mb.search_releases("", "Box")

        assert (box.media, box.disc_count, box.artist, box.label) == ("2×CD+DVD-Video", 3, "", "")
        assert (digital.media, digital.catalog_number, digital.score) == ("", "", 0)

    def test_request_follows_service_rules(self, musicbrainz, settings):
        route = musicbrainz.get("release/").respond(json={"releases": []})

        mb.search_releases("Megadeth", "Risk")

        request = route.calls.last.request
        assert request.url.params["fmt"] == "json"
        assert request.url.params["limit"] == "10"
        user_agent = request.headers["User-Agent"]
        assert user_agent == f"Meloman/{settings.VERSION} ( {settings.MUSICBRAINZ_CONTACT} )"


class TestRelease:
    def test_details(self, musicbrainz):
        route = musicbrainz.get(f"release/{JP_RISK}").respond(
            json=musicbrainz_json("release_risk_jp")
        )

        details = mb.get_release(JP_RISK)

        assert "release-groups" in route.calls.last.request.url.params["inc"]
        assert details.title == "Risk"
        assert details.artist == "Megadeth"
        assert details.artist_id == "a9044915-8be3-4c7e-b11f-9e2d2ea0a91e"
        assert (details.date, details.first_release_date) == ("1999-08-18", "1999-08-18")
        assert (details.country, details.label, details.catalog_number) == (
            "JP",
            "Capitol Records",
            "TOCP-65272",
        )
        # Больше всего голосов у группы релиза — за heavy metal.
        assert details.genre == "heavy metal"
        assert len(details.tracks) == 13
        assert details.tracks[0] == mb.ReleaseTrack(1, 1, "Insomnia", 274266, "Megadeth")

    def test_genre_of_release_when_group_has_none(self, musicbrainz):
        data = musicbrainz_json("release_risk_jp")
        data["release-group"]["genres"] = []
        data["genres"] = [{"name": "rock", "count": 1}, {"name": "metal", "count": 3}]
        musicbrainz.get(f"release/{JP_RISK}").respond(json=data)

        assert mb.get_release(JP_RISK).genre == "metal"

    def test_minimal_release(self, musicbrainz):
        musicbrainz.get("release/x").respond(json={"id": "x", "title": "Demo"})

        details = mb.get_release("x")

        assert details == mb.ReleaseDetails(id="x", title="Demo")

    def test_not_found(self, musicbrainz):
        musicbrainz.get("release/x").respond(404)

        with pytest.raises(mb.MusicBrainzError, match="такого релиза нет"):
            mb.get_release("x")


class TestServiceRules:
    def test_disabled(self, musicbrainz, settings):
        settings.MUSICBRAINZ_ENABLED = False
        route = musicbrainz.get("release/").respond(json={"releases": []})

        with pytest.raises(mb.MusicBrainzError, match="выключен"):
            mb.search_releases("Megadeth", "Risk")
        assert not route.called

    def test_busy_server_retried(self, musicbrainz, mb_sleep):
        route = musicbrainz.get("release/").mock(
            side_effect=[
                httpx.Response(503),
                httpx.Response(503),
                httpx.Response(200, json={"releases": []}),
            ]
        )

        assert mb.search_releases("Megadeth", "Risk") == []
        assert route.call_count == 3
        pauses = [call.args[0] for call in mb_sleep.call_args_list if call.args[0] >= 1]
        assert pauses == [mb.RETRY_PAUSE, mb.RETRY_PAUSE * 2]

    def test_gives_up_after_retries(self, musicbrainz):
        route = musicbrainz.get("release/").respond(503)

        with pytest.raises(mb.MusicBrainzError, match="перегружен"):
            mb.search_releases("Megadeth", "Risk")
        assert route.call_count == mb.RETRIES + 1

    def test_network_error(self, musicbrainz):
        musicbrainz.get("release/").mock(side_effect=httpx.ConnectError("нет сети"))

        with pytest.raises(mb.MusicBrainzError, match="нет связи"):
            mb.search_releases("Megadeth", "Risk")

    def test_other_error_not_retried(self, musicbrainz):
        route = musicbrainz.get("release/").respond(500)

        with pytest.raises(mb.MusicBrainzError, match="ошибкой 500"):
            mb.search_releases("Megadeth", "Risk")
        assert route.call_count == 1

    def test_answer_cached(self, musicbrainz):
        route = musicbrainz.get(f"release/{JP_RISK}").respond(
            json=musicbrainz_json("release_risk_jp")
        )

        mb.get_release(JP_RISK)
        mb.get_release(JP_RISK)

        assert route.call_count == 1

    def test_one_request_per_second(self, musicbrainz, mb_sleep):
        musicbrainz.get("release/").respond(json={"releases": []})

        mb.search_releases("Megadeth", "Risk")
        mb.search_releases("Megadeth", "Youthanasia")

        # Второй запрос дождался, пока истечёт очередь первого.
        assert [call.args[0] for call in mb_sleep.call_args_list] == [mb.TURN_POLL]

    def test_queue_wait_has_limit(self, musicbrainz, mocker):
        cache.add(mb.TURN_KEY, True, timeout=60)
        mocker.patch.object(mb, "monotonic", side_effect=[0, mb.TURN_WAIT_LIMIT + 1])

        with pytest.raises(mb.MusicBrainzError, match="очередь"):
            mb.search_releases("Megadeth", "Risk")
