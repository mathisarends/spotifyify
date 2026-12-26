from collections.abc import AsyncIterator, Iterable
from typing import Any

from spotifyify.client import SpotifyAPIClient
from spotifyify.http import list_response, validate_model
from spotifyify.models import (
    CurrentlyPlaying,
    CursorPagingPlayHistory,
    Device,
    PlaybackState,
    PlayerQueue,
    PlayHistory,
)
from spotifyify.pagination import iter_cursor_items
from spotifyify.validation import (
    additional_types as validate_types,
    coalesce_items,
    integer as validate_integer,
    market as validate_market,
    page as validate_page,
    playback_offset as validate_offset,
    spotify_id as validate_id,
    uri as validate_uri,
)


class Player:
    def __init__(self, http: SpotifyAPIClient) -> None:
        self._http = http

    async def state(
        self,
        *,
        market: str | None = None,
        additional_types: Iterable[str] | None = None,
    ) -> PlaybackState | None:
        data = await self._http.get(
            "/me/player", params=_playback_params(market, additional_types)
        )
        return validate_model(PlaybackState, data) if data is not None else None

    async def currently_playing(
        self,
        *,
        market: str | None = None,
        additional_types: Iterable[str] | None = None,
    ) -> CurrentlyPlaying | None:
        data = await self._http.get(
            "/me/player/currently-playing",
            params=_playback_params(market, additional_types),
        )
        return validate_model(CurrentlyPlaying, data) if data is not None else None

    async def play(
        self,
        *,
        device_id: str | None = None,
        context_uri: str | None = None,
        uris: list[str] | None = None,
        offset: dict[str, Any] | None = None,
        position_ms: int | None = None,
    ) -> None:
        if device_id is not None:
            device_id = validate_id(device_id)
        if position_ms is not None:
            validate_integer("position_ms", position_ms)
        if context_uri is not None and uris is not None:
            raise ValueError("context_uri and uris are mutually exclusive")
        if context_uri is not None:
            validate_uri(context_uri, kinds=("album", "artist", "playlist"))
        if uris is not None:
            if not uris:
                raise ValueError("uris must not be empty")
            uris = [validate_uri(value) for value in coalesce_items(uris)]
        if offset is not None:
            validate_offset(offset)
        options = {
            "context_uri": context_uri,
            "uris": uris,
            "offset": offset,
            "position_ms": position_ms,
        }
        payload = {name: value for name, value in options.items() if value is not None}
        await self._http.put(
            "/me/player/play",
            params={"device_id": device_id} if device_id else None,
            payload=payload,
            retry_safe=False,
        )

    async def pause(self, *, device_id: str | None = None) -> None:
        if device_id is not None:
            device_id = validate_id(device_id)
        await self._http.put(
            "/me/player/pause",
            params={"device_id": device_id} if device_id else None,
        )

    async def skip(self, *, device_id: str | None = None) -> None:
        if device_id is not None:
            device_id = validate_id(device_id)
        await self._http.post(
            "/me/player/next",
            params={"device_id": device_id} if device_id else None,
        )

    async def previous(self, *, device_id: str | None = None) -> None:
        if device_id is not None:
            device_id = validate_id(device_id)
        await self._http.post(
            "/me/player/previous",
            params={"device_id": device_id} if device_id else None,
        )

    async def seek(self, position_ms: int, *, device_id: str | None = None) -> None:
        if device_id is not None:
            device_id = validate_id(device_id)
        validate_integer("position_ms", position_ms)
        params: dict[str, Any] = {"position_ms": position_ms}
        if device_id:
            params["device_id"] = device_id
        await self._http.put("/me/player/seek", params=params, retry_safe=False)

    async def repeat(self, state: str, *, device_id: str | None = None) -> None:
        if device_id is not None:
            device_id = validate_id(device_id)
        if state not in {"track", "context", "off"}:
            raise ValueError("repeat state must be track, context, or off")
        params: dict[str, Any] = {"state": state}
        if device_id:
            params["device_id"] = device_id
        await self._http.put("/me/player/repeat", params=params)

    async def shuffle(
        self,
        state: bool,  # noqa: FBT001 -- 0.9 public positional argument
        *,
        device_id: str | None = None,
    ) -> None:
        if device_id is not None:
            device_id = validate_id(device_id)
        if not isinstance(state, bool):
            raise ValueError("shuffle state must be a boolean")
        params: dict[str, Any] = {"state": state}
        if device_id:
            params["device_id"] = device_id
        await self._http.put("/me/player/shuffle", params=params)

    async def volume(
        self, volume_percent: int, *, device_id: str | None = None
    ) -> None:
        if device_id is not None:
            device_id = validate_id(device_id)
        validate_integer("volume_percent", volume_percent, maximum=100)
        params: dict[str, Any] = {"volume_percent": volume_percent}
        if device_id:
            params["device_id"] = device_id
        await self._http.put("/me/player/volume", params=params)

    async def queue(self) -> PlayerQueue:
        data = await self._http.get("/me/player/queue")
        return validate_model(PlayerQueue, data)

    async def add_to_queue(self, uri: str, *, device_id: str | None = None) -> None:
        if device_id is not None:
            device_id = validate_id(device_id)
        validate_uri(uri)
        params: dict[str, Any] = {"uri": uri}
        if device_id:
            params["device_id"] = device_id
        await self._http.post("/me/player/queue", params=params)

    async def transfer(self, device_id: str, *, play: bool = False) -> None:
        device_id = validate_id(device_id)
        await self._http.put(
            "/me/player",
            payload={"device_ids": [device_id], "play": play},
        )

    async def devices(self) -> list[Device]:
        data = await self._http.get("/me/player/devices")
        return [validate_model(Device, item) for item in list_response(data, "devices")]

    async def recently_played(
        self,
        *,
        limit: int = 20,
        after: int | None = None,
        before: int | None = None,
        market: str | None = None,
    ) -> CursorPagingPlayHistory:
        validate_page(limit)
        if after is not None:
            validate_integer("after", after)
        if before is not None:
            validate_integer("before", before)
        if after is not None and before is not None:
            raise ValueError("after and before are mutually exclusive")
        params: dict[str, Any] = {"limit": limit}
        market = validate_market(market)
        if market:
            params["market"] = market
        if after is not None:
            params["after"] = after
        if before is not None:
            params["before"] = before
        data = await self._http.get("/me/player/recently-played", params=params)
        return validate_model(CursorPagingPlayHistory, data)

    async def iter_recently_played(
        self,
        *,
        limit: int = 50,
        after: int | None = None,
        before: int | None = None,
        market: str | None = None,
    ) -> AsyncIterator[PlayHistory]:
        async for item in iter_cursor_items(
            self.recently_played,
            limit=limit,
            numeric=True,
            filters={"after": after, "before": before, "market": market},
        ):
            yield item


def _playback_params(
    market: str | None, additional_types: Iterable[str] | None
) -> dict[str, str] | None:
    params: dict[str, str] = {}
    market = validate_market(market)
    if market:
        params["market"] = market
    if additional_types is not None:
        params["additional_types"] = validate_types(additional_types)
    return params or None
