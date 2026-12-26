import json

import httpx2
import pytest

from spotifyify import PlaylistDetailsProjection, SpotifyClient
from spotifyify.namespaces import Playlists
from tests.conftest import paging


@pytest.mark.asyncio
async def test_published_playlists_constructors_and_low_level_keyword_use_the_same_http_client():
    seen = []

    def respond(request):
        seen.append(request.url.path)
        return httpx2.Response(200, json={"name": "test"})

    async with (
        SpotifyClient(transport=httpx2.MockTransport(respond)) as spotify,
        spotify.session(access_token="x"),
    ):
        via_client = Playlists(client=spotify)
        positional = Playlists(spotify)
        via_http = Playlists(http=spotify.http)
        await via_client.get("a")
        await positional.get("b")
        await via_http.get("c")
    assert seen == ["/v1/playlists/a", "/v1/playlists/b", "/v1/playlists/c"]


@pytest.mark.asyncio
async def test_projected_playlist_details_include_partial_owner_and_item_fields():
    seen = []

    def respond(request):
        seen.append(dict(request.url.params))
        return httpx2.Response(
            200,
            json={
                "name": "selected",
                "owner": {"display_name": "owner"},
                "items": {"items": [{"item": {"uri": "spotify:track:song"}}]},
            },
        )

    fields = "name,owner(display_name),items(items(item(uri)))"
    async with (
        SpotifyClient(transport=httpx2.MockTransport(respond)) as spotify,
        spotify.session(access_token="x"),
    ):
        result = await spotify.playlists.get(
            "p", fields=fields, market="de", additional_types=["track", "episode"]
        )
    assert isinstance(result, PlaylistDetailsProjection)
    assert result.name == "selected"
    assert result.owner == {"display_name": "owner"}
    assert result.items.items[0].item == {"uri": "spotify:track:song"}
    assert seen == [
        {"fields": fields, "market": "DE", "additional_types": "track,episode"}
    ]


@pytest.mark.asyncio
async def test_iter_items_reuses_a_one_shot_additional_types_iterable():
    params = []

    def respond(request):
        params.append(dict(request.url.params))
        next_url = (
            "https://api.spotify.com/v1/playlists/p/items?offset=100"
            if len(params) == 1
            else None
        )
        return httpx2.Response(
            200, json=paging(next=next_url, limit=100, items=[{"item": None}])
        )

    async with (
        SpotifyClient(transport=httpx2.MockTransport(respond)) as spotify,
        spotify.session(access_token="x"),
    ):
        results = [
            item
            async for item in spotify.playlists.iter_items(
                "p", limit=100, additional_types=iter(["track", "episode"])
            )
        ]
    assert len(results) == 2
    assert [query["additional_types"] for query in params] == [
        "track,episode",
        "track,episode",
    ]
    assert [query["offset"] for query in params] == ["0", "100"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kwargs",
    [{"fields": " "}, {"additional_types": ["album"]}, {"additional_types": []}],
    ids=["blank-fields", "unknown-type", "missing-types"],
)
async def test_playlist_filters_are_validated_before_the_request(kwargs):
    async with (
        SpotifyClient(
            transport=httpx2.MockTransport(
                lambda request: pytest.fail("unexpected request")
            )
        ) as spotify,
        spotify.session(access_token="x"),
    ):
        with pytest.raises(ValueError):
            await spotify.playlists.items("p", **kwargs)


@pytest.mark.asyncio
async def test_snapshot_is_opaque_and_can_contain_base64_symbols():
    payloads = []

    def respond(request):
        payloads.append(json.loads(request.content))
        return httpx2.Response(200, json={"snapshot_id": "new"})

    async with (
        SpotifyClient(transport=httpx2.MockTransport(respond)) as spotify,
        spotify.session(access_token="x"),
    ):
        await spotify.playlists.remove("p", ["spotify:track:t"], snapshot_id="a+/b==")
        await spotify.playlists.reorder(
            "p", range_start=1, insert_before=3, snapshot_id="a+/c=="
        )
    assert [payload["snapshot_id"] for payload in payloads] == ["a+/b==", "a+/c=="]
