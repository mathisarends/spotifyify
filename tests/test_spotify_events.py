import asyncio
from dataclasses import asdict
from datetime import UTC

import httpx2
import pytest

from spotifyify import (
    RateLimiter,
    RequestEventKind,
    RetryPolicy,
    SpotifyAPIError,
    SpotifyClient,
)
from tests.conftest import ManualClock


@pytest.mark.asyncio
async def test_events_are_sanitized_and_distinguish_backoff_from_server_delay():
    clock = ManualClock()
    events = []
    retries = []
    replies = iter(
        [
            httpx2.Response(503, text="private response"),
            httpx2.Response(
                429,
                headers={"Retry-After": "4"},
                json={"error": {"reason": "private reason"}},
            ),
            httpx2.Response(200, json={"type": "track"}),
        ]
    )
    async with (
        SpotifyClient(
            transport=httpx2.MockTransport(lambda request: next(replies)),
            retry_policy=RetryPolicy(backoff_seconds=0.5),
            rate_limiter=RateLimiter(clock=clock),
        ) as spotify,
        spotify.request_context(
            access_token="private token",
            on_retry=retries.append,
            on_event=events.append,
        ),
    ):
        await spotify.http.get("/tracks/private-id", params={"q": "private query"})
    assert [event.kind for event in events] == [
        RequestEventKind.RETRY_SCHEDULED,
        RequestEventKind.RATE_LIMITED,
        RequestEventKind.RETRY_SCHEDULED,
        RequestEventKind.WAIT_STARTED,
    ]
    assert [event.attempt for event in events] == [1, 2, 2, 3]
    assert [event.retry_after for event in events] == [None, 4, 4, None]
    assert [event.wait_seconds for event in events] == [0.5, 4, 4, 4]
    assert all(event.operation == "GET /tracks/{id}" for event in events)
    assert all(event.retry_at.tzinfo == UTC for event in events)
    assert "private" not in repr([asdict(event) for event in events])
    assert [event.retry_after for event in retries] == [0.5, 4]
    assert [event.server_retry_after for event in retries] == [None, 4]


@pytest.mark.asyncio
async def test_observer_exceptions_do_not_leak_data_or_change_the_result(caplog):
    def broken(event):
        raise RuntimeError("sensitive exception text")

    async def also_broken(event):
        raise ValueError("sensitive details")

    replies = iter([httpx2.Response(503), httpx2.Response(200, json={"ok": True})])
    async with (
        SpotifyClient(
            transport=httpx2.MockTransport(lambda request: next(replies)),
            retry_backoff_seconds=0,
        ) as spotify,
        spotify.session(access_token="x", on_retry=broken, on_event=also_broken),
    ):
        result = await spotify.http.get("/me")
    assert result == {"ok": True}
    assert "RuntimeError" in caplog.text
    assert "ValueError" in caplog.text
    assert "sensitive" not in caplog.text


@pytest.mark.asyncio
async def test_stalled_async_observer_is_bounded(caplog):
    async def stalled(event):
        await asyncio.Event().wait()

    replies = iter([httpx2.Response(503), httpx2.Response(204)])
    async with (
        asyncio.timeout(5),
        SpotifyClient(
            transport=httpx2.MockTransport(lambda request: next(replies)),
            retry_policy=RetryPolicy(backoff_seconds=0, hook_timeout_seconds=0.01),
        ) as spotify,
        spotify.session(access_token="x", on_event=stalled),
    ):
        result = await spotify.http.get("/me")
    assert result is None
    assert "TimeoutError" in caplog.text


@pytest.mark.asyncio
async def test_cancellation_of_an_observer_does_not_trigger_a_send():
    calls = []
    entered = asyncio.Event()

    async def observing(event):
        entered.set()
        await asyncio.Event().wait()

    def respond(request):
        calls.append(request.method)
        return httpx2.Response(503)

    async with (
        asyncio.timeout(5),
        SpotifyClient(
            transport=httpx2.MockTransport(respond), retry_backoff_seconds=0
        ) as spotify,
        spotify.session(access_token="x", on_retry=observing),
    ):
        task = asyncio.create_task(spotify.http.get("/me"))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert calls == ["GET"]


@pytest.mark.asyncio
async def test_nested_event_hooks_restore_the_parent_and_mask_unknown_paths():
    first = []
    second = []
    async with (
        SpotifyClient(
            transport=httpx2.MockTransport(lambda request: httpx2.Response(403))
        ) as spotify,
        spotify.session(access_token="x", on_event=first.append),
    ):
        async with spotify.session(on_event=second.append):
            with pytest.raises(SpotifyAPIError):
                await spotify.http.get("/some/user-specific/path")
        with pytest.raises(SpotifyAPIError):
            await spotify.http.get("/me/top/tracks")
    assert [event.operation for event in first] == ["GET /me/top/{type}"]
    assert [event.operation for event in second] == ["GET /{other}"]
