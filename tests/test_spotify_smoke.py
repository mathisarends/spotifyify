import httpx2
import pytest

from spotifyify import SpotifyClient, SpotifyRateLimitError
from tests.conftest import cursor_paging, paging
from tools.smoke_api import Smoke, authentication


@pytest.mark.asyncio
async def test_user_smoke_only_issues_reads_and_keeps_user_data_out_of_output(capsys):
    responses = {
        "/me": {"id": "confidential-user"},
        "/me/playlists": paging(items=[None, {"id": "confidential-id"}]),
        "/playlists/confidential-id": {"name": "confidential-name"},
        "/playlists/confidential-id/items": paging(),
        "/playlists/confidential-id/images": [],
        "/me/following": {"artists": cursor_paging()},
        "/me/tracks": paging(
            items=[{"track": {"type": "track", "id": "confidential-song"}}]
        ),
        "/me/library/contains": [True],
        "/me/player": {},
        "/me/player/currently-playing": {},
        "/me/player/devices": {"devices": []},
        "/me/player/queue": {"queue": []},
        "/me/player/recently-played": cursor_paging(),
    }
    methods = []

    def respond(request):
        methods.append(request.method)
        return httpx2.Response(200, json=responses.get(request.url.path[3:], paging()))

    async with (
        SpotifyClient(transport=httpx2.MockTransport(respond)) as spotify,
        spotify.session(access_token="confidential-access"),
    ):
        checks = Smoke(spotify, "DE", interval_seconds=0)
        await checks.user()
    assert checks.failed == checks.skipped == 0
    assert checks.passed >= 17
    assert set(methods) == {"GET"}
    assert "confidential" not in capsys.readouterr().out


@pytest.mark.asyncio
async def test_app_smoke_stops_on_the_first_rate_limit():
    seen = []

    def respond(request):
        seen.append((request.method, request.url.path))
        return httpx2.Response(429, headers={"Retry-After": "60"})

    async with (
        SpotifyClient(
            transport=httpx2.MockTransport(respond), max_retries=0
        ) as spotify,
        spotify.session(access_token="test"),
    ):
        checks = Smoke(spotify, "DE", interval_seconds=0)
        with pytest.raises(SpotifyRateLimitError):
            await checks.app()
    assert seen == [("GET", "/v1/search")]


def test_app_smoke_ignores_environment_user_tokens(monkeypatch):
    monkeypatch.setenv("SPOTIFY_ACCESS_TOKEN", "test")
    monkeypatch.setenv("SPOTIFY_REFRESH_TOKEN", "refresh")
    creds, cache = authentication(user=False, profile="ignored")
    assert creds.access_token is None
    assert creds.refresh_token is None
    assert cache.get_cached_token() is None
