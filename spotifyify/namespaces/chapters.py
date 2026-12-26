from collections.abc import Iterable

from spotifyify.http import validate_model
from spotifyify.models import Chapter
from spotifyify.namespaces.base import Resource
from spotifyify.validation import market as validate_market, spotify_id


class Chapters(Resource):
    async def get(self, chapter_id: str, *, market: str | None = None) -> Chapter:
        chapter = spotify_id(chapter_id)
        country = validate_market(market)
        data = await self._http.get(
            f"/chapters/{chapter}",
            params={"market": country} if country else None,
            require_user=False,
        )
        return validate_model(Chapter, data)

    async def get_many(
        self, chapter_ids: Iterable[str], *, market: str | None = None
    ) -> list[Chapter | None]:
        return await self._get_many(
            "chapters",
            chapter_ids,
            Chapter,
            batch_size=50,
            market=validate_market(market),
        )
