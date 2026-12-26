from collections.abc import AsyncIterator, Iterable

from spotifyify.http import validate_model
from spotifyify.models import (
    Audiobook,
    PagingSimplifiedAudiobook,
    PagingSimplifiedChapter,
    SimplifiedAudiobook,
    SimplifiedChapter,
)
from spotifyify.namespaces.base import Resource
from spotifyify.pagination import iter_offset_items
from spotifyify.validation import (
    market as validate_market,
    page as validate_page,
    spotify_id,
)


class Audiobooks(Resource):
    async def get(self, audiobook_id: str, *, market: str | None = None) -> Audiobook:
        book = spotify_id(audiobook_id)
        country = validate_market(market)
        data = await self._http.get(
            f"/audiobooks/{book}",
            params={"market": country} if country else None,
            require_user=False,
        )
        return validate_model(Audiobook, data)

    async def get_many(
        self, audiobook_ids: Iterable[str], *, market: str | None = None
    ) -> list[Audiobook | None]:
        return await self._get_many(
            "audiobooks",
            audiobook_ids,
            Audiobook,
            batch_size=50,
            market=validate_market(market),
        )

    async def chapters(
        self,
        audiobook_id: str,
        *,
        market: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> PagingSimplifiedChapter:
        validate_page(limit, offset)
        book = spotify_id(audiobook_id)
        country = validate_market(market)
        params: dict[str, int | str] = {"limit": limit, "offset": offset}
        if country:
            params["market"] = country
        data = await self._http.get(
            f"/audiobooks/{book}/chapters", params=params, require_user=False
        )
        return validate_model(PagingSimplifiedChapter, data)

    async def iter_chapters(
        self,
        audiobook_id: str,
        *,
        market: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> AsyncIterator[SimplifiedChapter]:
        async for chapter in iter_offset_items(
            self.chapters,
            audiobook_id=audiobook_id,
            market=market,
            limit=limit,
            offset=offset,
        ):
            yield chapter

    async def search(
        self, query: str, *, limit: int = 10, offset: int = 0, market: str | None = None
    ) -> PagingSimplifiedAudiobook:
        return await self._search(
            "audiobook",
            query,
            limit=limit,
            offset=offset,
            market=market,
            model=PagingSimplifiedAudiobook,
        )

    async def iter_search(
        self, query: str, *, limit: int = 10, offset: int = 0, market: str | None = None
    ) -> AsyncIterator[SimplifiedAudiobook]:
        async for book in self._search_pages(
            self.search, query, limit=limit, offset=offset, market=market
        ):
            yield book
