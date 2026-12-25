import asyncio
from unittest.mock import AsyncMock

import httpx2
import pytest
import pytest_asyncio

from spotifyify import SpotifyAuthError, SpotifyCredentials
from spotifyify.cache_handler import MemoryCacheHandler
from spotifyify.oauth2 import SpotifyifyOAuth

FAR_FUTURE = 4_102_444_800


def user_token(scope="user-library-read", **overrides):
    return {
        "access_token": "user-token",
        "refresh_token": "refresh-token",
        "expires_at": FAR_FUTURE,
        "scope": scope,
        **overrides,
    }


@pytest_asyncio.fixture
async def oauth():
    credentials = SpotifyCredentials(_env_file=None)
    provider = SpotifyifyOAuth(credentials, MemoryCacheHandler())
    yield provider
    await provider.close()


@pytest.mark.asyncio
async def test_repeated_scoped_requests_reuse_the_grant(oauth):
    oauth._save_token(user_token())
    oauth._request_token = AsyncMock(side_effect=AssertionError("Unexpected refresh"))
    for _ in range(3):
        assert (
            await oauth.get_access_token(require_user=True, scope="user-library-read")
            == "user-token"
        )
    assert oauth.credentials.access_token is None


@pytest.mark.asyncio
async def test_public_query_then_private_query_authorizes_a_user(oauth):
    oauth._request_token = AsyncMock(
        return_value={
            "access_token": "app-token",
            "expires_at": FAR_FUTURE,
        }
    )
    assert await oauth.get_access_token(require_user=False) == "app-token"
    with pytest.raises(SpotifyAuthError, match="User authorization required"):
        await oauth.get_access_token(require_user=True)
    oauth._save_token(user_token())
    assert await oauth.get_access_token(require_user=True) == "user-token"


@pytest.mark.asyncio
async def test_new_scopes_require_consent_and_preserve_previous_grants(oauth):
    oauth._save_token(user_token())
    oauth._request_token = AsyncMock(
        side_effect=AssertionError("Refresh cannot add scopes")
    )
    with pytest.raises(SpotifyAuthError, match="user-library-modify"):
        await oauth.get_access_token(require_user=True, scope="user-library-modify")
    assert oauth.token_info.scope == "user-library-read"


@pytest.mark.asyncio
async def test_concurrent_requests_share_one_refresh_and_keep_missing_metadata(oauth):
    oauth._save_token(user_token(expires_at=0))

    async def refresh(payload):
        await asyncio.sleep(0)
        return {"access_token": "renewed", "expires_at": FAR_FUTURE}

    oauth._request_token = AsyncMock(side_effect=refresh)
    assert (
        await asyncio.gather(
            *(
                oauth.get_access_token(require_user=True, scope="user-library-read")
                for _ in range(8)
            )
        )
        == ["renewed"] * 8
    )
    assert oauth._request_token.await_count == 1
    cached = oauth.cache_handler.get_cached_token()
    assert cached["scope"] == "user-library-read"
    assert cached["refresh_token"] == "refresh-token"


@pytest.mark.asyncio
async def test_app_token_is_not_persisted_over_a_user_grant(oauth):
    oauth._request_token = AsyncMock(
        return_value={
            "access_token": "app-token",
            "expires_at": FAR_FUTURE,
        }
    )
    await oauth.get_access_token(require_user=False, scope="user-library-modify")
    assert oauth.cache_handler.get_cached_token() is None
    await oauth.get_access_token(require_user=False, scope="user-library-modify")
    assert oauth._request_token.await_count == 1


class RevokedTokenEndpoint:
    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return httpx2.Response(400, json={"error": "invalid_grant"})


@pytest.fixture
def revoked_endpoint():
    return RevokedTokenEndpoint()


@pytest_asyncio.fixture
async def environment_refresh_oauth(revoked_endpoint):
    provider = SpotifyifyOAuth(
        SpotifyCredentials(
            _env_file=None,
            client_id="app",
            client_secret="secret",
            refresh_token="revoked",
        ),
        MemoryCacheHandler(),
        transport=httpx2.MockTransport(revoked_endpoint),
    )
    yield provider
    await provider.close()


@pytest.mark.asyncio
async def test_revoked_environment_refresh_is_not_retried_by_the_next_request(
    environment_refresh_oauth, revoked_endpoint
):
    for _ in range(2):
        with pytest.raises(SpotifyAuthError):
            await environment_refresh_oauth.get_access_token(require_user=True)
    assert len(revoked_endpoint.requests) == 1
