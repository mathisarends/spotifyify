from collections.abc import AsyncIterator

from spotifyify.exceptions import SpotifyResponseError
from spotifyify.http import list_response, object_response, validate_model
from spotifyify.models import Category, Paging
from spotifyify.namespaces.base import Resource
from spotifyify.pagination import iter_offset_items
from spotifyify.validation import page as validate_page, spotify_id


class Browse(Resource):
    async def categories(
        self, *, locale: str | None = None, limit: int = 20, offset: int = 0
    ) -> Paging[Category]:
        self._require_business("Browse categories")
        validate_page(limit, offset)
        params: dict[str, str | int] = {"limit": limit, "offset": offset}
        if locale:
            params["locale"] = locale
        data = await self._http.get(
            "/browse/categories", params=params, require_user=False
        )
        return validate_model(Paging[Category], object_response(data).get("categories"))

    async def iter_categories(
        self, *, locale: str | None = None, limit: int = 50, offset: int = 0
    ) -> AsyncIterator[Category]:
        async for category in iter_offset_items(
            self.categories, locale=locale, limit=limit, offset=offset
        ):
            yield category

    async def category(
        self, category_id: str, *, locale: str | None = None
    ) -> Category:
        self._require_business("Browse category")
        category = spotify_id(category_id)
        data = await self._http.get(
            f"/browse/categories/{category}",
            params={"locale": locale} if locale else None,
            require_user=False,
        )
        return validate_model(Category, data)

    async def markets(self) -> list[str]:
        self._require_business("Available markets")
        data = await self._http.get("/markets", require_user=False)
        markets = list_response(data, "markets")
        if any(not isinstance(value, str) for value in markets):
            raise SpotifyResponseError("Expected market codes in markets")
        return markets
