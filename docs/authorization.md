# User authorization

User-scoped calls require an existing user grant. API calls never open a browser
or prompt for input. Supply a user access/refresh token through the environment,
or run this login example once to cache a grant.

```python
import asyncio
import secrets
import webbrowser

from spotifyify import SpotifyCredentials
from spotifyify.cache_handler import CacheFileHandler
from spotifyify.oauth2 import SpotifyOAuth, capture_local_code


async def login():
    credentials = SpotifyCredentials()
    if not credentials.redirect_uri:
        raise ValueError("Set SPOTIFY_REDIRECT_URI before authorizing")
    cache = CacheFileHandler(client_id=credentials.client_id, profile="default")
    oauth = SpotifyOAuth(credentials, cache)
    try:
        state = secrets.token_urlsafe(32)
        scopes = ["user-read-playback-state", "user-modify-playback-state"]
        url = oauth.authorization_url(state=state, scope=scopes)
        code = await capture_local_code(
            credentials.redirect_uri,
            state=state,
            on_ready=lambda: webbrowser.open(url),
        )
        await oauth.exchange_code(code, scope=scopes)
    finally:
        await oauth.close()


asyncio.run(login())
```

Configure an explicit loopback redirect such as
`http://127.0.0.1:8888/callback` for this example. The listener starts before the
browser opens. Applications with their own callback handler can validate the
redirect with `parse_callback_url()` and pass the code to `exchange_code()`.

Use the same profile in `CacheFileHandler(profile="work", ...)` and
`SpotifyClient(cache_profile="work")` to keep accounts separate. Tokens are cached
per client ID and profile under the user's application data directory on Windows
or `$XDG_CACHE_HOME/spotifyify` on Unix.

Cache files are written atomically, with owner-only permissions on Unix and
inherited user-profile ACLs on Windows. They contain unencrypted credentials.
Existing project-local caches can be selected explicitly with
`CacheFileHandler(".cache")`; the client does not import them automatically.

## Environment variables

`SpotifyCredentials` reads these from the environment or a `.env` file.

| Variable | Purpose |
| --- | --- |
| `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` | App authorization and token refresh |
| `SPOTIFY_REDIRECT_URI` | User authorization |
| `SPOTIFY_REFRESH_TOKEN` | Optional user grant, renewed automatically |
| `SPOTIFY_ACCESS_TOKEN` | Optional existing access token |
| `SPOTIFY_TOKEN_EXPIRES_AT` | Optional Unix timestamp when the token expires |
| `SPOTIFY_TOKEN_SCOPES` | Optional known scopes, separated by spaces |

Without a user token or cached grant, the client uses the
[Client Credentials flow](https://developer.spotify.com/documentation/web-api/tutorials/client-credentials-flow),
which reaches public data only.

## Scopes

Declare scopes with `SpotifyScope` or their wire names, and request them before
login. Cover uploads need `ugc-image-upload` and a playlist modification scope.
Library scopes depend on the URI types. Grant follow and playlist access when you
work with those resources.

## Bring your own user token

Multi-user backends can pass an already minted end-user access token for one request scope. While the context is active, spotifyify sends that token directly and skips its configured OAuth provider, app credentials, cache, refresh, and scope checks. Expired or insufficient tokens surface as Spotify API errors.

A token context belongs to a client and an async task. Concurrent users can share a client.

```python
from spotifyify import SpotifyClient


async def create_mix(end_user_access_token: str, uris: list[str]):
    async with (
        SpotifyClient() as spotify,
        spotify.request_context(access_token=end_user_access_token),
    ):
        playlist = await spotify.playlists.create("Weekly Mix", public=False)
        await spotify.playlists.add(playlist.id, uris)
        return playlist
```
