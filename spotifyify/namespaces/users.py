from collections.abc import AsyncIterator, Iterable

from spotifyify.http import object_response, validate_model
from spotifyify.models import Artist, CursorPagingSimplifiedArtist, PublicUser, User
from spotifyify.namespaces.base import Resource
from spotifyify.pagination import iter_cursor_items
from spotifyify.validation import page as validate_page, spotify_id as validate_id


class Users(Resource):
    async def me(self) -> User:
        data = await self._http.get("/me")
        return validate_model(User, data)

    async def get(self, user_id: str) -> PublicUser:
        user_id = validate_id(user_id)
        self._require_business("Other user profiles")
        data = await self._http.get(f"/users/{user_id}", require_user=False)
        return validate_model(PublicUser, data)

    async def following(
        self,
        *,
        type: str = "artist",
        limit: int = 20,
        after: str | None = None,
    ) -> CursorPagingSimplifiedArtist:
        validate_page(limit)
        if type != "artist":
            raise ValueError("following supports only type=artist")
        params: dict[str, str | int] = {"type": type, "limit": limit}
        if after:
            params["after"] = after
        data = await self._http.get("/me/following", params=params)
        artists = object_response(object_response(data).get("artists"))
        return validate_model(CursorPagingSimplifiedArtist, artists)

    async def follow(self, type: str, ids: Iterable[str]) -> None:
        if type not in {"artist", "user"}:
            raise ValueError("type must be artist or user")
        await self._library_write(type, ids)

    async def unfollow(self, type: str, ids: Iterable[str]) -> None:
        if type not in {"artist", "user"}:
            raise ValueError("type must be artist or user")
        await self._library_write(type, ids, remove=True)

    async def check_following(self, type: str, ids: Iterable[str]) -> list[bool]:
        if type not in {"artist", "user"}:
            raise ValueError("type must be artist or user")
        return await self._library_check(type, ids)

    async def iter_following(
        self, *, type: str = "artist", limit: int = 50, after: str | None = None
    ) -> AsyncIterator[Artist]:
        async for item in iter_cursor_items(
            self.following,
            limit=limit,
            numeric=False,
            filters={"type": type, "after": after},
        ):
            yield item
