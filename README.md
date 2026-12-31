# spotifyify

A typed, async Python client for the Spotify Web API. Search the catalogue,
control playback, edit playlists and manage a user's library, with the
Personal or Business tier of the API.

## Quickstart

You need Python 3.13+, a [Spotify app](https://developer.spotify.com/dashboard)
and an account that meets the
[requirements for its tier](https://developer.spotify.com/personal/documentation/web-api/concepts/access-tiers).
Install with `uv add spotifyify` or `pip install spotifyify`, then put the app's
credentials in the environment or a `.env` file:

```env
SPOTIFY_CLIENT_ID=your_client_id
SPOTIFY_CLIENT_SECRET=your_client_secret
```

Public data needs no user login:

```python
import asyncio

from spotifyify import SpotifyClient


async def main():
    async with SpotifyClient() as sp:
        page = await sp.tracks.search("Daft Punk Get Lucky", limit=5)
        for track in page.items or []:
            print(track.name, track.uri)


asyncio.run(main())
```

`sp.artists`, `sp.albums`, `sp.shows`, `sp.episodes`, `sp.audiobooks`,
`sp.chapters`, `sp.playlists`, `sp.library`, `sp.player`, `sp.users` and
`sp.browse` follow the same pattern.

## Act for a user

Playback, libraries and private playlists need a user token.
[Authorize once](https://github.com/mathisarends/spotifyify/blob/main/docs/authorization.md)
and the client reuses the cached grant. API calls never open a browser. Cache
files hold unencrypted credentials.

```python
from spotifyify import SpotifyClient, SpotifyScope


async def play(uri: str):
    async with SpotifyClient(scopes=[SpotifyScope.USER_MODIFY_PLAYBACK_STATE]) as sp:
        await sp.player.play(uris=[uri])
```

If your backend already has a user's token, pass it with
`sp.request_context(access_token=token)`.

## Read many items

```python
async def read(sp: SpotifyClient, track_ids: list[str]):
    for track in await sp.tracks.get_many(track_ids):
        print(track.name if track else "unavailable")
    async for saved in sp.library.iter_saved_tracks():
        print(saved.added_at)
```

`get_many()` keeps your order and returns `None` for missing items. The `iter_`
methods load further pages as you consume them.

## Change playlists

```python
async def extend(sp: SpotifyClient, playlist_id: str, uris: list[str]):
    await sp.playlists.add(playlist_id, uris)
    await sp.playlists.update(playlist_id, description="Updated today")
```

Large changes are sent in batches. If a later one fails, `SpotifyBatchError` says
how many items are confirmed. Check the playlist before you retry, because a
repeated `add()` can duplicate items. `replace(id, [])` clears the playlist.

## Limits and failures

`SpotifyClient()` follows the Personal contract, `SpotifyClient(api_mode="business")`
the Business one. Spotify still decides what your app may access. A call outside the
selected tier raises `SpotifyUnsupportedOperation` before anything is sent. The
[API guide](https://github.com/mathisarends/spotifyify/blob/main/docs/api.md) lists
limits and Business-only calls.

Expected failures subclass `SpotifyError`. By default the client retries three
times and respects rate limits, but never repeats an ambiguous play, seek or
reorder. See
[retries and events](https://github.com/mathisarends/spotifyify/blob/main/docs/retries.md).

## Development

```bash
uv sync --frozen --group dev --group schema --group examples
uv run prek install
uv run prek run --all-files
uv run pytest
```

[Examples](https://github.com/mathisarends/spotifyify/blob/main/examples/README.md) ·
[Upgrade to 0.9](https://github.com/mathisarends/spotifyify/blob/main/docs/migration-0.9.md) ·
[Changelog](https://github.com/mathisarends/spotifyify/blob/main/CHANGELOG.md) ·
[Conventions](https://github.com/mathisarends/spotifyify/blob/main/AGENTS.md) ·
[Schema maintenance](https://github.com/mathisarends/spotifyify/blob/main/docs/models.md) ·
[Releasing](https://github.com/mathisarends/spotifyify/blob/main/docs/releasing.md)
