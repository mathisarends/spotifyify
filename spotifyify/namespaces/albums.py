import warnings
from collections.abc import AsyncIterator, Iterable
from typing import Any

from spotifyify.http import validate_model
from spotifyify.models import (
    Album,
    PagingSimplifiedAlbum,
    PagingSimplifiedTrack,
    SimplifiedAlbum,
    SimplifiedTrack,
)
from spotifyify.namespaces.base import Resource
from spotifyify.pagination import iter_offset_items
from spotifyify.validation import (
    market as validate_market,
    page as validate_page,
    spotify_id as validate_id,
)


class Albums(Resource):
    async def search(
        self, query: str, *, limit: int = 10, offset: int = 0, market: str | None = None
    ) -> PagingSimplifiedAlbum:
        return await self._search(
            "album",
            query,
            limit=limit,
            offset=offset,
            market=market,
            model=PagingSimplifiedAlbum,
        )

    find = search

    async def get(self, album_id: str, *, market: str | None = None) -> Album:
        album_id = validate_id(album_id)
        market = validate_market(market)
        data = await self._http.get(
            f"/albums/{album_id}",
            params={"market": market} if market else None,
            require_user=False,
        )
        return validate_model(Album, data)

    async def get_many(
        self, album_ids: Iterable[str], *, market: str | None = None
    ) -> list[Album | None]:
        market = validate_market(market)
        return await self._get_many(
            "albums", album_ids, Album, batch_size=20, market=market
        )

    async def tracks(
        self,
        album_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
        market: str | None = None,
    ) -> PagingSimplifiedTrack:
        validate_page(limit, offset)
        album_id = validate_id(album_id)
        market = validate_market(market)
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if market:
            params["market"] = market
        data = await self._http.get(
            f"/albums/{album_id}/tracks", params=params, require_user=False
        )
        return validate_model(PagingSimplifiedTrack, data)

    async def new_releases(
        self,
        *,
        country: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> PagingSimplifiedAlbum:
        validate_page(limit, offset)
        country = validate_market(country)
        self._require_business("New releases")
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if country:
            warnings.warn(
                "Spotify no longer lists country for new releases. The SDK ignores it.",
                DeprecationWarning,
                stacklevel=2,
            )
        data = await self._http.get(
            "/browse/new-releases", params=params, require_user=False
        )
        albums = data.get("albums", {}) if isinstance(data, dict) else {}
        return validate_model(PagingSimplifiedAlbum, albums)

    async def iter_search(
        self, query: str, *, limit: int = 10, offset: int = 0, market: str | None = None
    ) -> AsyncIterator[SimplifiedAlbum]:
        async for item in self._search_pages(
            self.search, query, limit=limit, offset=offset, market=market
        ):
            yield item

    async def iter_tracks(
        self, album_id: str, *, limit: int = 50, offset: int = 0, **kwargs: Any
    ) -> AsyncIterator[SimplifiedTrack]:
        async for item in iter_offset_items(
            self.tracks, limit=limit, offset=offset, album_id=album_id, **kwargs
        ):
            yield item
