from unittest.mock import AsyncMock

import httpx2
import pytest

from spotifyify import (
    AccessTokenProvider,
    SpotifyClient,
    SpotifyResponseError,
)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "operation",
    [
        lambda client: client.player.devices(),
        lambda client: client.users.following(),
        lambda client: client.playlists.cover_image("p"),
        lambda client: client.users.me(),
    ],
)
async def test_empty_or_wrong_shaped_success_responses_do_not_become_empty_results(
    operation,
):
    async with (
        SpotifyClient(
            transport=httpx2.MockTransport(lambda request: httpx2.Response(200))
        ) as spotify,
        spotify.session(access_token="external"),
    ):
        with pytest.raises(SpotifyResponseError):
            await operation(spotify)


@pytest.mark.asyncio
async def test_injected_provider_does_not_load_unrelated_environment_credentials(
    monkeypatch,
):
    monkeypatch.setenv("SPOTIFY_TOKEN_EXPIRES_AT", "not-a-timestamp")
    provider = AsyncMock(spec=AccessTokenProvider)
    provider.get_access_token.return_value = "injected-token"
    seen = []

    def respond(request):
        seen.append(request.headers["Authorization"])
        return httpx2.Response(200, json={"id": "me", "type": "user"})

    async with SpotifyClient(
        token_provider=provider, transport=httpx2.MockTransport(respond)
    ) as spotify:
        user = await spotify.users.me()
    assert user.id == "me"
    assert seen == ["Bearer injected-token"]


@pytest.mark.asyncio
async def test_complete_pages_require_an_item_collection():
    payload = {
        "href": "https://api.spotify.com/v1/me/tracks",
        "limit": 20,
        "offset": 0,
        "total": 0,
    }
    async with (
        SpotifyClient(
            transport=httpx2.MockTransport(
                lambda request: httpx2.Response(200, json=payload)
            )
        ) as spotify,
        spotify.session(access_token="external"),
    ):
        with pytest.raises(SpotifyResponseError, match="items"):
            await spotify.library.saved_tracks()
