import asyncio

from spotifyify import (
    RateLimiter,
    RequestEvent,
    RetryEvent,
    RetryPolicy,
    SpotifyClient,
    SpotifyQuotaExceededError,
    SpotifyRateLimitError,
)


def on_event(event: RequestEvent) -> None:
    print(
        event.kind.value,
        event.operation,
        f"attempt={event.attempt}",
        f"status={event.status_code}",
        f"server_delay={event.retry_after}",
        f"wait={event.wait_seconds}",
        f"retry_at={event.retry_at}",
    )


def on_retry(event: RetryEvent) -> None:
    print(f"Planned retry {event.retry_number}/{event.max_retries}")


async def main() -> None:
    limiter = RateLimiter(concurrency=2)
    policy = RetryPolicy(max_retries=2, jitter=0.1, max_elapsed_seconds=15)
    async with (
        SpotifyClient(rate_limiter=limiter, retry_policy=policy) as spotify,
        spotify.request_context(on_event=on_event, on_retry=on_retry),
    ):
        try:
            page = await spotify.tracks.search("Daft Punk", limit=1)
        except SpotifyQuotaExceededError as exc:
            print(f"Quota exhausted for {exc.operation} until {exc.retry_at}")
        except SpotifyRateLimitError as exc:
            print(f"Rate limited until {exc.retry_at}")
        else:
            print(f"Received {len(page.items)} result(s)")


if __name__ == "__main__":
    asyncio.run(main())
