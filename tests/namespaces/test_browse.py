import httpx2
import pytest

from spotifyify import ApiMode, Category, SpotifyClient, SpotifyUnsupportedOperation
from tests.conftest import paging


@pytest.mark.asyncio
async def test_business_categories_and_markets():
    category = {"href": "test", "icons": [], "id": "jazz", "name": "Jazz"}

    def respond(request):
        if request.url.path == "/v1/markets":
            return httpx2.Response(200, json={"markets": ["DE", "GB"]})
        assert request.url.params["locale"] == "de_DE"
        if request.url.path == "/v1/browse/categories":
            return httpx2.Response(200, json={"categories": paging(items=[category])})
        assert request.url.path == "/v1/browse/categories/jazz"
        return httpx2.Response(200, json=category)

    async with (
        SpotifyClient(
            api_mode=ApiMode.BUSINESS, transport=httpx2.MockTransport(respond)
        ) as client,
        client.request_context(access_token="mock"),
    ):
        browse = client.browse
        result = [item async for item in browse.iter_categories(locale="de_DE")]
        detail = await browse.category("jazz", locale="de_DE")
        markets = await browse.markets()
    assert isinstance(detail, Category)
    assert result == [detail]
    assert markets == ["DE", "GB"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "operation",
    [
        lambda client: client.browse.categories(),
        lambda client: client.browse.category("jazz"),
        lambda client: client.browse.markets(),
        lambda client: client.playlists.create("test", user_id="other"),
        lambda client: client.playlists.list(user_id="other"),
        lambda client: client.artists.top_tracks("artist"),
    ],
)
async def test_personal_fails_locally_for_business_operations(operation):
    async with SpotifyClient() as client:
        with pytest.raises(SpotifyUnsupportedOperation, match="Business"):
            await operation(client)
