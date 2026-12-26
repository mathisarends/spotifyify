from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from typing import Any
from urllib.parse import parse_qs, urlparse

from spotifyify.exceptions import SpotifyResponseError
from spotifyify.models import CursorPaging, Paging
from spotifyify.validation import page as validate_page

_CURSOR_KEYS = frozenset({"after", "before"})


async def iter_offset_items[T](
    fetch: Callable[..., Awaitable[Paging[T]]],
    *,
    limit: int = 50,
    offset: int = 0,
    max_page_size: int = 50,
    stop_at: int | None = None,
    **kwargs: Any,
) -> AsyncIterator[T]:
    validate_page(limit, offset, maximum=max_page_size)
    while stop_at is None or offset < stop_at:
        page_size = min(limit, stop_at - offset) if stop_at is not None else limit
        response = await fetch(limit=page_size, offset=offset, **kwargs)
        for item in response.items or []:
            yield item
        if not response.next:
            return
        offset = _next_offset(response.next, current=offset, limit=response.limit)


async def iter_cursor_items[T](
    fetch: Callable[..., Awaitable[CursorPaging[T]]],
    *,
    limit: int = 50,
    numeric: bool = False,
    filters: Mapping[str, Any],
) -> AsyncIterator[T]:
    validate_page(limit)
    visited: set[str] = set()
    unchanged = {
        key: value for key, value in filters.items() if key not in _CURSOR_KEYS
    }
    response = await fetch(limit=limit, **filters)
    while True:
        for item in response.items or []:
            yield item
        if not response.next:
            return
        if response.next in visited:
            raise SpotifyResponseError("Cursor pagination did not advance")
        visited.add(response.next)
        cursor = _next_cursor(response.next, numeric=numeric)
        response = await fetch(limit=limit, **unchanged, **cursor)


def _next_offset(next_url: str, *, current: int, limit: int) -> int:
    query = parse_qs(urlparse(next_url).query)
    try:
        offset = int(query.get("offset", [current + limit])[0])
    except (ValueError, TypeError) as exc:
        raise SpotifyResponseError("Invalid pagination offset") from exc
    if offset <= current:
        raise SpotifyResponseError("Pagination did not advance")
    return offset


def _next_cursor(next_url: str, *, numeric: bool) -> dict[str, int | str]:
    query = parse_qs(urlparse(next_url).query)
    cursors = {key: values[0] for key, values in query.items() if key in _CURSOR_KEYS}
    if len(cursors) != 1:
        raise SpotifyResponseError("Expected one cursor in the next-page URL")
    convert: Callable[[str], int | str] = int if numeric else str
    try:
        return {key: convert(value) for key, value in cursors.items()}
    except ValueError as exc:
        raise SpotifyResponseError("Invalid numeric pagination cursor") from exc
