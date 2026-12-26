# spotifyify

A typed async Spotify Web API client built on HTTPX2. The SDK tracks the
[Personal](https://developer.spotify.com/reference/web-api/open-api-schema-personal.yaml)
and [Business](https://developer.spotify.com/reference/web-api/open-api-schema-business.yaml)
contracts separately. The [maintenance guide](docs/models.md) explains how to
verify both schemas, compare changes and run read-only live checks.

See [the 0.9 migration guide](docs/migration-0.9.md) for renamed APIs, explicit
login, API modes and output changes. `Spotifyify` remains a compatibility alias.
See the [changelog](CHANGELOG.md) for recent updates.

## Requirements

- Python 3.13+
- A Spotify app registered at [developer.spotify.com](https://developer.spotify.com/dashboard)
- A Spotify account that meets the [requirements for your app's tier](https://developer.spotify.com/personal/documentation/web-api/concepts/access-tiers)

## Installation

```bash
pip install spotifyify
```

With [uv](https://github.com/astral-sh/uv):

```bash
uv add spotifyify
```

## Configuration

Credentials are loaded from environment variables (or a `.env` file via `pydantic-settings`):

| Variable                   | Required      | Description                           |
| -------------------------- | ------------- | ------------------------------------- |
| `SPOTIFY_CLIENT_ID`        | App auth/refresh           | Your app's client ID                  |
| `SPOTIFY_CLIENT_SECRET`    | App auth/refresh           | Your app's client secret              |
| `SPOTIFY_REDIRECT_URI`     | For user auth | OAuth redirect URI                    |
| `SPOTIFY_ACCESS_TOKEN`     | Optional      | Pre-existing access token             |
| `SPOTIFY_REFRESH_TOKEN`    | Optional      | Refresh token for automatic renewal   |
| `SPOTIFY_TOKEN_EXPIRES_AT` | Optional      | Unix timestamp when the token expires |
| `SPOTIFY_TOKEN_SCOPES`     | Optional      | Known space-separated token scopes |

**.env example:**

```env
SPOTIFY_CLIENT_ID=your_client_id
SPOTIFY_CLIENT_SECRET=your_client_secret
SPOTIFY_REDIRECT_URI=http://127.0.0.1:8888/callback
SPOTIFY_REFRESH_TOKEN=your_refresh_token
```

If `SPOTIFY_REFRESH_TOKEN` (or `SPOTIFY_ACCESS_TOKEN`) is present the client operates in user mode. Without them it falls back to the [Client Credentials flow](https://developer.spotify.com/documentation/web-api/tutorials/client-credentials-flow), which only allows access to public data.

### User authorization

API requests never open a browser. Supply a user token or [authorize once
and cache a grant](docs/authorization.md). Set the required scopes before login.
Cache files contain unencrypted credentials. Use separate profiles for separate
accounts.

### Bring your own user token

Use `async with sp.request_context(access_token=token)` for a single user.
This bypasses managed OAuth and refresh for that client and async task.
See the [multi-user example](docs/authorization.md#bring-your-own-user-token).

## Quick start

```python
import asyncio
from spotifyify import SpotifyClient, SpotifyScope


async def main():
    async with SpotifyClient(scopes=[SpotifyScope.USER_READ_PLAYBACK_STATE]) as sp:
        state = await sp.player.state()
        if state and state.item:
            print(f"Now playing: {state.item.name}")


asyncio.run(main())
```

## API design

Use `SpotifyClient()` for [Personal](https://developer.spotify.com/personal/documentation/web-api/concepts/access-tiers)
and `SpotifyClient(api_mode="business")` for an app with Business access.
`ApiMode.PERSONAL` and `ApiMode.BUSINESS` are the enum equivalents.
`"development"` and `"extended"` remain compatible inputs following
[Spotify's December 2026 changes](https://developer.spotify.com/personal/documentation/web-api/references/changes/december-2026).
The setting selects the SDK contract. Spotify controls access through the app and user grant.
Unavailable operations raise `SpotifyUnsupportedOperation` before sending a request.

| Limit per request | Personal | Business |
| --- | ---: | ---: |
| Search results per type | 10 | 50 |
| Track IDs | 100 | 50 |
| Album IDs | 20 | 20 |
| Artist, show, episode, audiobook or chapter IDs | 50 | 50 |
| Library URIs per write or check | 40 | 40 |
| Playlist items per page or write | 100 | 100 |
| Artist discography page | 10 | 10 |

`get_many()` accepts an iterable of IDs, sends each distinct ID once per call
and restores duplicates, missing values (`None`) and original positions. Market
relinking can change the returned ID. Empty input returns an empty list.
Pass `[track_id]` for one ID. Blank elements fail validation before any request.
Batching cuts HTTP traffic. [Personal quotas](https://developer.spotify.com/personal/documentation/web-api/concepts/rate-limits-personal)
can count each requested object separately.

### Search and pagination

`sp.search` returns one typed page per requested type. `best_match=True` adds
up to one result across all requested types. The optional `include_external`
accepts `"audio"`. Single-resource calls such as `sp.tracks.search` still return
a typed page directly.

```python
from spotifyify import SpotifyClient


async def search():
    async with SpotifyClient(concurrency=4) as sp:
        results = await sp.search(
            "Daft Punk",
            types=["artist", "track", "album"],
            market="DE",
            best_match=True,
            limit=5,
        )
        if results.best_match and results.best_match.items:
            print(results.best_match.items[0].name)
        async for book in sp.audiobooks.iter_search("Krimi", market="DE"):
            print(book.name)
            break
```

Direct searches require `offset + limit <= 1000`. Resource `iter_search()`
methods shorten the last page and stop at that boundary. Other lazy iterators
include `library.iter_saved_tracks()`, `playlists.iter_items()`,
`artists.iter_albums()`, `audiobooks.iter_chapters()`, `users.iter_following()`
and `player.iter_recently_played()`. Consume them with `async for`.

### Playlist and library writes

Both tiers use `/me/library` for saves and follows, `/me/playlists` for creation
and `/playlists/{playlist_id}/items` for playlist contents.

App credentials can read accessible public playlists. Business apps can also
list a user's public playlists with `playlists.list(user_id=...)`. Private data
requires user consent. A `403` ends the call without switching identity.

`playlists.replace(id, [])` intentionally clears a playlist. A blank URI in
any position raises `ValueError` before sending anything. The client validates
the whole input before the first write. It submits large changes in order.

A later failure raises `SpotifyBatchError` with `completed_items`, `total_items`,
`operation`, the last confirmed `snapshot_id` when applicable and the original
exception in `__cause__`. Counts refer to confirmed input items. Check the
remote state before resuming after an ambiguous failure. Restarting a whole
playlist append can duplicate items.

`playlists.get(fields=...)` returns `PlaylistDetailsProjection`, and
`playlists.items(fields=...)` returns `PlaylistProjection`. Nested selections
can omit fields required in complete objects. A full playlist page can contain
`Track`, `LocalTrack`, `Episode` and unavailable items. Read `entry.item` and
check for `None`. The previous `track` and `tracks` attributes remain available.

### Tracks — `sp.tracks`

| Method                                                                      | Description               |
| --------------------------------------------------------------------------- | ------------------------- |
| `search(query, *, limit, offset, market)`                                     | Search for tracks         |
| `get(track_id, *, market)`                                                  | Get a single track        |
| `get_many(track_ids, *, market)`                                            | Get multiple tracks       |

### Artists — `sp.artists`

| Method                                                        | Description          |
| ------------------------------------------------------------- | -------------------- |
| `search(query, *, limit, offset, market)`                               | Search for artists   |
| `get(artist_id)`                                              | Get a single artist  |
| `get_many(artist_ids)`                                        | Get multiple artists |
| `top_tracks(artist_id, *, market)`                            | Artist's top tracks (Business) |
| `albums(artist_id, *, include_groups, market, limit, offset)` | Artist's discography |
| `related(artist_id)`                                          | Related artists (deprecated, emits `DeprecationWarning`) |

### Albums — `sp.albums`

| Method                                       | Description         |
| -------------------------------------------- | ------------------- |
| `search(query, *, limit, offset, market)`      | Search for albums   |
| `get(album_id, *, market)`                   | Get a single album  |
| `get_many(album_ids, *, market)`             | Get multiple albums |
| `tracks(album_id, *, limit, offset, market)` | Tracks in an album  |
| `new_releases(*, country, limit, offset)`    | New album releases (Business). The deprecated `country` keyword emits a warning and is ignored. |

### Audiobooks and chapters

| Method | Description |
| --- | --- |
| `sp.audiobooks.search(query, *, limit, offset, market)` | Search for audiobooks |
| `sp.audiobooks.get(audiobook_id, *, market)` | Read a book with chapters |
| `sp.audiobooks.get_many(audiobook_ids, *, market)` | Read multiple books |
| `sp.audiobooks.chapters(audiobook_id, *, market, limit, offset)` | Read a chapter page |
| `sp.chapters.get(chapter_id, *, market)` | Read a chapter |
| `sp.chapters.get_many(chapter_ids, *, market)` | Read multiple chapters |

### Browse — `sp.browse` (Business)

Use `categories(locale=..., limit=..., offset=...)`, `iter_categories()`,
`category(category_id, locale=...)` and `markets()` with a Business app.

### Playlists — `sp.playlists`

| Method                                                                           | Description                                  |
| -------------------------------------------------------------------------------- | -------------------------------------------- |
| `search(query, *, limit, offset, market)`                                                  | Search for playlists                         |
| `get(playlist_id, *, market, fields, additional_types)`                                                    | Get a single playlist                        |
| `list(*, user_id, limit, offset)`                                                | Current user's playlists. Selecting another user requires Business. |
| `items(playlist_id, *, market, fields, limit, offset, additional_types)`        | Get playlist tracks and episodes                          |
| `create(name, *, public, collaborative, description, user_id)`                   | Create your own playlist. An explicit `user_id` uses a deprecated Business route. |
| `update(playlist_id, *, name, public, collaborative, description)`               | Update playlist details                      |
| `add(playlist_id, uris, *, position)`                                            | Add items to a playlist                      |
| `replace(playlist_id, uris)`                                                     | Replace all playlist items                   |
| `remove(playlist_id, uris, *, snapshot_id)`                                      | Remove items from a playlist                 |
| `reorder(playlist_id, *, range_start, insert_before, range_length, snapshot_id)` | Reorder items                                |
| `cover_image(playlist_id)`                                                       | Get playlist cover images                    |
| `upload_cover_image(playlist_id, jpeg)` | Upload raw JPEG bytes. The SDK encodes them as Base64 with a maximum encoded size of 256 KiB. |

### Player — `sp.player`

| Method                                                       | Description                                 |
| ------------------------------------------------------------ | ------------------------------------------- |
| `currently_playing(*, market, additional_types)` | Currently playing item or `None` |
| `state(*, market, additional_types)`                                           | Current playback state                      |
| `play(*, device_id, context_uri, uris, offset, position_ms)` | Start/resume playback                       |
| `pause(*, device_id)`                                        | Pause playback                              |
| `skip(*, device_id)`                                         | Skip to next track                          |
| `previous(*, device_id)`                                     | Skip to previous track                      |
| `seek(position_ms, *, device_id)`                            | Seek to position                            |
| `repeat(state, *, device_id)`                                | Set repeat mode (`track`, `context`, `off`) |
| `shuffle(state, *, device_id)`                               | Toggle shuffle                              |
| `volume(volume_percent, *, device_id)`                       | Set volume (0–100)                          |
| `queue()`                                                    | Get the player queue                        |
| `add_to_queue(uri, *, device_id)`                            | Add a track/episode to the queue            |
| `transfer(device_id, *, play)`                               | Transfer playback to another device         |
| `devices()`                                                  | List available devices                      |
| `recently_played(*, limit, after, before, market)`                   | Recently played tracks                      |

Use `state.actions.disallows.pausing` to check a restriction when both objects
are present. The flat `state.actions.pausing` access still works. Playback
state also exposes `smart_shuffle`.

### Library — `sp.library`

| Method                                      | Description                 |
| ------------------------------------------- | --------------------------- |
| `save(uris)`, `remove(uris)`, `check(uris)` | Mixed Spotify URI operations |
| `saved_audiobooks(*, limit, offset)` | Saved audiobooks |
| `save_audiobooks(ids)`, `remove_audiobooks(ids)`, `check_audiobooks(ids)` | Audiobook operations |
| `saved_tracks(*, limit, offset, market)`    | User's saved tracks         |
| `saved_albums(*, limit, offset, market)`    | User's saved albums         |
| `saved_shows(*, limit, offset)`             | User's saved shows          |
| `saved_episodes(*, limit, offset, market)`          | User's saved episodes       |
| `save_tracks(track_ids)`                    | Save tracks                 |
| `remove_tracks(track_ids)`                  | Remove saved tracks         |
| `save_albums(album_ids)`                    | Save albums                 |
| `remove_albums(album_ids)`                  | Remove saved albums         |
| `save_shows(show_ids)`                      | Save shows                  |
| `remove_shows(show_ids)`                    | Remove saved shows          |
| `save_episodes(episode_ids)`                | Save episodes               |
| `remove_episodes(episode_ids)`              | Remove saved episodes       |
| `check_tracks(track_ids)`                   | Check if tracks are saved   |
| `check_albums(album_ids)`                   | Check if albums are saved   |
| `check_shows(show_ids)`                     | Check if shows are saved    |
| `check_episodes(episode_ids)`               | Check if episodes are saved |
| `top_tracks(*, time_range, limit, offset)`  | User's top tracks           |
| `top_artists(*, time_range, limit, offset)` | User's top artists          |

`time_range` accepts `"short_term"`, `"medium_term"`, or `"long_term"`.

### Shows — `sp.shows`

| Method                                        | Description         |
| --------------------------------------------- | ------------------- |
| `search(query, *, limit, offset, market)`       | Search for shows    |
| `get(show_id, *, market)`                     | Get a single show   |
| `get_many(show_ids, *, market)`               | Get multiple shows  |
| `episodes(show_id, *, market, limit, offset)` | Episodes for a show |

### Episodes — `sp.episodes`

| Method                                  | Description           |
| --------------------------------------- | --------------------- |
| `search(query, *, limit, offset, market)` | Search for episodes   |
| `get(episode_id, *, market)`            | Get a single episode  |
| `get_many(episode_ids, *, market)`      | Get multiple episodes |

### Users — `sp.users`

| Method                             | Description                            |
| ---------------------------------- | -------------------------------------- |
| `me()`                             | Current user's profile                 |
| `get(user_id)`                     | A public user's profile (Business) |
| `following(*, type, limit, after)` | Artists the current user follows |
| `follow(type, ids)`                | Follow artists or users                |
| `unfollow(type, ids)`              | Unfollow artists or users              |
| `check_following(type, ids)`       | Check if following artists or users    |

## Retries, rate limits and events

By default, the client allows eight concurrent requests and three retries.
`RetryPolicy` sets time and retry budgets. `RateLimiter` remembers a `429`
even with retries disabled. `QUOTA_EXCEEDED` stops that operation immediately.
Play, seek and reorder commands stop on ambiguous failures.

Use `request_context(on_event=...)` for events without credentials or payloads.
The legacy `on_retry` hook exposes the original HTTP response. See
[retry behavior, events and shared quotas](docs/retries.md) and the
[runnable example](examples/retries.py).

## Scopes

Declare scopes with `SpotifyScope` or their wire names.

```python
from spotifyify import SpotifyScope

SpotifyScope.USER_READ_CURRENTLY_PLAYING
SpotifyScope.UGC_IMAGE_UPLOAD
SpotifyScope.USER_READ_PLAYBACK_STATE
SpotifyScope.USER_MODIFY_PLAYBACK_STATE
SpotifyScope.USER_LIBRARY_READ
SpotifyScope.USER_LIBRARY_MODIFY
SpotifyScope.USER_TOP_READ
SpotifyScope.USER_READ_RECENTLY_PLAYED
SpotifyScope.PLAYLIST_MODIFY_PUBLIC
SpotifyScope.PLAYLIST_MODIFY_PRIVATE
SpotifyScope.PLAYLIST_READ_PRIVATE
```

Cover uploads require
`ugc-image-upload` and playlist modification permissions. Library scopes depend
on the URI types. Grant follow and playlist access when working with those
resources.

## Examples

See the [`examples/`](./examples) directory for runnable Python scripts:

- [`examples/retries.py`](./examples/retries.py) — observe events for a single search with a bounded retry policy
- [`examples/player/search_and_play.py`](./examples/player/search_and_play.py) — search for tracks and control playback with the Python API
- [`examples/playlists/manage_playlist.py`](./examples/playlists/manage_playlist.py) — create and manage a playlist with the Python API
- [`examples/playlists/user_token_playlist.py`](./examples/playlists/user_token_playlist.py) — create playlists with caller-supplied user tokens
- [`examples/library/library_stats.py`](./examples/library/library_stats.py) — explore your top tracks and saved library

## Development

```bash
uv sync --frozen --group dev --group schema --group examples
uv run prek install
uv run prek run --all-files
uv run --no-sync pytest -q
uv build
```

`prek` runs Pyright and [Smelt](https://github.com/mathisarends/smelt) from
`uv.lock`. `uv run smelt verify` checks Ruff, formatting and architecture.
Use `uv run smelt check --changed` for your edits.
[AGENTS.md](AGENTS.md) summarizes the repository conventions.

CI tests Linux with Python 3.13 and 3.14 and Windows with 3.13, including the
Python client and MCP example. It also checks the public types of a non-editable
installation with `pyright --verifytypes spotifyify --ignoreexternal`.
[Model maintenance](docs/models.md) documents the pinned schemas, comparison
generator and live smoke checks. [The migration guide](docs/migration-0.9.md)
describes compatibility changes in 0.9.

Maintainers can follow the [release checklist](docs/releasing.md) to validate
and publish a version. CI builds distributions but does not publish them.
