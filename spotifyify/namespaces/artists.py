from collections.abc import AsyncIterator, Iterable
from typing import Any
from warnings import deprecated

from spotifyify.http import list_response, validate_model
from spotifyify.models import (
    Artist,
    ArtistDiscographyAlbum,
    PagingArtist,
    PagingArtistDiscographyAlbum,
    Track,
)
from spotifyify.namespaces.base import Resource
from spotifyify.pagination import iter_offset_items
from spotifyify.validation import (
    coalesce_csv,
    market as validate_market,
    page as validate_page,
    spotify_id as validate_id,
)

_DISCOGRAPHY_PAGE_SIZE = 10


class Artists(Resource):
    async def search(
        self, query: str, *, limit: int = 10, offset: int = 0, market: str | None = None
    ) -> PagingArtist:
        return await self._search(
            "artist",
            query,
            limit=limit,
            offset=offset,
            market=market,
            model=PagingArtist,
        )

    find = search

    async def get(self, artist_id: str) -> Artist:
        artist_id = validate_id(artist_id)
        data = await self._http.get(f"/artists/{artist_id}", require_user=False)
        return validate_model(Artist, data)

    async def get_many(self, artist_ids: Iterable[str]) -> list[Artist | None]:
        return await self._get_many("artists", artist_ids, Artist, batch_size=50)

    async def top_tracks(self, artist_id: str, *, market: str = "US") -> list[Track]:
        artist_id = validate_id(artist_id)
        market = validate_market(market) or "US"
        self._require_business("Artist top tracks")
        data = await self._http.get(
            f"/artists/{artist_id}/top-tracks",
            params={"market": market},
            require_user=False,
        )
        return [validate_model(Track, item) for item in list_response(data, "tracks")]

    async def albums(
        self,
        artist_id: str,
        *,
        include_groups: str | None = None,
        market: str | None = None,
        limit: int = _DISCOGRAPHY_PAGE_SIZE,
        offset: int = 0,
    ) -> PagingArtistDiscographyAlbum:
        validate_page(limit, offset, maximum=_DISCOGRAPHY_PAGE_SIZE)
        artist_id = validate_id(artist_id)
        market = validate_market(market)
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if include_groups is not None:
            groups = coalesce_csv(include_groups.split(","))
            if set(groups.split(",")) - {
                "album",
                "single",
                "appears_on",
                "compilation",
            }:
                raise ValueError("Invalid artist album group")
            params["include_groups"] = groups
        if market:
            params["market"] = market
        data = await self._http.get(
            f"/artists/{artist_id}/albums", params=params, require_user=False
        )
        return validate_model(PagingArtistDiscographyAlbum, data)

    @deprecated(
        "Spotify retired the Related Artists endpoint for most apps in "
        "November 2024; this call will likely fail with a 404."
    )
    async def related(self, artist_id: str) -> list[Artist]:
        artist_id = validate_id(artist_id)
        self._require_business("Related artists")
        data = await self._http.get(
            f"/artists/{artist_id}/related-artists", require_user=False
        )
        return [validate_model(Artist, item) for item in list_response(data, "artists")]

    async def iter_search(
        self, query: str, *, limit: int = 10, offset: int = 0, market: str | None = None
    ) -> AsyncIterator[Artist]:
        async for item in self._search_pages(
            self.search, query, limit=limit, offset=offset, market=market
        ):
            yield item

    async def iter_albums(
        self,
        artist_id: str,
        *,
        limit: int = _DISCOGRAPHY_PAGE_SIZE,
        offset: int = 0,
        **kwargs: Any,
    ) -> AsyncIterator[ArtistDiscographyAlbum]:
        async for item in iter_offset_items(
            self.albums,
            limit=limit,
            offset=offset,
            artist_id=artist_id,
            max_page_size=_DISCOGRAPHY_PAGE_SIZE,
            **kwargs,
        ):
            yield item
