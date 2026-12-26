from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from itertools import chain

from pydantic import BaseModel

from spotifyify.batching import bounded_map, chunks
from spotifyify.client import SpotifyAPIClient
from spotifyify.config import SEARCH_WINDOW
from spotifyify.exceptions import (
    SpotifyBatchError,
    SpotifyError,
    SpotifyResponseError,
    SpotifyUnsupportedOperation,
)
from spotifyify.http import list_response, validate_model
from spotifyify.models import Paging
from spotifyify.namespaces.search import Search
from spotifyify.pagination import iter_offset_items
from spotifyify.validation import coalesce_items, spotify_id, uri

_LIBRARY_KINDS = (
    "track",
    "album",
    "episode",
    "show",
    "audiobook",
    "artist",
    "user",
    "playlist",
)
_LIBRARY_BATCH_SIZE = 40


class Resource:
    def __init__(self, http: SpotifyAPIClient) -> None:
        self._http = http

    def _require_business(self, operation: str) -> None:
        if not self._http.api_mode.is_business:
            raise SpotifyUnsupportedOperation(
                f"{operation} is unavailable on Personal. "
                "Use api_mode='business' only for an app with Business access."
            )

    async def _search[T: BaseModel](
        self,
        kind: str,
        query: str,
        *,
        model: type[T],
        limit: int,
        offset: int,
        market: str | None = None,
    ) -> T:
        search = Search(self._http)
        results = await search(
            query, types=kind, limit=limit, offset=offset, market=market
        )
        return validate_model(model, getattr(results, f"{kind}s"))

    def _search_pages[T](
        self,
        fetch: Callable[..., Awaitable[Paging[T]]],
        query: str,
        *,
        limit: int,
        offset: int,
        market: str | None,
    ) -> AsyncIterator[T]:
        return iter_offset_items(
            fetch,
            limit=limit,
            offset=offset,
            query=query,
            market=market,
            max_page_size=self._http.api_mode.search_limit,
            stop_at=SEARCH_WINDOW,
        )

    async def _get_many[T: BaseModel](
        self,
        resource: str,
        ids: Iterable[str],
        model: type[T],
        *,
        batch_size: int,
        market: str | None = None,
    ) -> list[T | None]:
        values = [spotify_id(value) for value in coalesce_items(ids)]
        unique = list(dict.fromkeys(values))

        async def get_batch(batch: list[str]) -> list[T | None]:
            params = {"ids": ",".join(batch)}
            if market:
                params["market"] = market
            data = await self._http.get(
                f"/{resource}",
                params=params,
                require_user=False,
            )
            items = list_response(data, resource)
            if len(items) != len(batch):
                raise SpotifyResponseError(
                    "Batch response length does not match the requested IDs"
                )
            return [_validate_optional(model, item) for item in items]

        batches = await bounded_map(
            get_batch, chunks(unique, batch_size), concurrency=self._http.concurrency
        )
        by_id = dict(zip(unique, chain.from_iterable(batches), strict=True))
        return [by_id[value] for value in values]

    async def _library_write(
        self, kind: str | None, ids: Iterable[str], *, remove: bool = False
    ) -> None:
        values = _library_uris(kind, ids)
        action = self._http.delete if remove else self._http.put
        completed = 0
        for batch in chunks(values, _LIBRARY_BATCH_SIZE):
            try:
                await action("/me/library", params={"uris": ",".join(batch)})
            except SpotifyError as exc:
                if not completed:
                    raise
                raise SpotifyBatchError(
                    "library.remove" if remove else "library.save",
                    completed_items=completed,
                    total_items=len(values),
                    snapshot_id=None,
                ) from exc
            completed += len(batch)

    async def _library_check(self, kind: str | None, ids: Iterable[str]) -> list[bool]:
        values = _library_uris(kind, ids)
        result: list[bool] = []
        for batch in chunks(values, _LIBRARY_BATCH_SIZE):
            response = await self._http.get(
                "/me/library/contains", params={"uris": ",".join(batch)}
            )
            data = list_response(response)
            if len(data) != len(batch) or any(
                type(value) is not bool for value in data
            ):
                raise SpotifyResponseError(
                    "Contains response must have one boolean per requested item"
                )
            result.extend(data)
        return result


def _library_uris(kind: str | None, ids: Iterable[str]) -> list[str]:
    values = coalesce_items(ids)
    if kind is None:
        return [uri(value, kinds=_LIBRARY_KINDS) for value in values]
    return [f"spotify:{kind}:{spotify_id(value)}" for value in values]


def _validate_optional[T: BaseModel](model: type[T], item: object) -> T | None:
    if item is None:
        return None
    return validate_model(model, item)
