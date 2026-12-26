import asyncio
import json

import httpx2
import pytest

from spotifyify import SpotifyClient, SpotifyUnsupportedOperation
from tests.conftest import paging


@pytest.mark.asyncio
async def test_development_routes_and_uri_batches():
    requests = []

    def respond(request):
        requests.append(request)
        if request.url.path.endswith("/contains"):
            return httpx2.Response(
                200, json=[True] * len(request.url.params["uris"].split(","))
            )
        if request.method == "GET":
            return httpx2.Response(200, json=paging())
        return (
            httpx2.Response(200, json={"id": "playlist"})
            if request.method == "POST"
            else httpx2.Response(204)
        )

    async with (
        SpotifyClient(transport=httpx2.MockTransport(respond)) as spotify,
        spotify.session(access_token="external"),
    ):
        created = await spotify.playlists.create("Mix")
        assert created.id == "playlist"
        await spotify.playlists.items("playlist")
        await spotify.library.save_tracks([f"t{i}" for i in range(85)])
        assert await spotify.library.check_tracks(["t0", "t1"]) == [True, True]
        await spotify.users.follow("artist", ["artist"])
        with pytest.raises(SpotifyUnsupportedOperation):
            await spotify.users.get("other")
        with pytest.raises(SpotifyUnsupportedOperation):
            await spotify.albums.new_releases()
    assert requests[0].url.path == "/v1/me/playlists"
    assert json.loads(requests[0].content)["name"] == "Mix"
    assert requests[1].url.path == "/v1/playlists/playlist/items"
    writes = [request for request in requests if request.method == "PUT"]
    assert [len(request.url.params["uris"].split(",")) for request in writes] == [
        40,
        40,
        5,
        1,
    ]
    assert writes[-1].url.params["uris"] == "spotify:artist:artist"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["development", "personal"])
async def test_personal_batches_deduplicate_before_dispatch_and_preserve_positions(
    mode,
):
    active = maximum = 0
    sizes = []

    async def respond(request):
        nonlocal active, maximum
        assert request.url.path == "/v1/tracks"
        assert request.url.params["market"] == "DE"
        ids = request.url.params["ids"].split(",")
        sizes.append(len(ids))
        active += 1
        maximum = max(maximum, active)
        await asyncio.sleep(0)
        active -= 1
        return httpx2.Response(
            200,
            json={
                "tracks": [
                    None
                    if i == "missing"
                    else {"type": "track", "id": "relinked" if i == "original" else i}
                    for i in ids
                ]
            },
        )

    ids = (
        ["original", "missing"] + [str(i) for i in range(201)] + ["missing", "original"]
    )
    async with (
        SpotifyClient(
            api_mode=mode, transport=httpx2.MockTransport(respond), concurrency=2
        ) as spotify,
        spotify.session(access_token="external"),
    ):
        results = await spotify.tracks.get_many(ids, market="de")
        assert await spotify.tracks.get_many([]) == []
    assert [item.id if item else None for item in results] == [
        "relinked",
        None,
        *[str(i) for i in range(201)],
        None,
        "relinked",
    ]
    assert sizes == [100, 100, 3]
    assert maximum == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["extended", "business"])
async def test_extended_mode_batches_at_the_endpoint_limit(mode):
    sizes = []

    def respond(request):
        ids = request.url.params["ids"].split(",")
        sizes.append(len(ids))
        return httpx2.Response(
            200,
            json={
                "tracks": [
                    {"type": "track", "id": item_id} if item_id != "missing" else None
                    for item_id in ids
                ]
            },
        )

    ids = [str(index) for index in range(104)] + ["missing"]
    async with (
        SpotifyClient(
            api_mode=mode, transport=httpx2.MockTransport(respond)
        ) as spotify,
        spotify.session(access_token="external"),
    ):
        result = await spotify.tracks.get_many(ids)
    assert sizes == [50, 50, 5]
    assert len(result) == 105 and result[-1] is None


@pytest.mark.asyncio
async def test_development_search_limit_and_accidental_single_string_fail_before_http():
    def unexpected(request):
        pytest.fail("Invalid input must not send a request")

    async with SpotifyClient(transport=httpx2.MockTransport(unexpected)) as spotify:
        with pytest.raises(ValueError, match=r"1\.\.10"):
            await spotify.tracks.search("query", limit=11)
        with pytest.raises(ValueError, match="collection"):
            await spotify.tracks.get_many("one")
