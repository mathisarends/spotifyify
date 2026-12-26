# Retries, rate limits and events

`concurrency` defaults to eight active requests per client. Backoff, cooldowns
and event callbacks release the slot.

`SpotifyClient` allows three retries. Backoff starts at one second, doubles
with up to 10% jitter and caps at 30 seconds. An explicit `RetryPolicy`
overrides convenience arguments and defaults to zero jitter.

| Situation | SDK behavior |
| --- | --- |
| Temporary `429` | Record the cooldown even on the last attempt or with `max_retries=0`. Respect `Retry-After` as a minimum. A rejected write may retry because Spotify explicitly refused it. |
| `429` with `QUOTA_EXCEEDED` | Raise `SpotifyQuotaExceededError` immediately. Further calls to the same operation fail locally until its quota expires. |
| `500`, `502`, `503`, `504` | Retry idempotent methods when the operation permits it. Playlist reordering, play and seek disable ambiguous retries. POST requests also stop on server errors. |
| Connection or read error, connect or read timeout, remote protocol error | Retry safe reads within the same retry count and time budget. Writes surface `SpotifyTransportError`. |
| `401` | For managed credentials, coordinate one refresh and replay once. A second rejection ends the request. A supplied context token or explicit Authorization header bypasses refresh. |
| `403` or other client errors | Return a typed API error directly. |

## Time limits and errors

An individual wait may take up to `max_wait_seconds` (60 by default).
`max_elapsed_seconds` (90 by default) bounds each Web API call including
token acquisition, queueing, retries and waits. A wait that cannot fit returns
the current error immediately. Expiry during I/O raises `SpotifyTimeoutError`.
Each page or batch has its own budget.

A shared wait that exceeds the budget
raises a local `SpotifyRateLimitError`. A missing or malformed delay uses
backoff of at least one second, or a conservative local quota hold of at least
one second based on `max_wait_seconds`. An unrepresentable UTC date yields
`retry_at=None`.

`SpotifyQuotaExceededError` subclasses `SpotifyRateLimitError`, which subclasses
`SpotifyAPIError`. Both carry `operation`, `reason`, `retry_after`, `retry_at`
and `local`. A server error exposes the parsed header. A local block reports
the remaining wait. The client uses a monotonic clock internally.

## Observing requests

```python
from spotifyify import (
    RateLimiter,
    RequestEvent,
    RetryPolicy,
    SpotifyClient,
    SpotifyQuotaExceededError,
    SpotifyRateLimitError,
)


def observe(event: RequestEvent) -> None:
    print(event.kind.value, event.operation, event.wait_seconds, event.retry_at)


async def read(track_id: str):
    limiter = RateLimiter(concurrency=4, account_key="my-developer-account")
    policy = RetryPolicy(max_retries=2, max_wait_seconds=5, max_elapsed_seconds=20)
    async with SpotifyClient(rate_limiter=limiter, retry_policy=policy) as sp:
        async with sp.request_context(on_event=observe):
            try:
                return await sp.tracks.get(track_id)
            except SpotifyQuotaExceededError as exc:
                print("Quota exhausted", exc.operation, exc.retry_at)
                raise
            except SpotifyRateLimitError as exc:
                print("Temporarily limited", exc.retry_after)
                raise
```

`on_event` is scoped to the current client and async task. `RequestEventKind`
includes `rate_limited`, `quota_exceeded`, `wait_started`, `retry_scheduled`,
`token_refreshed` and `gave_up`. A new or extended block emits one notification.
A waiting caller receives its own wait event. `attempt` starts at 1.

`retry_after` is the parsed server delay and `wait_seconds` is the planned
wait. `retry_at` uses UTC. Events expose normalized operations such as
`GET /tracks/{id}` and omit IDs, query strings, tokens, bodies and responses.
Custom paths outside the SDK contract share the `/{other}` label per method.

The existing `request_context(on_retry=...)` and `retry_hook(...)` APIs receive
`RetryEvent` for scheduled HTTP response retries. Its `retry_after` remains an
alias for `retry_in_seconds`. Use `server_retry_after` for the header. The legacy
event contains the original response and authenticated request, so avoid
forwarding or logging it. Use `on_event` for application telemetry.

Both hooks
accept sync and async callables. Keep sync handlers nonblocking. Async handlers
have a one-second timeout by default through `hook_timeout_seconds`. Handler
errors are logged by exception type. Task cancellation propagates.

## Sharing quota state

Reuse one `RateLimiter` across clients on the same event loop to share
concurrency and cooldowns. An injected limiter supplies the concurrency limit.
Waiting callers resume 50 ms apart by default via `resume_interval_seconds`.
Temporary limits apply across the limiter. Cover uploads have a separate
cooldown because [Business limits](https://developer.spotify.com/business/documentation/web-api/concepts/rate-limits-business)
can apply specifically to that endpoint.

[Personal quotas](https://developer.spotify.com/personal/documentation/web-api/concepts/rate-limits-personal)
can span several apps under one developer account. To share only quota holds,
give separate limiters the same `MemoryQuotaStore` and `account_key`. Use a
distinct key for each independent account.

For multiple processes, implement
the async `QuotaStore` protocol with a shared backend. `remaining_seconds`
returns a TTL or zero. `extend` must atomically keep the longer TTL and report
whether it changed. Store durations using the backend's clock.

Spotify does not publish exact bucket assignments. The default groups by method and path
template. `quota_bucket` can map related operations to a shared key.

A shared lookup failure blocks sending with `SpotifyQuotaStoreError`.
If sharing fails, the SDK keeps the local deadline, logs the exception type
and raises the original quota error.

## Managed tokens

For [401 recovery](https://developer.spotify.com/personal/documentation/web-api/concepts/refresh-tokens),
implement `RefreshingTokenProvider.refresh_access_token`. Return a replacement
token or `None`. Built-in OAuth coordinates concurrent refreshes and preserves
rotated refresh tokens.
