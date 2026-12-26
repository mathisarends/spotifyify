import argparse
import asyncio
from collections.abc import Awaitable
from typing import Any

from spotifyify import (
    ApiMode,
    SpotifyAPIError,
    SpotifyAuthError,
    SpotifyClient,
    SpotifyCredentials,
    SpotifyError,
    SpotifyRateLimitError,
    SpotifyResponseError,
)
from spotifyify.cache_handler import CacheFileHandler, MemoryCacheHandler


class Smoke:
    def __init__(
        self, client: SpotifyClient, market: str, *, interval_seconds: float = 1.0
    ) -> None:
        self.client = client
        self.market = market
        self.interval_seconds = interval_seconds
        self.passed = 0
        self.failed = 0
        self.skipped = 0

    async def read[T](self, label: str, call: Awaitable[T]) -> T | None:
        try:
            result = await call
        except (SpotifyAuthError, SpotifyRateLimitError):
            raise
        except SpotifyAPIError as exc:
            if exc.status_code == 401:
                raise
            self.failed += 1
            print(f"FAIL {label} HTTP {exc.status_code}", flush=True)
            result = None
        except SpotifyResponseError:
            self.failed += 1
            print(f"FAIL {label} response schema", flush=True)
            result = None
        else:
            self.passed += 1
            print(f"OK   {label} {type(result).__name__}", flush=True)
        if self.interval_seconds:
            await asyncio.sleep(self.interval_seconds)
        return result

    def first_id(self, label: str, page: Any) -> str | None:
        for item in getattr(page, "items", []) or []:
            if item is not None and item.id:
                return item.id
        self.skipped += 1
        print(f"SKIP {label} no usable result", flush=True)
        return None

    async def catalog(self, resource: str, page: Any) -> str | None:
        identifier = self.first_id(resource, page)
        if identifier is None:
            return None
        namespace = getattr(self.client, resource)
        options = {} if resource == "artists" else {"market": self.market}
        await self.read(f"{resource}.get", namespace.get(identifier, **options))
        result = await self.read(
            f"{resource}.get_many",
            namespace.get_many([identifier, identifier], **options),
        )
        if result is not None and (
            len(result) != 2 or result[0] is None or result[0] != result[1]
        ):
            self.failed += 1
            print(f"FAIL {resource}.get_many positional contract", flush=True)
        return identifier

    async def playlist(self, page: Any) -> None:
        identifier = self.first_id("playlists", page)
        if identifier:
            await self.read(
                "playlists.get",
                self.client.playlists.get(identifier, market=self.market),
            )
            await self.read(
                "playlists.get(fields)",
                self.client.playlists.get(
                    identifier,
                    market=self.market,
                    fields="id,items(items(item(uri)))",
                    additional_types=["track", "episode"],
                ),
            )
            await self.read(
                "playlists.items",
                self.client.playlists.items(identifier, limit=2, market=self.market),
            )
            await self.read(
                "playlists.cover_image", self.client.playlists.cover_image(identifier)
            )

    async def app(self) -> None:
        sp = self.client
        results = await self.read(
            "search",
            sp.search(
                "Daft Punk",
                types=["track", "artist", "album"],
                limit=2,
                market=self.market,
                best_match=True,
            ),
        )
        if results:
            await self.catalog("tracks", results.tracks)
            artist = await self.catalog("artists", results.artists)
            if artist:
                await self.read(
                    "artists.albums", sp.artists.albums(artist, market=self.market)
                )
                if sp.http.api_mode.is_business:
                    await self.read(
                        "artists.top_tracks",
                        sp.artists.top_tracks(artist, market=self.market),
                    )
            album = await self.catalog("albums", results.albums)
            if album:
                await self.read(
                    "albums.tracks",
                    sp.albums.tracks(album, market=self.market, limit=2),
                )
        playlists = await self.read(
            "playlists.search",
            sp.playlists.search("Daft Punk", market=self.market, limit=10),
        )
        await self.playlist(playlists)
        shows = await self.read(
            "shows.search", sp.shows.search("Podcast", market=self.market, limit=2)
        )
        show = await self.catalog("shows", shows)
        if show:
            episodes = await self.read(
                "shows.episodes", sp.shows.episodes(show, limit=2, market=self.market)
            )
            await self.catalog("episodes", episodes)
        books = await self.read(
            "audiobooks.search",
            sp.audiobooks.search("Krimi", market=self.market, limit=2),
        )
        book = await self.catalog("audiobooks", books)
        if book:
            chapters = await self.read(
                "audiobooks.chapters",
                sp.audiobooks.chapters(book, limit=2, market=self.market),
            )
            await self.catalog("chapters", chapters)
        if sp.http.api_mode.is_business:
            await self.read("users.get", sp.users.get("spotify"))
            await self.read(
                "playlists.list(user_id)",
                sp.playlists.list(user_id="spotify", limit=1),
            )
            await self.read("albums.new_releases", sp.albums.new_releases(limit=1))
            await self.read("browse.markets", sp.browse.markets())
            categories = await self.read(
                "browse.categories", sp.browse.categories(limit=1)
            )
            category = self.first_id("browse.category", categories)
            if category:
                await self.read("browse.category", sp.browse.category(category))

    async def user(self) -> None:
        sp = self.client
        profile = await self.read("users.me", sp.users.me())
        if profile is None:
            return
        if sp.http.api_mode.is_business and profile.id:
            await self.read("users.get", sp.users.get(profile.id))
            await self.read(
                "playlists.list(user_id)",
                sp.playlists.list(user_id=profile.id, limit=1),
            )
        playlists = await self.read("playlists.list", sp.playlists.list(limit=2))
        await self.playlist(playlists)
        await self.read("users.following", sp.users.following(limit=1))
        await self.read("library.top_tracks", sp.library.top_tracks(limit=1))
        tracks = await self.read(
            "library.saved_tracks", sp.library.saved_tracks(limit=1)
        )
        if (
            tracks
            and tracks.items
            and tracks.items[0].track
            and tracks.items[0].track.id
        ):
            await self.read(
                "library.check_tracks",
                sp.library.check_tracks([tracks.items[0].track.id]),
            )
        await self.read("library.saved_albums", sp.library.saved_albums(limit=1))
        await self.read("library.saved_shows", sp.library.saved_shows(limit=1))
        await self.read("library.saved_episodes", sp.library.saved_episodes(limit=1))
        await self.read(
            "library.saved_audiobooks", sp.library.saved_audiobooks(limit=1)
        )
        await self.read("player.state", sp.player.state())
        await self.read("player.currently_playing", sp.player.currently_playing())
        await self.read("player.devices", sp.player.devices())
        await self.read("player.queue", sp.player.queue())
        await self.read("player.recently_played", sp.player.recently_played(limit=1))


def authentication(
    *, user: bool, profile: str
) -> tuple[SpotifyCredentials, MemoryCacheHandler]:
    credentials = SpotifyCredentials()
    if not user:
        app = credentials.model_copy(
            update={
                "access_token": None,
                "refresh_token": None,
                "token_expires_at": None,
                "token_scopes": None,
            }
        )
        return app, MemoryCacheHandler()
    if credentials.access_token or credentials.refresh_token:
        return credentials, MemoryCacheHandler()
    cache = CacheFileHandler(client_id=credentials.client_id, profile=profile)
    return credentials, MemoryCacheHandler(cache.get_cached_token())


async def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run read-only Web API checks without logging payloads."
    )
    auth = parser.add_mutually_exclusive_group(required=True)
    auth.add_argument("--app", action="store_true")
    auth.add_argument("--user", action="store_true")
    parser.add_argument("--tier", choices=("personal", "business"), default="personal")
    parser.add_argument("--profile", default="default")
    parser.add_argument("--market", default="DE")
    args = parser.parse_args()
    credentials, cache = authentication(user=args.user, profile=args.profile)
    async with SpotifyClient(
        credentials=credentials,
        cache_handler=cache,
        api_mode=ApiMode(args.tier),
        max_retries=0,
        concurrency=1,
    ) as client:
        smoke = Smoke(client, args.market)
        try:
            if args.user:
                await smoke.user()
            else:
                await smoke.app()
        except SpotifyRateLimitError as exc:
            print(f"STOP HTTP 429  retry_after={exc.retry_after}")
            return 1
        except SpotifyAuthError:
            print(
                "STOP Spotify authorization failed. Check credentials and user consent."
            )
            return 1
        except SpotifyError as exc:
            print(f"STOP {type(exc).__name__}")
            return 1
        print(f"{smoke.passed} passed  {smoke.failed} failed  {smoke.skipped} skipped")
        return int(bool(smoke.failed or smoke.skipped))


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
