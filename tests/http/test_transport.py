import asyncio
import unittest
from datetime import UTC
from unittest.mock import AsyncMock, patch

import httpx2

from spotifyify.http import (
    HttpMethod,
    HttpRequest,
    HttpTransport,
    RequestContext,
    RetryPolicy,
)


class RecordingHandler:
    def __init__(self, *responses: httpx2.Response) -> None:
        self._responses = list(responses)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self._responses.pop(0)


class TestHttpTransport(unittest.IsolatedAsyncioTestCase):
    def _make_transport(
        self,
        handler: RecordingHandler,
        *,
        context: RequestContext | None = None,
        **policy_kwargs,
    ) -> HttpTransport:
        transport = HttpTransport(
            base_url="https://api.spotify.com/v1",
            timeout_seconds=10.0,
            retry_policy=RetryPolicy(**policy_kwargs),
            context=context,
            transport=httpx2.MockTransport(handler),
        )
        self.addAsyncCleanup(transport.close)
        return transport

    async def test_open_sends_requests_to_base_url(self):
        handler = RecordingHandler(httpx2.Response(200))
        transport = self._make_transport(handler)

        await transport.open()
        response = await transport.request(
            HttpRequest(method=HttpMethod.GET, path="/tracks", headers={})
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            str(handler.requests[0].url), "https://api.spotify.com/v1/tracks"
        )

    async def test_close_is_idempotent_and_transport_reopens(self):
        handler = RecordingHandler(httpx2.Response(200))
        transport = self._make_transport(handler)

        await transport.close()
        await transport.close()
        response = await transport.request(
            HttpRequest(method=HttpMethod.GET, path="/tracks", headers={})
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(handler.requests), 1)

    async def test_request_sends_headers_params_and_json(self):
        handler = RecordingHandler(httpx2.Response(201))
        transport = self._make_transport(handler)

        await transport.request(
            HttpRequest(
                method=HttpMethod.POST,
                path="/playlists/test/items",
                headers={"Authorization": "Bearer token"},
                params={"position": 0},
                json={"uris": ["spotify:track:t"]},
            )
        )

        sent = handler.requests[0]
        self.assertEqual(sent.method, "POST")
        self.assertEqual(sent.headers["Authorization"], "Bearer token")
        self.assertEqual(sent.url.params["position"], "0")
        self.assertEqual(sent.content, b'{"uris":["spotify:track:t"]}')

    async def test_request_retries_server_error_with_exponential_backoff(self):
        handler = RecordingHandler(httpx2.Response(503), httpx2.Response(200))
        transport = self._make_transport(handler)

        with (
            patch.object(asyncio, "sleep", new_callable=AsyncMock) as sleep,
            self.assertLogs("spotifyify.http.transport", level="WARNING") as logs,
        ):
            response = await transport.request(
                HttpRequest(method=HttpMethod.GET, path="/tracks", headers={})
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(handler.requests), 2)
        sleep.assert_awaited_once_with(1.0)
        self.assertIn("status_code=503", logs.output[0])

    async def test_request_honors_retry_after(self):
        handler = RecordingHandler(
            httpx2.Response(429, headers={"Retry-After": "2.5"}),
            httpx2.Response(204),
        )
        transport = self._make_transport(handler)

        with patch.object(asyncio, "sleep", new_callable=AsyncMock) as sleep:
            response = await transport.request(
                HttpRequest(
                    method=HttpMethod.POST,
                    path="/playlists/test/items",
                    headers={},
                    json={"uris": []},
                )
            )

        self.assertEqual(response.status_code, 204)
        sleep.assert_awaited_once()
        self.assertAlmostEqual(sleep.await_args.args[0], 2.5, delta=0.1)

    async def test_request_returns_quota_exceeded_without_retrying(self):
        handler = RecordingHandler(
            httpx2.Response(
                429,
                headers={"Retry-After": "1"},
                json={"error": {"status": 429, "reason": "QUOTA_EXCEEDED"}},
            ),
        )
        transport = self._make_transport(handler)

        with patch.object(asyncio, "sleep", new_callable=AsyncMock) as sleep:
            response = await transport.request(
                HttpRequest(method=HttpMethod.GET, path="/tracks", headers={})
            )

        self.assertEqual(response.status_code, 429)
        self.assertEqual(len(handler.requests), 1)
        sleep.assert_not_awaited()

    async def test_request_calls_retry_hook_with_scheduled_retry_details(self):
        failed_response = httpx2.Response(429, headers={"Retry-After": "2.5"})
        handler = RecordingHandler(failed_response, httpx2.Response(204))
        context = RequestContext()
        transport = self._make_transport(handler, context=context, max_retries=2)
        events = []
        context.on_retry.set(events.append)

        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            await transport.request(
                HttpRequest(
                    method=HttpMethod.POST,
                    path="/playlists/test/items",
                    headers={},
                    json={"uris": []},
                )
            )

        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event.method, HttpMethod.POST)
        self.assertEqual(event.path, "/playlists/test/items")
        self.assertIs(event.response, failed_response)
        self.assertEqual(event.status_code, 429)
        self.assertEqual(event.retry_number, 1)
        self.assertEqual(event.max_retries, 2)
        self.assertEqual(event.retry_in_seconds, 2.5)
        self.assertEqual(event.retry_after, 2.5)
        self.assertEqual(event.retry_at.tzinfo, UTC)

    async def test_request_awaits_async_retry_hook(self):
        handler = RecordingHandler(httpx2.Response(503), httpx2.Response(200))
        context = RequestContext()
        transport = self._make_transport(handler, context=context)
        events = []

        async def hook(event):
            events.append(event)

        context.on_retry.set(hook)

        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            await transport.request(
                HttpRequest(method=HttpMethod.GET, path="/tracks", headers={})
            )

        self.assertEqual([event.status_code for event in events], [503])

    async def test_request_does_not_retry_post_server_error(self):
        handler = RecordingHandler(httpx2.Response(503))
        transport = self._make_transport(handler)

        with patch.object(asyncio, "sleep", new_callable=AsyncMock) as sleep:
            response = await transport.request(
                HttpRequest(
                    method=HttpMethod.POST,
                    path="/playlists/test/items",
                    headers={},
                    json={"uris": []},
                )
            )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(len(handler.requests), 1)
        sleep.assert_not_awaited()

    async def test_request_returns_error_after_retry_budget_is_exhausted(self):
        handler = RecordingHandler(
            httpx2.Response(503), httpx2.Response(503), httpx2.Response(503)
        )
        transport = self._make_transport(handler, max_retries=2, backoff_seconds=0.25)

        with patch.object(asyncio, "sleep", new_callable=AsyncMock) as sleep:
            response = await transport.request(
                HttpRequest(method=HttpMethod.GET, path="/tracks", headers={})
            )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(len(handler.requests), 3)
        self.assertEqual(
            [call.args for call in sleep.await_args_list], [(0.25,), (0.5,)]
        )
