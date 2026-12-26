from unittest.mock import AsyncMock

import httpx2
import pytest

from spotifyify import (
    AccessTokenProvider,
    MemoryQuotaStore,
    QuotaStore,
    RateLimiter,
    RequestEventKind,
    RetryPolicy,
    SpotifyClient,
    SpotifyQuotaExceededError,
    SpotifyQuotaStoreError,
    SpotifyRateLimitError,
)
from tests.conftest import ManualClock


def quota(seconds="600"):
    return httpx2.Response(
        429,
        headers={"Retry-After": seconds},
        json={"error": {"reason": "QUOTA_EXCEEDED", "message": "later"}},
    )


@pytest.mark.asyncio
async def test_quota_blocks_matching_operations_across_clients_until_expiry():
    clock = ManualClock()
    store = MemoryQuotaStore(clock=clock)
    requests = []
    events = []

    def respond(request):
        requests.append(request.url.path)
        if len(requests) == 1:
            return quota()
        return httpx2.Response(200, json={})

    def client(account):
        limiter = RateLimiter(account_key=account, quota_store=store, clock=clock)
        return SpotifyClient(
            transport=httpx2.MockTransport(respond), rate_limiter=limiter
        )

    async with (
        client("one") as first,
        client("one") as second,
        client("two") as independent,
    ):
        async with first.session(access_token="a", on_event=events.append):
            with pytest.raises(SpotifyQuotaExceededError) as original:
                await first.http.get("/tracks/one")
            assert isinstance(original.value, SpotifyRateLimitError)
            assert original.value.operation == "GET /tracks/{id}"
            assert original.value.retry_after == 600
            assert original.value.reason == "QUOTA_EXCEEDED"
            assert original.value.retry_at is not None
            assert not original.value.local
        clock.seconds += 15
        async with second.session(access_token="b", on_event=events.append):
            with pytest.raises(SpotifyQuotaExceededError) as blocked:
                await second.http.get("/tracks/two", params={"market": "DE"})
            assert blocked.value.retry_after == 585
            assert blocked.value.local
            await second.http.get("/albums/one")
            await second.http.get("/tracks", params={"ids": "one,two"})
        async with independent.session(access_token="c"):
            await independent.http.get("/tracks/three")
        clock.seconds += 585
        async with first.session(access_token="d"):
            await first.http.get("/tracks/four")

    assert requests == [
        "/v1/tracks/one",
        "/v1/albums/one",
        "/v1/tracks",
        "/v1/tracks/three",
        "/v1/tracks/four",
    ]
    assert [event.kind for event in events] == [
        RequestEventKind.QUOTA_EXCEEDED,
        RequestEventKind.GAVE_UP,
        RequestEventKind.GAVE_UP,
    ]
    assert {event.reason for event in events} == {"QUOTA_EXCEEDED"}
    assert clock.waits == []


@pytest.mark.asyncio
async def test_quota_fast_failure_does_not_acquire_or_refresh_an_access_token():
    provider = AsyncMock(spec=AccessTokenProvider)
    limiter = RateLimiter()
    await limiter.record("GET /tracks/{id}", 45, quota=True)
    async with SpotifyClient(
        rate_limiter=limiter,
        token_provider=provider,
        transport=httpx2.MockTransport(
            lambda request: pytest.fail("unexpected request")
        ),
    ) as spotify:
        with pytest.raises(SpotifyQuotaExceededError) as failed:
            await spotify.tracks.get("one")
    assert failed.value.local
    provider.get_access_token.assert_not_awaited()


@pytest.mark.asyncio
async def test_quota_extensions_keep_the_longest_deadline_across_clients():
    clock = ManualClock()
    store = MemoryQuotaStore(clock=clock)
    first = RateLimiter(clock=clock, quota_store=store)
    second = RateLimiter(clock=clock, quota_store=store)
    assert await first.record("GET /search", 25, quota=True)
    clock.seconds += 5
    assert not await second.record("GET /search", 10, quota=True)
    assert await store.remaining_seconds("default", "GET /search") == 20
    assert await second.record("GET /search", 30, quota=True)
    assert await store.remaining_seconds("default", "GET /search") == 30


@pytest.mark.parametrize(
    "kwargs",
    [
        pytest.param({"account_key": " "}, id="empty-account"),
        pytest.param({"resume_interval_seconds": -1}, id="negative-interval"),
        pytest.param({"resume_interval_seconds": float("inf")}, id="infinite-interval"),
        pytest.param({"concurrency": True}, id="boolean-concurrency"),
    ],
)
def test_limiter_configuration_is_checked(kwargs):
    with pytest.raises(ValueError):
        RateLimiter(**kwargs)


@pytest.mark.parametrize(
    "kwargs",
    [
        pytest.param({"max_elapsed_seconds": 0}, id="zero-budget"),
        pytest.param({"hook_timeout_seconds": -1}, id="negative-hook-timeout"),
        pytest.param({"jitter": True}, id="boolean-jitter"),
        pytest.param({"max_wait_seconds": float("nan")}, id="nan-max-wait"),
    ],
)
def test_policy_configuration_is_checked(kwargs):
    with pytest.raises(ValueError):
        RetryPolicy(**kwargs)


@pytest.mark.asyncio
async def test_remote_quota_lookup_is_done_once_per_send_and_positive_ttls_are_cached():
    clock = ManualClock()
    store = AsyncMock(spec=QuotaStore)
    store.remaining_seconds.side_effect = [10.0, 0.0]
    limiter = RateLimiter(account_key="account", quota_store=store, clock=clock)
    provider = AsyncMock(spec=AccessTokenProvider)
    provider.get_access_token.return_value = "bearer"
    seen = []

    def respond(request):
        seen.append(request.url.path)
        return httpx2.Response(204)

    async with SpotifyClient(
        rate_limiter=limiter,
        token_provider=provider,
        transport=httpx2.MockTransport(respond),
    ) as sp:
        with pytest.raises(SpotifyQuotaExceededError) as first:
            await sp.http.get("/tracks/one")
        clock.seconds = 2
        with pytest.raises(SpotifyQuotaExceededError) as second:
            await sp.http.get("/tracks/two")
        clock.seconds = 10
        await sp.http.get("/tracks/three")
    assert first.value.retry_after == 10
    assert second.value.retry_after == 8
    assert store.remaining_seconds.await_count == 2
    store.remaining_seconds.assert_awaited_with("account", "GET /tracks/{id}")
    assert seen == ["/v1/tracks/three"]


@pytest.mark.asyncio
async def test_remote_quota_write_failure_preserves_the_local_hold_and_spotify_error(
    caplog,
):
    store = AsyncMock(spec=QuotaStore)
    store.remaining_seconds.return_value = 0.0
    store.extend.side_effect = OSError("private server")
    limiter = RateLimiter(account_key="account", quota_store=store, clock=ManualClock())
    async with (
        SpotifyClient(
            rate_limiter=limiter,
            transport=httpx2.MockTransport(lambda request: quota()),
        ) as sp,
        sp.session(access_token="x"),
    ):
        with pytest.raises(SpotifyQuotaExceededError) as server:
            await sp.tracks.get("one")
        with pytest.raises(SpotifyQuotaExceededError) as local:
            await sp.tracks.get("two")
    assert not server.value.local and local.value.local
    assert local.value.retry_after == 600
    store.extend.assert_awaited_once_with("account", "GET /tracks/{id}", 600)
    assert "OSError" in caplog.text
    assert "private server" not in caplog.text


@pytest.mark.asyncio
async def test_a_failed_shared_lookup_cannot_be_mistaken_for_available_quota():
    store = AsyncMock(spec=QuotaStore)
    store.remaining_seconds.side_effect = OSError("unavailable")
    limiter = RateLimiter(quota_store=store)
    events = []
    async with (
        SpotifyClient(
            rate_limiter=limiter,
            transport=httpx2.MockTransport(
                lambda request: pytest.fail("unexpected request")
            ),
        ) as sp,
        sp.session(access_token="x", on_event=events.append),
    ):
        with pytest.raises(SpotifyQuotaStoreError) as failed:
            await sp.tracks.get("one")
    assert isinstance(failed.value.__cause__, OSError)
    assert [event.reason for event in events] == ["quota_store"]


@pytest.mark.asyncio
async def test_operators_can_group_read_and_batch_endpoints():
    limiter = RateLimiter(quota_bucket=lambda operation: operation.split("/{")[0])
    requests = []

    def respond(request):
        requests.append(request.url.path)
        return quota()

    async with (
        SpotifyClient(
            rate_limiter=limiter, transport=httpx2.MockTransport(respond)
        ) as spotify,
        spotify.session(access_token="test"),
    ):
        with pytest.raises(SpotifyQuotaExceededError):
            await spotify.tracks.get_many(["one", "two"])
        with pytest.raises(SpotifyQuotaExceededError) as blocked:
            await spotify.tracks.get("three")
    assert blocked.value.local
    assert requests == ["/v1/tracks"]


@pytest.mark.asyncio
async def test_a_long_shared_cooldown_does_not_consume_a_shorter_wait_budget():
    requests = []
    clock = ManualClock()
    limiter = RateLimiter(clock=clock)

    def respond(request):
        requests.append(request.url.path)
        return httpx2.Response(429, headers={"Retry-After": "120"})

    async with (
        SpotifyClient(
            rate_limiter=limiter, transport=httpx2.MockTransport(respond)
        ) as spotify,
        spotify.session(access_token="test"),
    ):
        with pytest.raises(SpotifyRateLimitError) as original:
            await spotify.tracks.get("one")
        clock.seconds += 10
        with pytest.raises(SpotifyRateLimitError) as blocked:
            await spotify.artists.get("two")
    assert original.value.retry_after == 120
    assert blocked.value.retry_after == 110
    assert blocked.value.local
    assert clock.waits == []
    assert requests == ["/v1/tracks/one"]


@pytest.mark.asyncio
async def test_final_429_still_establishes_a_cooldown():
    clock = ManualClock()
    events = []
    replies = iter(
        [
            httpx2.Response(429, headers={"Retry-After": "0"}),
            httpx2.Response(429, headers={"Retry-After": "12"}),
            httpx2.Response(200, json={"type": "track"}),
        ]
    )
    async with (
        SpotifyClient(
            rate_limiter=RateLimiter(clock=clock),
            transport=httpx2.MockTransport(lambda request: next(replies)),
            max_retries=1,
        ) as spotify,
        spotify.session(access_token="token", on_event=events.append),
    ):
        with pytest.raises(SpotifyRateLimitError):
            await spotify.tracks.get("one")
        await spotify.tracks.get("two")
    assert clock.waits == [12]
    assert [event.kind for event in events] == [
        RequestEventKind.RATE_LIMITED,
        RequestEventKind.RETRY_SCHEDULED,
        RequestEventKind.RATE_LIMITED,
        RequestEventKind.GAVE_UP,
        RequestEventKind.WAIT_STARTED,
    ]
    assert events[-1].attempt == 1
    assert events[-1].wait_seconds == 12


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [None, "invalid", "NaN", "inf", "-1"])
async def test_invalid_rate_limit_header_uses_conservative_backoff(value):
    clock = ManualClock()
    headers = {} if value is None else {"Retry-After": value}
    replies = iter([httpx2.Response(429, headers=headers), httpx2.Response(200)])
    async with (
        SpotifyClient(
            transport=httpx2.MockTransport(lambda request: next(replies)),
            rate_limiter=RateLimiter(clock=clock),
            retry_policy=RetryPolicy(backoff_seconds=0),
        ) as spotify,
        spotify.session(access_token="test"),
    ):
        await spotify.http.get("/tracks")
    assert clock.waits == [1]


@pytest.mark.asyncio
async def test_an_unrepresentable_retry_time_is_a_typed_error():
    clock = ManualClock()
    async with (
        SpotifyClient(
            transport=httpx2.MockTransport(
                lambda request: httpx2.Response(429, headers={"Retry-After": "1e100"})
            ),
            rate_limiter=RateLimiter(clock=clock),
        ) as spotify,
        spotify.session(access_token="test"),
    ):
        with pytest.raises(SpotifyRateLimitError) as error:
            await spotify.tracks.get("one")
    assert error.value.retry_at is None
    assert error.value.retry_after == 1e100
    assert clock.waits == []


@pytest.mark.asyncio
async def test_cover_rate_limit_does_not_block_catalog_reads():
    clock = ManualClock()
    seen = []

    def respond(request):
        seen.append((request.method, clock.seconds))
        if len(seen) == 1:
            return httpx2.Response(429, headers={"Retry-After": "9"})
        return httpx2.Response(204)

    async with (
        SpotifyClient(
            transport=httpx2.MockTransport(respond),
            rate_limiter=RateLimiter(clock=clock),
            max_retries=0,
        ) as spotify,
        spotify.session(access_token="x"),
    ):
        with pytest.raises(SpotifyRateLimitError):
            await spotify.http.put("/playlists/one/images")
        await spotify.http.get("/tracks")
        await spotify.http.put("/playlists/two/images")
    assert seen == [("PUT", 0), ("GET", 0), ("PUT", 9)]
