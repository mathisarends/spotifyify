# API guide

This page covers what the signatures do not show. Each resource is an attribute
of `SpotifyClient`, such as `sp.tracks`, `sp.playlists` or `sp.player`.

## Personal and Business

Pass `api_mode="business"` or `ApiMode.BUSINESS` for an app with Business access.
The default is `ApiMode.PERSONAL`. `"development"` and `"extended"` remain
compatible inputs following
[Spotify's December 2026 changes](https://developer.spotify.com/personal/documentation/web-api/references/changes/december-2026).

| Limit per request | Personal | Business |
| --- | ---: | ---: |
| Search results per type | 10 | 50 |
| Track IDs | 100 | 50 |
| Album IDs | 20 | 20 |
| Artist, show, episode, audiobook or chapter IDs | 50 | 50 |
| Library URIs per write or check | 40 | 40 |
| Playlist items per page or write | 100 | 100 |
| Artist discography page | 10 | 10 |

These calls need Business:

- everything in `sp.browse`
- `artists.top_tracks()` and the deprecated `artists.related()`
- `albums.new_releases()`, which ignores the deprecated `country` keyword
- `users.get()` and `playlists.list(user_id=...)`
- `playlists.create(user_id=...)`, a deprecated route

## Batch reads

`get_many()` accepts any iterable of IDs, sends each distinct ID once per call
and restores duplicates, missing values (`None`) and original positions. Market
relinking can change the returned ID. Empty input returns an empty list, and a
blank ID fails validation before any request. Batching cuts HTTP traffic, but
[Personal quotas](https://developer.spotify.com/personal/documentation/web-api/concepts/rate-limits-personal)
can count each requested object separately.

## Search and pagination

`sp.search` returns one typed page per requested type. `best_match=True` adds
up to one result across all of them. `include_external` accepts `"audio"`.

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

Searches require `offset + limit <= 1000`, and `iter_search()` stops at that
boundary.

## Playlists

App credentials can read accessible public playlists. Private data requires user
consent. A `403` ends the call without switching identity.

The client validates the whole input before the first write, so a blank URI in any
position raises `ValueError` before anything is sent. Batches go out in order.
`SpotifyBatchError` carries `completed_items`, `total_items`, `operation`, the last
confirmed `snapshot_id` when applicable and the original exception in `__cause__`.
Counts refer to confirmed input items.

A full playlist page can contain `Track`, `LocalTrack`, `Episode` and unavailable
items. Read `entry.item` and check for `None`. The earlier `track` and `tracks`
attributes remain available. With `fields=...`, `playlists.get()` returns
`PlaylistDetailsProjection` and `playlists.items()` returns `PlaylistProjection`,
because a selection can omit fields that complete objects require.

`upload_cover_image()` takes raw JPEG bytes and encodes them as Base64, with a
maximum encoded size of 256 KiB.

## Library and player

Saves and follows in both tiers use Spotify's `/me/library`. `library.save()`,
`remove()` and `check()` accept mixed Spotify URIs. The typed variants, such as
`save_tracks()`, take IDs.

Use `state.actions.disallows.pausing` to check a playback restriction when both
objects are present. The flat `state.actions.pausing` still works.
