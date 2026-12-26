import httpx2
import pytest

from spotifyify import CurrentlyPlaying, SpotifyClient
from tests.conftest import cursor_paging, track


@pytest.mark.asyncio
async def test_currently_playing_and_empty_state():
    seen = []

    def respond(request):
        assert request.url.path == "/v1/me/player/currently-playing"
        seen.append(dict(request.url.params))
        if len(seen) == 1:
            return httpx2.Response(
                200, json={"item": track(id="t"), "is_playing": True}
            )
        return httpx2.Response(204)

    async with (
        SpotifyClient(transport=httpx2.MockTransport(respond)) as client,
        client.request_context(access_token="mock"),
    ):
        state = await client.player.currently_playing(
            market="de", additional_types=["track", "episode"]
        )
        idle = await client.player.currently_playing()
    assert isinstance(state, CurrentlyPlaying)
    assert state.item.id == "t"
    assert idle is None
    assert seen == [{"market": "DE", "additional_types": "track,episode"}, {}]


@pytest.mark.asyncio
async def test_history_retains_market_across_cursors():
    seen = []

    def respond(request):
        seen.append(dict(request.url.params))
        next_url = (
            "https://api.spotify.com/v1/me/player/recently-played?before=10"
            if len(seen) == 1
            else None
        )
        return httpx2.Response(
            200, json=cursor_paging(items=[{"track": track()}], next=next_url)
        )

    async with (
        SpotifyClient(transport=httpx2.MockTransport(respond)) as client,
        client.request_context(access_token="mock"),
    ):
        items = [
            item
            async for item in client.player.iter_recently_played(market="gb", after=1)
        ]
    assert len(items) == 2
    assert seen == [
        {"market": "GB", "limit": "50", "after": "1"},
        {"market": "GB", "limit": "50", "before": "10"},
    ]
