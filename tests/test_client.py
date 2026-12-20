import json
import unittest
from unittest.mock import AsyncMock

import httpx2
from pydantic import BaseModel

from spotifyify import AccessTokenProvider, SpotifyClientClosedError
from spotifyify.client import SpotifyClient
from spotifyify.http import RequestContext


class RecordingHandler:
    def __init__(self, response: httpx2.Response) -> None:
        self._response = response
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self._response


class TestSpotifyClient(unittest.IsolatedAsyncioTestCase):
    def _make_client(
        self, response: httpx2.Response | None = None
    ) -> tuple[SpotifyClient, AsyncMock, RecordingHandler]:
        token_provider = AsyncMock(spec=AccessTokenProvider)
        token_provider.get_access_token.return_value = "fake-token"
        handler = RecordingHandler(response or httpx2.Response(200, json={}))
        self.context = RequestContext()
        client = SpotifyClient(
            token_provider=token_provider,
            scopes=["user-read-playback-state"],
            base_url="https://api.spotify.com/v1",
            context=self.context,
            transport=httpx2.MockTransport(handler),
        )
        self.addAsyncCleanup(client.close)
        return client, token_provider, handler

    async def test_open_prepares_client_for_requests(self):
        client, _, handler = self._make_client()

        await client.open()
        await client.get("/me")

        self.assertEqual(str(handler.requests[0].url), "https://api.spotify.com/v1/me")

    async def test_close_rejects_later_requests(self):
        client, token_provider, handler = self._make_client()

        await client.close()

        with self.assertRaisesRegex(SpotifyClientClosedError, "client is closed"):
            await client.get("/me")
        with self.assertRaises(RuntimeError):
            await client.open()
        self.assertEqual(handler.requests, [])
        token_provider.get_access_token.assert_not_awaited()

    async def test_context_manager_closes_client(self):
        client, _, handler = self._make_client()

        async with client:
            await client.get("/me")

        with self.assertRaises(SpotifyClientClosedError):
            await client.get("/me")
        self.assertEqual(len(handler.requests), 1)

    async def test_get_adds_token_serializes_params_and_parses_response(self):
        client, token_provider, handler = self._make_client(
            httpx2.Response(200, json={"tracks": []})
        )

        result = await client.get(
            "/tracks",
            params={"offset": None, "limit": 5},
            require_user=False,
            headers={"X-Test": "value"},
        )

        self.assertEqual(result, {"tracks": []})
        token_provider.get_access_token.assert_awaited_once_with(
            require_user=False,
            scope=["user-read-playback-state"],
        )
        sent = handler.requests[0]
        self.assertEqual(sent.method, "GET")
        self.assertEqual(sent.url.path, "/v1/tracks")
        self.assertEqual(dict(sent.url.params), {"limit": "5"})
        self.assertEqual(sent.headers["Authorization"], "Bearer fake-token")
        self.assertEqual(sent.headers["X-Test"], "value")
        self.assertEqual(sent.content, b"")

    async def test_post_sends_serialized_payload(self):
        class Payload(BaseModel):
            name: str
            description: str | None = None

        client, _, handler = self._make_client(httpx2.Response(204))

        await client.post("/playlists", payload=Payload(name="test"))

        sent = handler.requests[0]
        self.assertEqual(sent.method, "POST")
        self.assertEqual(sent.url.path, "/v1/playlists")
        self.assertEqual(sent.headers["Authorization"], "Bearer fake-token")
        self.assertEqual(json.loads(sent.content), {"name": "test"})

    async def test_request_uses_context_access_token_without_provider(self):
        client, token_provider, handler = self._make_client(
            httpx2.Response(200, json={"ok": True})
        )
        self.context.access_token.set("user-token")

        result = await client.get("/me", require_user=False)

        self.assertEqual(result, {"ok": True})
        token_provider.get_access_token.assert_not_awaited()
        self.assertEqual(
            handler.requests[0].headers["Authorization"], "Bearer user-token"
        )
