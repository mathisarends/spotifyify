import time
from unittest.mock import patch
from urllib.parse import parse_qs

import httpx2
import pytest
import pytest_asyncio

from spotifyify import SpotifyAuthError, SpotifyCredentials
from spotifyify.cache_handler import MemoryCacheHandler
from spotifyify.oauth2 import SpotifyOAuth

NOW = 1_767_225_600
TOKEN_LIFETIME_SECONDS = 3600


def credentials(**overrides):
    return SpotifyCredentials(
        _env_file=None,
        SPOTIFY_CLIENT_ID="app",
        SPOTIFY_CLIENT_SECRET="secret",
        SPOTIFY_REDIRECT_URI="http://127.0.0.1:8888/callback",
        **overrides,
    )


class RevokingTokenEndpoint:
    def __init__(self) -> None:
        self.forms: list[dict[str, list[str]]] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.forms.append(parse_qs(request.content.decode()))
        if len(self.forms) == 3:
            return httpx2.Response(
                400, json={"error": "invalid_grant", "error_description": "revoked"}
            )
        return httpx2.Response(
            200,
            json={
                "access_token": f"token-{len(self.forms)}",
                "expires_in": TOKEN_LIFETIME_SECONDS,
                **(
                    {"refresh_token": "refresh", "scope": "user-library-read"}
                    if len(self.forms) == 1
                    else {}
                ),
            },
        )


@pytest.fixture
def clock():
    with patch.object(time, "time", return_value=NOW) as fake_time:
        yield fake_time


@pytest.fixture
def token_endpoint():
    return RevokingTokenEndpoint()


@pytest_asyncio.fixture
async def oauth(token_endpoint):
    provider = SpotifyOAuth(
        credentials(),
        MemoryCacheHandler(),
        transport=httpx2.MockTransport(token_endpoint),
    )
    yield provider
    await provider.close()


@pytest.mark.asyncio
async def test_explicit_exchange_refresh_and_revocation_use_real_oauth_serialization(
    oauth, token_endpoint, clock
):
    await oauth.exchange_code("code", scope="user-library-read")
    assert (
        await oauth.get_access_token(require_user=True, scope="user-library-read")
        == "token-1"
    )
    clock.return_value = NOW + TOKEN_LIFETIME_SECONDS
    assert (
        await oauth.get_access_token(require_user=True, scope="user-library-read")
        == "token-2"
    )
    clock.return_value = NOW + 2 * TOKEN_LIFETIME_SECONDS
    with pytest.raises(SpotifyAuthError, match="Reauthorize with SpotifyOAuth"):
        await oauth.get_access_token(require_user=True)
    assert oauth.cache_handler.get_cached_token() is None
    assert token_endpoint.forms[0]["grant_type"] == ["authorization_code"]
    assert token_endpoint.forms[1]["refresh_token"] == ["refresh"]


@pytest.mark.parametrize(
    "uri", ["http://localhost:8888/callback", "http://example.com/callback"]
)
def test_authorization_url_rejects_non_loopback_http_redirects(uri):
    config = credentials()
    config.redirect_uri = uri
    oauth = SpotifyOAuth(config)
    with pytest.raises(SpotifyAuthError):
        oauth.authorization_url(state="state")


@pytest.mark.parametrize(
    "uri",
    [
        "http://127.0.0.1:8888/callback",
        "http://[::1]:8888/callback",
        "https://example.com/callback",
    ],
)
def test_authorization_url_accepts_loopback_and_https_redirects(uri):
    config = credentials()
    config.redirect_uri = uri
    assert "state=state" in SpotifyOAuth(config).authorization_url(state="state")


@pytest_asyncio.fixture
async def oauth_with_null_metadata():
    def respond(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={
                "access_token": "issued",
                "expires_in": TOKEN_LIFETIME_SECONDS,
                "refresh_token": None,
                "scope": None,
            },
        )

    provider = SpotifyOAuth(
        credentials(SPOTIFY_REFRESH_TOKEN="known-refresh-token"),
        MemoryCacheHandler(),
        transport=httpx2.MockTransport(respond),
    )
    yield provider
    await provider.close()


@pytest.mark.asyncio
async def test_null_refresh_token_in_a_refresh_keeps_the_known_one(
    oauth_with_null_metadata,
):
    await oauth_with_null_metadata.get_access_token(require_user=True)
    assert oauth_with_null_metadata.token_info.refresh_token == "known-refresh-token"


@pytest.mark.asyncio
async def test_null_scope_in_an_exchange_records_the_requested_scopes(
    oauth_with_null_metadata,
):
    token = await oauth_with_null_metadata.exchange_code("code", scope="user-top-read")
    assert token.scope == "user-top-read"


@pytest.mark.parametrize(
    ("response", "message"),
    [
        pytest.param(
            httpx2.Response(200, text="<html>"), "an invalid response", id="not-json"
        ),
        pytest.param(
            httpx2.Response(200, json=["token"]),
            "unexpected response shape",
            id="not-an-object",
        ),
        pytest.param(
            httpx2.Response(200, json={"access_token": "issued"}),
            "invalid token fields",
            id="without-lifetime",
        ),
        pytest.param(
            httpx2.Response(200, json={"expires_in": TOKEN_LIFETIME_SECONDS}),
            "invalid token fields",
            id="without-access-token",
        ),
    ],
)
@pytest.mark.asyncio
async def test_unusable_token_responses_raise_auth_errors(response, message):
    provider = SpotifyOAuth(
        credentials(), transport=httpx2.MockTransport(lambda request: response)
    )
    with pytest.raises(SpotifyAuthError, match=message):
        await provider.exchange_code("code")
    await provider.close()
