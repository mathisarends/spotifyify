import httpx2
import pytest

from spotifyify import Artist, SearchType, SpotifyClient, SpotifyResponseError
from tests.conftest import artist, paging, track


@pytest.mark.asyncio
async def test_multiple_kinds_keep_typed_results_alongside_the_best_match():
    def respond(request):
        assert request.url.path == "/v1/search"
        assert dict(request.url.params) == {
            "q": "needle",
            "type": "track,artist",
            "limit": "5",
            "offset": "1",
            "best_match": "true",
            "market": "DE",
            "include_external": "audio",
        }
        return httpx2.Response(
            200,
            json={
                "tracks": paging(items=[track(id="t")]),
                "artists": paging(items=[artist()]),
                "best_match": {"items": [artist(id="a")]},
            },
        )

    async with (
        SpotifyClient(transport=httpx2.MockTransport(respond)) as client,
        client.request_context(access_token="mock"),
    ):
        result = await client.search(
            "needle",
            types=[SearchType.TRACK, "artist", "track"],
            market="de",
            limit=5,
            offset=1,
            best_match=True,
            include_external="audio",
        )
    assert result.tracks.items[0].id == "t"
    assert isinstance(result.best_match.items[0], Artist)
    assert result.model_dump(mode="json")["best_match"]["items"][0]["id"] == "a"
    assert result.albums is None


@pytest.mark.asyncio
async def test_search_iterator_shortens_the_last_page_and_stops_at_the_window():
    seen = []

    def respond(request):
        args = request.url.params
        seen.append((args["offset"], args["limit"]))
        offset = int(args["offset"])
        return httpx2.Response(
            200,
            json={
                "tracks": paging(
                    items=[track(id=str(offset))],
                    next=f"https://api.spotify.com/v1/search?offset={offset + 10}",
                )
            },
        )

    async with (
        SpotifyClient(transport=httpx2.MockTransport(respond)) as client,
        client.request_context(access_token="mock"),
    ):
        ids = [
            item.id async for item in client.tracks.iter_search("needle", offset=985)
        ]
    assert seen == [("985", "10"), ("995", "5")]
    assert ids == ["985", "995"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "types", ["", "unknown", "track,,artist", pytest.param([], id="empty")]
)
async def test_rejects_invalid_search_types_before_authorization(types):
    async with SpotifyClient() as client:
        with pytest.raises(ValueError):
            await client.search("title", types=types)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "items",
    [
        pytest.param([track(), track()], id="too-many"),
        pytest.param([{"type": "future"}], id="unknown"),
    ],
)
async def test_malformed_best_match_is_a_response_error(items):
    def respond(request):
        return httpx2.Response(
            200, json={"tracks": paging(), "best_match": {"items": items}}
        )

    async with (
        SpotifyClient(transport=httpx2.MockTransport(respond)) as client,
        client.request_context(access_token="mock"),
    ):
        with pytest.raises(SpotifyResponseError, match="best_match"):
            await client.search("title", best_match=True)
