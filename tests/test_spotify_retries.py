import asyncio

import httpx2
import pytest

from spotifyify import (
    RateLimiter,
    RequestEventKind,
    RetryPolicy,
    SpotifyAPIError,
    SpotifyBatchError,
    SpotifyClient,
    SpotifyTimeoutError,
    SpotifyTransportError,
)
from tests.conftest import ManualClock


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error_type",
    [
        httpx2.ReadTimeout,
        httpx2.ConnectTimeout,
        httpx2.ConnectError,
        httpx2.ReadError,
        httpx2.RemoteProtocolError,
    ],
)
async def test_transient_read_failures_recover_with_backoff(error_type):
    clock = ManualClock()
    events = []
    hooks = []
    sends = []

    def respond(request):
        sends.append(clock.seconds)
        if len(sends) == 1:
            raise error_type("try again", request=request)
        return httpx2.Response(200, json={"type": "track", "id": "one"})

    async with (
        SpotifyClient(
            transport=httpx2.MockTransport(respond),
            rate_limiter=RateLimiter(clock=clock),
            retry_policy=RetryPolicy(backoff_seconds=0.25),
        ) as spotify,
        spotify.session(
            access_token="x", on_retry=hooks.append, on_event=events.append
        ),
    ):
        track = await spotify.tracks.get("one")
    assert track.id == "one"
    assert sends == [0, 0.25]
    assert hooks == []
    assert [event.kind for event in events] == [RequestEventKind.RETRY_SCHEDULED]
    assert events[0].reason == error_type.__name__
    assert events[0].status_code is None
    assert events[0].retry_after is None
    assert events[0].wait_seconds == 0.25


@pytest.mark.asyncio
async def test_network_failure_and_server_error_consume_the_same_retry_budget():
    sends = []

    def respond(request):
        sends.append(request.method)
        if len(sends) == 1:
            raise httpx2.ConnectTimeout("timeout", request=request)
        return httpx2.Response(503)

    async with (
        SpotifyClient(
            transport=httpx2.MockTransport(respond),
            retry_policy=RetryPolicy(max_retries=1, backoff_seconds=0),
        ) as spotify,
        spotify.session(access_token="x"),
    ):
        with pytest.raises(SpotifyAPIError) as error:
            await spotify.tracks.get("one")
    assert error.value.status_code == 503
    assert sends == ["GET", "GET"]


@pytest.mark.asyncio
async def test_backoff_and_response_times_share_an_elapsed_budget():
    clock = ManualClock()
    events = []

    def respond(request):
        clock.seconds += 0.75
        return httpx2.Response(503)

    async with (
        SpotifyClient(
            transport=httpx2.MockTransport(respond),
            rate_limiter=RateLimiter(clock=clock),
            retry_policy=RetryPolicy(backoff_seconds=1, max_elapsed_seconds=4),
        ) as spotify,
        spotify.session(access_token="test", on_event=events.append),
    ):
        with pytest.raises(SpotifyAPIError) as error:
            await spotify.tracks.get("one")
    assert error.value.status_code == 503
    assert clock.waits == [1]
    assert events[-1].kind == RequestEventKind.GAVE_UP
    assert events[-1].reason == "budget"
    assert events[-1].attempt == 2


@pytest.mark.asyncio
async def test_request_deadline_interrupts_a_stalled_send_and_releases_the_slot():
    sent = []

    async def respond(request):
        sent.append(request.method)
        if len(sent) == 1:
            await asyncio.Event().wait()
        return httpx2.Response(204)

    async with (
        asyncio.timeout(5),
        SpotifyClient(
            transport=httpx2.MockTransport(respond),
            concurrency=1,
            retry_policy=RetryPolicy(max_elapsed_seconds=0.1),
        ) as spotify,
        spotify.session(access_token="x"),
    ):
        with pytest.raises(SpotifyTimeoutError):
            await spotify.http.get("/tracks")
        await spotify.http.get("/albums")
    assert sent == ["GET", "GET"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method,kwargs",
    [
        ("play", {"position_ms": 0, "uris": ["spotify:track:song"]}),
        ("seek", {"position_ms": 0}),
        ("skip", {}),
    ],
)
async def test_uncertain_player_commands_are_not_repeated(method, kwargs):
    sent = []

    def respond(request):
        sent.append(request.url.path)
        return httpx2.Response(503)

    async with (
        SpotifyClient(
            transport=httpx2.MockTransport(respond), retry_backoff_seconds=0
        ) as spotify,
        spotify.session(access_token="x"),
    ):
        with pytest.raises(SpotifyAPIError):
            await getattr(spotify.player, method)(**kwargs)
    assert len(sent) == 1


@pytest.mark.asyncio
async def test_no_automatic_network_retry_for_writes():
    sent = []

    def respond(request):
        sent.append(request.method)
        raise httpx2.ReadTimeout("missing confirmation", request=request)

    async with (
        SpotifyClient(
            transport=httpx2.MockTransport(respond), retry_backoff_seconds=0
        ) as spotify,
        spotify.session(access_token="x"),
    ):
        with pytest.raises(SpotifyTransportError):
            await spotify.player.play(position_ms=0)
    assert sent == ["PUT"]


@pytest.mark.asyncio
async def test_explicit_rejection_allows_reordering_after_the_cooldown():
    clock = ManualClock()
    sends = []

    def respond(request):
        sends.append((clock.seconds, request.content))
        if len(sends) == 1:
            return httpx2.Response(429, headers={"Retry-After": "2"})
        return httpx2.Response(200, json={"snapshot_id": "updated"})

    async with (
        SpotifyClient(
            rate_limiter=RateLimiter(clock=clock),
            transport=httpx2.MockTransport(respond),
        ) as spotify,
        spotify.session(access_token="x"),
    ):
        snapshot = await spotify.playlists.reorder("p", range_start=1, insert_before=3)
    assert snapshot == "updated"
    assert [t for t, _ in sends] == [0, 2]
    assert sends[0][1] == sends[1][1]


@pytest.mark.asyncio
async def test_later_failed_playlist_batch_retries_only_the_rejected_chunk():
    sent = []
    replies = iter(
        [
            httpx2.Response(201, json={"snapshot_id": "saved"}),
            httpx2.Response(429, headers={"Retry-After": "0"}),
            httpx2.Response(503),
        ]
    )

    def respond(request):
        sent.append(request.content)
        return next(replies)

    async with (
        SpotifyClient(transport=httpx2.MockTransport(respond)) as spotify,
        spotify.session(access_token="x"),
    ):
        with pytest.raises(SpotifyBatchError) as failed:
            await spotify.playlists.add("p", [f"spotify:track:{n}" for n in range(101)])
    assert failed.value.completed_items == 100
    assert failed.value.total_items == 101
    assert failed.value.snapshot_id == "saved"
    assert isinstance(failed.value.__cause__, SpotifyAPIError)
    assert len(sent) == 3
    assert sent[0] != sent[1] == sent[2]
