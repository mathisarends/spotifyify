import asyncio
from contextlib import AsyncExitStack
from unittest.mock import AsyncMock
from urllib.parse import parse_qs

import httpx2
import pytest

from spotifyify import (
    RefreshingTokenProvider,
    RequestEventKind,
    SpotifyAPIError,
    SpotifyAuthError,
    SpotifyClient,
    SpotifyCredentials,
)
from spotifyify.cache_handler import MemoryCacheHandler
from spotifyify.oauth2 import SpotifyOAuth


def credentials(**kwargs):
    return SpotifyCredentials(
        _env_file=None, client_id="client", client_secret="secret", **kwargs
    )


@pytest.mark.asyncio
async def test_concurrent_rejections_of_a_valid_user_token_share_one_refresh():
    cache = MemoryCacheHandler(
        {
            "access_token": "original",
            "scope": "user-library-read",
            "refresh_token": "refresh",
            "expires_at": 4102444800,
        }
    )
    refreshes = []
    calls = []
    barrier = asyncio.Barrier(4)
    events = []

    def authorize(request):
        refreshes.append(parse_qs(request.content.decode()))
        return httpx2.Response(
            200, json={"access_token": "renewed", "expires_in": 3600}
        )

    async def respond(request):
        token = request.headers["Authorization"]
        calls.append(token)
        if token == "Bearer original":
            await barrier.wait()
            return httpx2.Response(401)
        return httpx2.Response(200, json={"ok": True})

    oauth = SpotifyOAuth(
        credentials(), cache, transport=httpx2.MockTransport(authorize)
    )
    async with asyncio.timeout(5), AsyncExitStack() as stack:
        stack.push_async_callback(oauth.close)
        async with (
            SpotifyClient(
                scopes=["user-library-read"],
                token_provider=oauth,
                transport=httpx2.MockTransport(respond),
            ) as spotify,
            spotify.session(on_event=events.append),
        ):
            results = await asyncio.gather(*(spotify.http.get("/me") for _ in range(4)))
    assert results == [{"ok": True}] * 4
    assert calls.count("Bearer original") == calls.count("Bearer renewed") == 4
    assert refreshes == [
        {"grant_type": ["refresh_token"], "refresh_token": ["refresh"]}
    ]
    assert [event.kind for event in events] == [RequestEventKind.TOKEN_REFRESHED] * 4
    cached = cache.get_cached_token()
    assert cached["refresh_token"] == "refresh"
    assert cached["access_token"] == "renewed"
    assert cached["scope"] == "user-library-read"


@pytest.mark.asyncio
async def test_app_token_is_replaced_once_and_a_second_rejection_is_final():
    grants = []
    sent = []

    def authorize(request):
        grants.append(parse_qs(request.content.decode()))
        return httpx2.Response(
            200, json={"access_token": f"app-{len(grants)}", "expires_in": 3600}
        )

    def respond(request):
        sent.append(request.headers["Authorization"])
        return httpx2.Response(401)

    oauth = SpotifyOAuth(credentials(), transport=httpx2.MockTransport(authorize))
    async with AsyncExitStack() as stack:
        stack.push_async_callback(oauth.close)
        async with SpotifyClient(
            token_provider=oauth, transport=httpx2.MockTransport(respond)
        ) as spotify:
            with pytest.raises(SpotifyAPIError) as failed:
                await spotify.tracks.get("one")
    assert failed.value.status_code == 401
    assert sent == ["Bearer app-1", "Bearer app-2"]
    assert grants == [{"grant_type": ["client_credentials"]}] * 2


@pytest.mark.asyncio
async def test_rejected_unrefreshable_user_token_does_not_change_identity():
    calls = []

    def respond(request):
        calls.append(request.headers["Authorization"])
        return httpx2.Response(401)

    oauth = SpotifyOAuth(
        credentials(access_token="manual"), transport=httpx2.MockTransport(respond)
    )
    async with AsyncExitStack() as stack:
        stack.push_async_callback(oauth.close)
        async with SpotifyClient(
            token_provider=oauth, transport=httpx2.MockTransport(respond)
        ) as spotify:
            with pytest.raises(SpotifyAPIError) as failed:
                await spotify.tracks.get("one")
    assert failed.value.status_code == 401
    assert calls == ["Bearer manual"]


@pytest.mark.asyncio
async def test_external_context_token_and_header_do_not_trigger_managed_refresh():
    provider = AsyncMock(spec=RefreshingTokenProvider)
    calls = []

    def respond(request):
        calls.append(request.headers.get_list("Authorization"))
        return httpx2.Response(401)

    async with SpotifyClient(
        token_provider=provider, transport=httpx2.MockTransport(respond)
    ) as spotify:
        async with spotify.request_context(access_token="external"):
            with pytest.raises(SpotifyAPIError):
                await spotify.http.get("/me")
        with pytest.raises(SpotifyAPIError):
            await spotify.http.get("/me", headers={"authorization": "Bearer explicit"})
    provider.get_access_token.assert_not_awaited()
    provider.refresh_access_token.assert_not_awaited()
    assert calls == [["Bearer external"], ["Bearer explicit"]]


@pytest.mark.asyncio
async def test_forbidden_response_does_not_attempt_a_refresh():
    provider = AsyncMock(spec=RefreshingTokenProvider)
    provider.get_access_token.return_value = "test"
    async with SpotifyClient(
        token_provider=provider,
        transport=httpx2.MockTransport(lambda request: httpx2.Response(403)),
    ) as spotify:
        with pytest.raises(SpotifyAPIError) as failed:
            await spotify.http.get("/me")
    assert failed.value.status_code == 403
    provider.refresh_access_token.assert_not_awaited()


@pytest.mark.asyncio
async def test_revoked_refresh_propagates_the_auth_error_and_invalidates_the_cache():
    cache = MemoryCacheHandler({"access_token": "old", "refresh_token": "revoked"})
    oauth = SpotifyOAuth(
        credentials(),
        cache,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(400, json={"error": "invalid_grant"})
        ),
    )
    async with AsyncExitStack() as stack:
        stack.push_async_callback(oauth.close)
        async with SpotifyClient(
            token_provider=oauth,
            transport=httpx2.MockTransport(lambda request: httpx2.Response(401)),
        ) as spotify:
            with pytest.raises(SpotifyAuthError) as failed:
                await spotify.http.get("/me")
    assert failed.value.code == "invalid_grant"
    assert cache.get_cached_token() is None
