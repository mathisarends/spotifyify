import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from spotifyify import SpotifyAuthError
from spotifyify.oauth2 import capture_local_code, parse_callback_url


class TestParseCallbackUrl(unittest.TestCase):
    def test_returns_code_for_matching_state(self):
        code = parse_callback_url(
            "http://127.0.0.1:8080/?code=test-code&state=test-state", "test-state"
        )

        self.assertEqual(code, "test-code")

    def test_state_mismatch_raises(self):
        with self.assertRaisesRegex(SpotifyAuthError, "State mismatch"):
            parse_callback_url("http://127.0.0.1:8080/?code=c&state=other", "state")

    def test_authorization_error_raises(self):
        with self.assertRaisesRegex(SpotifyAuthError, "access_denied"):
            parse_callback_url(
                "http://127.0.0.1:8080/?error=access_denied&state=state", "state"
            )


class TestCaptureLocalCode(unittest.IsolatedAsyncioTestCase):
    async def test_returns_code_and_writes_content_length(self):
        reader = AsyncMock(spec=asyncio.StreamReader)
        reader.readline.side_effect = [
            b"GET /?code=test-code&state=test-state HTTP/1.1\r\n",
            b"\r\n",
        ]
        writer = MagicMock(spec=asyncio.StreamWriter)
        server = MagicMock(spec=asyncio.Server)
        server.__aenter__ = AsyncMock(return_value=server)
        server.__aexit__ = AsyncMock(return_value=None)

        async def start_server(handler, *, host, port):
            await handler(reader, writer)
            return server

        with patch.object(asyncio, "start_server", side_effect=start_server):
            code = await capture_local_code(
                "http://127.0.0.1:8080",
                state="test-state",
                on_ready=lambda: None,
            )

        self.assertEqual(code, "test-code")
        response = writer.write.call_args.args[0]
        expected_body = b"Authorization completed. You can close this window."
        self.assertIn(f"Content-Length: {len(expected_body)}".encode(), response)
        self.assertTrue(response.endswith(expected_body))

    async def test_rejects_non_loopback_redirect_uri(self):
        with self.assertRaisesRegex(SpotifyAuthError, "loopback redirect URI"):
            await capture_local_code(
                "https://example.com/callback",
                state="state",
                on_ready=lambda: None,
            )
