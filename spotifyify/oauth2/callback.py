import asyncio
import contextlib
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

from spotifyify.exceptions import SpotifyAuthError
from spotifyify.validation import is_loopback_host

_REQUEST_READ_TIMEOUT_SECONDS = 5
_MAX_HEADER_BYTES = 16384


def parse_callback_url(value: str, state: str) -> str:
    query = parse_qs(urlparse(value.strip()).query)
    if query.get("state", [None])[0] != state:
        raise SpotifyAuthError("State mismatch during OAuth callback")
    if error := query.get("error", [None])[0]:
        raise SpotifyAuthError(f"Spotify authorization failed: {error}")
    code = query.get("code", [None])[0]
    if not code:
        raise SpotifyAuthError("No authorization code received")
    return code


async def capture_local_code(
    redirect_uri: str,
    *,
    state: str,
    on_ready: Callable[[], None],
    # smelt: ignore-next[modeling/implicit-duration-unit] -- 0.9 keyword, in seconds
    timeout: float = 180.0,  # noqa: ASYNC109 -- 0.9 public keyword
) -> str:
    parsed = urlparse(redirect_uri)
    if parsed.scheme != "http" or not is_loopback_host(parsed.hostname):
        raise SpotifyAuthError(
            "Automatic login needs an HTTP loopback redirect URI; "
            "handle other redirects in your application"
        )
    login = _PendingLogin(path=parsed.path or "/", state=state)
    try:
        server = await asyncio.start_server(
            login.handle, host=parsed.hostname, port=parsed.port or 80
        )
    except OSError as exc:
        raise SpotifyAuthError(
            "Unable to bind the OAuth callback port; close the other listener "
            "or handle the callback in your application"
        ) from exc
    try:
        async with server:
            await asyncio.to_thread(on_ready)
            return await asyncio.wait_for(login.code, timeout)
    except TimeoutError as exc:
        raise SpotifyAuthError("Timed out waiting for Spotify authorization") from exc
    finally:
        await login.cancel_handlers()


@dataclass(frozen=True, slots=True)
class _Reply:
    status: str
    body: str

    def encode(self) -> bytes:
        payload = self.body.encode()
        head = (
            f"HTTP/1.1 {self.status}\r\n"
            "Content-Type: text/plain; charset=utf-8\r\n"
            f"Content-Length: {len(payload)}\r\n"
            "Connection: close\r\n"
            "\r\n"
        )
        return head.encode() + payload


class _PendingLogin:
    def __init__(self, path: str, state: str) -> None:
        self.code: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        self._path = path
        self._state = state
        self._handlers: set[asyncio.Task] = set()

    async def handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._handlers.add(task)
        try:
            async with asyncio.timeout(_REQUEST_READ_TIMEOUT_SECONDS):
                request_line = await _read_request_line(reader)
                writer.write(self._answer(request_line).encode())
                await writer.drain()
        except (TimeoutError, ConnectionError, ValueError):
            pass
        finally:
            writer.close()
            with contextlib.suppress(ConnectionError):
                await writer.wait_closed()
            if task is not None:
                self._handlers.discard(task)

    async def cancel_handlers(self) -> None:
        for task in tuple(self._handlers):
            task.cancel()
        await asyncio.gather(*self._handlers, return_exceptions=True)

    def _answer(self, request_line: str) -> _Reply:
        match request_line.split():
            case ["GET", target, *_] if urlparse(target).path == self._path:
                return self._finish(target)
            case _:
                return _Reply("400 Bad Request", "Invalid callback.")

    def _finish(self, target: str) -> _Reply:
        try:
            code = parse_callback_url(target, self._state)
        except SpotifyAuthError as exc:
            query = parse_qs(urlparse(target).query)
            answers_this_login = query.get("state", [None])[0] == self._state
            if answers_this_login and not self.code.done():
                self.code.set_exception(exc)
            return _Reply("400 Bad Request", str(exc))
        if not self.code.done():
            self.code.set_result(code)
        return _Reply("200 OK", "Authorization completed. You can close this window.")


async def _read_request_line(reader: asyncio.StreamReader) -> str:
    request_line = await reader.readline()
    header_bytes = 0
    while (line := await reader.readline()) not in {b"", b"\r\n", b"\n"}:
        header_bytes += len(line)
        if header_bytes > _MAX_HEADER_BYTES:
            raise ValueError("Callback request headers are too large")
    return request_line.decode("utf-8", errors="replace")
