from collections.abc import Iterable
from typing import Any, Literal

from spotifyify.client import SpotifyAPIClient
from spotifyify.config import SEARCH_WINDOW
from spotifyify.exceptions import SpotifyResponseError
from spotifyify.http import validate_model
from spotifyify.models import SearchResults, SearchType
from spotifyify.validation import (
    coalesce_items,
    market as validate_market,
    page as validate_page,
)


class Search:
    def __init__(self, http: SpotifyAPIClient) -> None:
        self._http = http

    async def __call__(
        self,
        query: str,
        *,
        types: Iterable[SearchType | str] | str = SearchType.TRACK,
        market: str | None = None,
        limit: int = 10,
        offset: int = 0,
        best_match: bool = False,
        include_external: Literal["audio"] | None = None,
    ) -> SearchResults:
        validate_page(limit, offset, maximum=self._http.api_mode.search_limit)
        if offset + limit > SEARCH_WINDOW:
            raise ValueError(f"Search offset + limit must not exceed {SEARCH_WINDOW}")
        if not isinstance(query, str) or not query.strip():
            raise ValueError("Search query must not be empty")
        kinds = _search_types(types)
        market = validate_market(market)
        if not isinstance(best_match, bool):
            raise ValueError("best_match must be a boolean")
        params: dict[str, Any] = {
            "q": query,
            "type": ",".join(kinds),
            "limit": limit,
            "offset": offset,
        }
        if market:
            params["market"] = market
        if best_match:
            params["best_match"] = True
        if include_external is not None:
            if include_external != "audio":
                raise ValueError("include_external must be audio")
            params["include_external"] = include_external
        data = await self._http.get("/search", params=params, require_user=False)
        results = validate_model(SearchResults, data)
        for kind in kinds:
            if getattr(results, f"{kind}s") is None:
                raise SpotifyResponseError(f"Missing {kind}s in search response")
        return results


def _search_types(types: Iterable[SearchType | str] | str) -> list[SearchType]:
    values = types.split(",") if isinstance(types, str) else types
    kinds = [SearchType(value) for value in coalesce_items(values)]
    if not kinds:
        raise ValueError("Choose at least one search type")
    return list(dict.fromkeys(kinds))
