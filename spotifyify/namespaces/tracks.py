from collections.abc import AsyncIterator, Iterable

from spotifyify.http import validate_model
from spotifyify.models import (
    PagingTrack,
    Track,
)
from spotifyify.namespaces.base import Resource
from spotifyify.validation import market as validate_market, spotify_id as validate_id


class Tracks(Resource):
    async def search(
        self, query: str, *, limit: int = 10, offset: int = 0, market: str | None = None
    ) -> PagingTrack:
        return await self._search(
            "track", query, limit=limit, offset=offset, market=market, model=PagingTrack
        )

    find = search

    async def get(self, track_id: str, *, market: str | None = None) -> Track:
        market = validate_market(market)
        track_id = validate_id(track_id)
        data = await self._http.get(
            f"/tracks/{track_id}",
            params={"market": market} if market else None,
            require_user=False,
        )
        return validate_model(Track, data)

    async def get_many(
        self, track_ids: Iterable[str], *, market: str | None = None
    ) -> list[Track | None]:
        market = validate_market(market)
        return await self._get_many(
            "tracks",
            track_ids,
            Track,
            batch_size=self._http.api_mode.track_batch_size,
            market=market,
        )

    async def iter_search(
        self, query: str, *, limit: int = 10, offset: int = 0, market: str | None = None
    ) -> AsyncIterator[Track]:
        async for item in self._search_pages(
            self.search, query, limit=limit, offset=offset, market=market
        ):
            yield item
