import base64
import builtins
from collections.abc import AsyncIterator, Iterable, Sequence
from enum import StrEnum
from typing import Any, Protocol, overload

from spotifyify.batching import chunks
from spotifyify.client import SpotifyAPIClient
from spotifyify.exceptions import SpotifyBatchError, SpotifyError, SpotifyResponseError
from spotifyify.http import list_response, object_response, validate_model
from spotifyify.models import (
    Image,
    PagingPlaylist,
    PagingPlaylistTrack,
    Playlist,
    PlaylistDetailsProjection,
    PlaylistItem,
    PlaylistProjection,
    SimplifiedPlaylist,
)
from spotifyify.namespaces.base import Resource
from spotifyify.pagination import iter_offset_items
from spotifyify.validation import (
    additional_types as validate_types,
    coalesce_items,
    integer as validate_integer,
    market as validate_market,
    page as validate_page,
    spotify_id as validate_id,
    uri as validate_uri,
)

_MAX_ITEMS_PER_REQUEST = 100
_MAX_COVER_BYTES = 256 * 1024


class _PlaylistWrite(StrEnum):
    ADD = "add"
    REPLACE = "replace"
    REMOVE = "remove"


class _PlaylistClient(Protocol):
    @property
    def http(self) -> SpotifyAPIClient:
        """Expose the API client used by the original Playlists(client) constructor."""
        ...


class Playlists(Resource):
    def __init__(
        self,
        http: SpotifyAPIClient | _PlaylistClient | None = None,
        *,
        client: _PlaylistClient | None = None,
    ) -> None:
        super().__init__(_playlist_http(http, client))

    async def search(
        self, query: str, *, limit: int = 10, offset: int = 0, market: str | None = None
    ) -> PagingPlaylist:
        return await self._search(
            "playlist",
            query,
            limit=limit,
            offset=offset,
            market=market,
            model=PagingPlaylist,
        )

    find = search

    @overload
    async def get(
        self,
        playlist_id: str,
        *,
        market: str | None = None,
        fields: None = None,
        additional_types: Iterable[str] | None = None,
    ) -> Playlist: ...

    @overload
    async def get(
        self,
        playlist_id: str,
        *,
        market: str | None = None,
        fields: str,
        additional_types: Iterable[str] | None = None,
    ) -> PlaylistDetailsProjection: ...

    async def get(
        self,
        playlist_id: str,
        *,
        market: str | None = None,
        fields: str | None = None,
        additional_types: Iterable[str] | None = None,
    ) -> Playlist | PlaylistDetailsProjection:
        playlist_id = validate_id(playlist_id)
        params = _read_params(market, fields, additional_types)
        data = await self._http.get(
            f"/playlists/{playlist_id}", params=params or None, require_user=False
        )
        return validate_model(
            PlaylistDetailsProjection if fields is not None else Playlist, data
        )

    async def list(
        self,
        *,
        user_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> PagingPlaylist:
        validate_page(limit, offset)
        if user_id is not None:
            user_id = validate_id(user_id)
        if user_id:
            self._require_business("Other users playlists")
            path = f"/users/{user_id}/playlists"
        else:
            path = "/me/playlists"
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        data = await self._http.get(path, params=params, require_user=user_id is None)
        return validate_model(PagingPlaylist, data)

    @overload
    async def items(
        self,
        playlist_id: str,
        *,
        fields: None = None,
        market: str | None = None,
        limit: int = 20,
        offset: int = 0,
        additional_types: Iterable[str] | None = None,
    ) -> PagingPlaylistTrack: ...

    @overload
    async def items(
        self,
        playlist_id: str,
        *,
        fields: str,
        market: str | None = None,
        limit: int = 20,
        offset: int = 0,
        additional_types: Iterable[str] | None = None,
    ) -> PlaylistProjection: ...

    async def items(
        self,
        playlist_id: str,
        *,
        market: str | None = None,
        fields: str | None = None,
        limit: int = 20,
        offset: int = 0,
        additional_types: Iterable[str] | None = None,
    ) -> PagingPlaylistTrack | PlaylistProjection:
        validate_page(limit, offset, maximum=_MAX_ITEMS_PER_REQUEST)
        playlist_id = validate_id(playlist_id)
        params = _read_params(market, fields, additional_types)
        params.update(limit=limit, offset=offset)
        data = await self._http.get(
            f"/playlists/{playlist_id}/items",
            params=params,
            require_user=False,
        )
        return validate_model(
            PlaylistProjection if fields is not None else PagingPlaylistTrack, data
        )

    tracks = items

    async def create(
        self,
        name: str,
        *,
        public: bool = False,
        collaborative: bool = False,
        description: str = "",
        user_id: str | None = None,
    ) -> Playlist:
        if user_id is not None:
            user_id = validate_id(user_id)
        if not name.strip():
            raise ValueError("Playlist name must not be empty")
        # smelt: ignore-next[modeling/mutually-exclusive-boolean-parameters] -- separate Web API payload fields
        if public and collaborative:
            raise ValueError("Collaborative playlists must be private")
        path = "/me/playlists"
        if user_id is not None:
            self._require_business("Creating a playlist for a supplied user_id")
            path = f"/users/{user_id}/playlists"
        data = await self._http.post(
            path,
            payload={
                "name": name,
                "public": public,
                "collaborative": collaborative,
                "description": description,
            },
        )
        return validate_model(Playlist, data)

    async def update(
        self,
        playlist_id: str,
        *,
        name: str | None = None,
        public: bool | None = None,
        collaborative: bool | None = None,
        description: str | None = None,
    ) -> None:
        playlist_id = validate_id(playlist_id)
        if all(value is None for value in (name, public, collaborative, description)):
            raise ValueError("Supply at least one playlist detail to update")
        if public and collaborative:
            raise ValueError("Collaborative playlists must be private")
        payload: dict[str, Any] = {}
        if name is not None:
            if not name.strip():
                raise ValueError("Playlist name must not be empty")
            payload["name"] = name
        if public is not None:
            payload["public"] = public
        if collaborative is not None:
            payload["collaborative"] = collaborative
        if description is not None:
            payload["description"] = description
        await self._http.put(f"/playlists/{playlist_id}", payload=payload)

    async def add(
        self, playlist_id: str, uris: Iterable[str], *, position: int | None = None
    ) -> str | None:
        playlist_id = validate_id(playlist_id)
        if position is not None:
            validate_integer("position", position)
        values = [validate_uri(value) for value in coalesce_items(uris)]
        return await self._write_batches(
            _PlaylistWrite.ADD, playlist_id, values, position=position
        )

    async def replace(self, playlist_id: str, uris: Iterable[str]) -> str | None:
        playlist_id = validate_id(playlist_id)
        values = [validate_uri(value) for value in coalesce_items(uris)]
        return await self._write_batches(_PlaylistWrite.REPLACE, playlist_id, values)

    async def remove(
        self, playlist_id: str, uris: Iterable[str], *, snapshot_id: str | None = None
    ) -> str | None:
        playlist_id = validate_id(playlist_id)
        if snapshot_id is not None:
            _validate_snapshot(snapshot_id)
        values = [validate_uri(value) for value in coalesce_items(uris)]
        return await self._write_batches(
            _PlaylistWrite.REMOVE, playlist_id, values, snapshot_id=snapshot_id
        )

    async def reorder(
        self,
        playlist_id: str,
        *,
        range_start: int,
        insert_before: int,
        range_length: int = 1,
        snapshot_id: str | None = None,
    ) -> str | None:
        playlist_id = validate_id(playlist_id)
        if snapshot_id is not None:
            _validate_snapshot(snapshot_id)
        validate_integer("range_start", range_start)
        validate_integer("insert_before", insert_before)
        validate_integer("range_length", range_length, minimum=1)
        payload: dict[str, Any] = {
            "range_start": range_start,
            "insert_before": insert_before,
            "range_length": range_length,
        }
        if snapshot_id:
            payload["snapshot_id"] = snapshot_id
        data = await self._http.put(
            f"/playlists/{playlist_id}/items", payload=payload, retry_safe=False
        )
        return data.get("snapshot_id") if isinstance(data, dict) else None

    async def cover_image(self, playlist_id: str) -> builtins.list[Image]:
        playlist_id = validate_id(playlist_id)
        data = await self._http.get(
            f"/playlists/{playlist_id}/images", require_user=False
        )
        return [validate_model(Image, item) for item in list_response(data)]

    async def upload_cover_image(self, playlist_id: str, jpeg: bytes) -> None:
        playlist_id = validate_id(playlist_id)
        if not isinstance(jpeg, bytes):
            raise TypeError("Pass JPEG bytes without Base64 encoding")
        if not jpeg.startswith(b"\xff\xd8\xff") or not jpeg.endswith(b"\xff\xd9"):
            raise ValueError("Expected JPEG image data")
        if len(jpeg) > _MAX_COVER_BYTES * 3 // 4:
            raise ValueError("Base64-encoded cover must not exceed 256 KiB")
        await self._http.put(
            f"/playlists/{playlist_id}/images",
            content=base64.b64encode(jpeg),
            headers={"Content-Type": "image/jpeg"},
        )

    async def _write_batches(
        self,
        operation: _PlaylistWrite,
        playlist_id: str,
        values: Sequence[str],
        *,
        position: int | None = None,
        snapshot_id: str | None = None,
    ) -> str | None:
        batches = chunks(values, _MAX_ITEMS_PER_REQUEST)
        if operation == _PlaylistWrite.REPLACE and not batches:
            batches = [[]]
        completed = 0
        snapshot = snapshot_id
        path = f"/playlists/{playlist_id}/items"
        for index, batch in enumerate(batches):
            payload: dict[str, Any] = {"uris": batch}
            if operation == _PlaylistWrite.REMOVE:
                payload = {"items": [{"uri": value} for value in batch]}
                if snapshot:
                    payload["snapshot_id"] = snapshot
                action = self._http.delete
            elif operation == _PlaylistWrite.REPLACE and index == 0:
                action = self._http.put
            else:
                action = self._http.post
                if position is not None:
                    payload["position"] = position + completed
            try:
                data = await action(path, payload=payload)
                response = object_response(data)
                next_snapshot = response.get("snapshot_id")
                if not isinstance(next_snapshot, str) or not next_snapshot:
                    raise SpotifyResponseError(
                        "Playlist write response is missing snapshot_id"
                    )
                snapshot = next_snapshot
            except SpotifyError as exc:
                if completed:
                    raise SpotifyBatchError(
                        operation,
                        completed_items=completed,
                        total_items=len(values),
                        snapshot_id=snapshot,
                    ) from exc
                raise
            completed += len(batch)
        return snapshot

    async def iter_search(
        self, query: str, *, limit: int = 10, offset: int = 0, market: str | None = None
    ) -> AsyncIterator[SimplifiedPlaylist | None]:
        async for item in self._search_pages(
            self.search, query, limit=limit, offset=offset, market=market
        ):
            yield item

    async def iter_items(
        self,
        playlist_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
        market: str | None = None,
        additional_types: Iterable[str] | None = None,
    ) -> AsyncIterator[PlaylistItem]:
        types = (
            coalesce_items(additional_types) if additional_types is not None else None
        )
        async for item in iter_offset_items(
            self.items,
            limit=limit,
            offset=offset,
            max_page_size=_MAX_ITEMS_PER_REQUEST,
            playlist_id=playlist_id,
            market=market,
            additional_types=types,
        ):
            yield item

    async def iter_list(
        self, *, limit: int = 50, offset: int = 0, **kwargs: Any
    ) -> AsyncIterator[SimplifiedPlaylist | None]:
        async for item in iter_offset_items(
            self.list, limit=limit, offset=offset, **kwargs
        ):
            yield item


def _playlist_http(
    http: SpotifyAPIClient | _PlaylistClient | None, client: _PlaylistClient | None
) -> SpotifyAPIClient:
    if http is None and client is not None:
        return client.http
    if http is None or client is not None:
        raise TypeError("Pass one HTTP or Spotify client")
    if isinstance(http, SpotifyAPIClient):
        return http
    return http.http


def _read_params(
    market: str | None, fields: str | None, additional_types: Iterable[str] | None
) -> dict[str, str | int]:
    params: dict[str, str | int] = {}
    market = validate_market(market)
    if market:
        params["market"] = market
    if fields is not None:
        if not fields.strip():
            raise ValueError("Playlist fields must not be empty")
        params["fields"] = fields
    if additional_types is not None:
        params["additional_types"] = validate_types(additional_types)
    return params


def _validate_snapshot(value: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("snapshot_id must be a nonempty string")
