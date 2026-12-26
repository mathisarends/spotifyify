from collections.abc import AsyncIterator, Iterable

from spotifyify.http import validate_model
from spotifyify.models import Episode, PagingSimplifiedEpisode, SimplifiedEpisode
from spotifyify.namespaces.base import Resource
from spotifyify.validation import market as validate_market, spotify_id as validate_id


class Episodes(Resource):
    async def search(
        self, query: str, *, limit: int = 10, offset: int = 0, market: str | None = None
    ) -> PagingSimplifiedEpisode:
        return await self._search(
            "episode",
            query,
            limit=limit,
            offset=offset,
            market=market,
            model=PagingSimplifiedEpisode,
        )

    find = search

    async def get(self, episode_id: str, *, market: str | None = None) -> Episode:
        episode_id = validate_id(episode_id)
        market = validate_market(market)
        data = await self._http.get(
            f"/episodes/{episode_id}",
            params={"market": market} if market else None,
            require_user=False,
        )
        return validate_model(Episode, data)

    async def get_many(
        self, episode_ids: Iterable[str], *, market: str | None = None
    ) -> list[Episode | None]:
        market = validate_market(market)
        return await self._get_many(
            "episodes", episode_ids, Episode, batch_size=50, market=market
        )

    async def iter_search(
        self, query: str, *, limit: int = 10, offset: int = 0, market: str | None = None
    ) -> AsyncIterator[SimplifiedEpisode | None]:
        async for item in self._search_pages(
            self.search, query, limit=limit, offset=offset, market=market
        ):
            yield item
