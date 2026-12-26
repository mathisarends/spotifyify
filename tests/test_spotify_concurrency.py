import asyncio

import httpx2
import pytest

from spotifyify import (
    RateLimiter,
    RequestEventKind,
    SpotifyClient,
    SpotifyRateLimitError,
)
from tests.conftest import ManualClock


class PausedClock(ManualClock):
    def __init__(self) -> None:
        super().__init__()
        self.pending = asyncio.Queue()

    async def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        wakeup = asyncio.get_running_loop().create_future()
        self.pending.put_nowait(wakeup)
        await wakeup


@pytest.mark.asyncio
async def test_multiple_batch_jobs_share_a_single_limit_for_active_requests():
    active = 0
    peak = 0
    submitted = 0
    all_slots_taken = asyncio.Event()
    release = asyncio.Event()

    async def respond(request):
        nonlocal active, peak, submitted
        active += 1
        submitted += 1
        peak = max(active, peak)
        if active == 2:
            all_slots_taken.set()
        try:
            await release.wait()
            ids = request.url.params["ids"].split(",")
            return httpx2.Response(
                200, json={"tracks": [{"type": "track", "id": item} for item in ids]}
            )
        finally:
            active -= 1

    ids = [str(n) for n in range(201)]
    async with (
        asyncio.timeout(5),
        SpotifyClient(
            concurrency=2, transport=httpx2.MockTransport(respond)
        ) as spotify,
        spotify.session(access_token="test"),
    ):
        jobs = asyncio.gather(*(spotify.tracks.get_many(ids) for _ in range(3)))
        await all_slots_taken.wait()
        await asyncio.sleep(0)
        release.set()
        result = await jobs
    assert peak == 2
    assert active == 0
    assert submitted == 9
    assert [len(batch) for batch in result] == [201, 201, 201]


@pytest.mark.asyncio
async def test_overlapping_429s_extend_the_wait_for_an_already_sleeping_request():
    clock = PausedClock()
    limiter = RateLimiter(3, clock=clock, resume_interval_seconds=0)
    events = []
    sends = []
    ready = asyncio.Barrier(3)
    extend = asyncio.Event()
    shorten = asyncio.Event()

    async def respond(request):
        key = request.url.path.rsplit("/", 1)[1]
        sends.append((key, clock.seconds))
        if key == "waiting":
            return httpx2.Response(204)
        await ready.wait()
        if key == "long":
            await extend.wait()
        if key == "short":
            await shorten.wait()
        seconds = {"first": "3", "long": "7", "short": "1"}[key]
        return httpx2.Response(429, headers={"Retry-After": seconds})

    async with (
        asyncio.timeout(5),
        SpotifyClient(
            transport=httpx2.MockTransport(respond),
            rate_limiter=limiter,
            max_retries=0,
        ) as spotify,
        spotify.session(access_token="test", on_event=events.append),
    ):
        first = asyncio.create_task(spotify.http.get("/tracks/first"))
        longer = asyncio.create_task(spotify.http.get("/tracks/long"))
        shorter = asyncio.create_task(spotify.http.get("/tracks/short"))
        with pytest.raises(SpotifyRateLimitError):
            await first
        waiting = asyncio.create_task(spotify.http.get("/tracks/waiting"))
        wake_first = await clock.pending.get()
        clock.seconds = 1
        extend.set()
        with pytest.raises(SpotifyRateLimitError):
            await longer
        shorten.set()
        with pytest.raises(SpotifyRateLimitError):
            await shorter
        clock.seconds = 3
        wake_first.set_result(None)
        wake_second = await clock.pending.get()
        clock.seconds = 8
        wake_second.set_result(None)
        await waiting

    assert sends[-1] == ("waiting", 8)
    assert clock.waits == [3, 5]
    assert [
        e.retry_after for e in events if e.kind == RequestEventKind.RATE_LIMITED
    ] == [3, 7]


@pytest.mark.asyncio
async def test_waiters_release_the_slot_and_resume_at_distinct_times():
    clock = PausedClock()
    limiter = RateLimiter(1, clock=clock, resume_interval_seconds=0.25)
    await limiter.record("GET /tracks", 2, quota=False)
    sends = []

    def respond(request):
        sends.append(clock.seconds)
        return httpx2.Response(204)

    async with (
        asyncio.timeout(5),
        SpotifyClient(
            transport=httpx2.MockTransport(respond), rate_limiter=limiter
        ) as spotify,
        spotify.session(access_token="test"),
    ):
        first = asyncio.create_task(spotify.http.get("/tracks"))
        second = asyncio.create_task(spotify.http.get("/albums"))
        start_first = await clock.pending.get()
        start_second = await clock.pending.get()
        clock.seconds = 2
        start_first.set_result(None)
        await first
        clock.seconds = 2.25
        start_second.set_result(None)
        await second
    assert clock.waits == [2, 2.25]
    assert sends == [2, 2.25]


@pytest.mark.asyncio
async def test_cancelling_a_waiter_propagates_and_leaves_the_limiter_usable():
    clock = PausedClock()
    limiter = RateLimiter(1, clock=clock)
    await limiter.record("GET /tracks", 10, quota=False)
    requests = []

    def respond(request):
        requests.append(request.url.path)
        return httpx2.Response(204)

    async with (
        asyncio.timeout(5),
        SpotifyClient(
            transport=httpx2.MockTransport(respond), rate_limiter=limiter
        ) as spotify,
        spotify.session(access_token="test"),
    ):
        task = asyncio.create_task(spotify.http.get("/tracks"))
        await clock.pending.get()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        clock.seconds = 10
        await spotify.http.get("/artists")
    assert requests == ["/v1/artists"]
