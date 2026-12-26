import base64
from unittest.mock import AsyncMock

import httpx2
import pytest

from spotifyify import AccessTokenProvider, SpotifyClient
from tests.conftest import paging


@pytest.mark.asyncio
async def test_cover_upload_sends_base64_without_a_json_envelope():
    image = b"\xff\xd8\xff" + bytes(196603) + b"\xff\xd9"
    seen = []

    def respond(request):
        seen.append(request)
        return httpx2.Response(202)

    async with (
        SpotifyClient(transport=httpx2.MockTransport(respond)) as client,
        client.request_context(access_token="mock"),
    ):
        await client.playlists.upload_cover_image("mix", image)
    assert len(seen) == 1
    sent = seen[0]
    assert sent.method == "PUT"
    assert sent.url.path == "/v1/playlists/mix/images"
    assert sent.headers["Content-Type"] == "image/jpeg"
    assert len(sent.content) == 262144
    assert base64.b64decode(sent.content, validate=True) == image


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "image",
    [
        pytest.param(b"not a jpeg", id="not-jpeg"),
        pytest.param(
            b"\xff\xd8\xff" + bytes(196604) + b"\xff\xd9", id="encoded-too-large"
        ),
    ],
)
async def test_invalid_images_fail_before_authorization(image):
    async with SpotifyClient() as client:
        with pytest.raises(ValueError):
            await client.playlists.upload_cover_image("mix", image)


@pytest.mark.asyncio
async def test_public_items_use_app_access_and_allow_full_pages():
    provider = AsyncMock(spec=AccessTokenProvider)
    provider.get_access_token.return_value = "mock"

    def respond(request):
        assert request.url.path == "/v1/playlists/mix/items"
        assert request.url.params["limit"] == "100"
        return httpx2.Response(200, json=paging(items=[{"item": None}]))

    async with SpotifyClient(
        transport=httpx2.MockTransport(respond), token_provider=provider
    ) as client:
        items = [x async for x in client.playlists.iter_items("mix", limit=100)]
    assert len(items) == 1
    assert items[0].item is None
    provider.get_access_token.assert_awaited_once_with(require_user=False, scope=[])
