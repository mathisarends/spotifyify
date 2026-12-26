from __future__ import annotations

import asyncio
import math
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager

from spotifyify.exceptions import SpotifyRateLimitError
from spotifyify.http.clock import Clock
from spotifyify.http.quota import QuotaGate, QuotaStore
from spotifyify.validation import integer

_IMAGE_UPLOAD = "PUT /playlists/{playlist_id}/images"


class RateLimiter:
    def __init__(
        self,
        concurrency: int = 8,
        *,
        account_key: str = "default",
        quota_store: QuotaStore | None = None,
        quota_bucket: Callable[[str], str] | None = None,
        resume_interval_seconds: float = 0.05,
        clock: Clock | None = None,
    ) -> None:
        integer("concurrency", concurrency, minimum=1)
        _validate_options(account_key, resume_interval_seconds)
        self.clock: Clock = clock if clock is not None else Clock()
        self.concurrency = concurrency
        self._slots = asyncio.Semaphore(concurrency)
        self._quota = QuotaGate(
            account_key, store=quota_store, clock=self.clock, bucket=quota_bucket
        )
        self._global = _Cooldown(resume_interval_seconds)
        self._upload = _Cooldown(resume_interval_seconds)

    async def record(self, operation: str, seconds: float, *, quota: bool) -> bool:
        if quota:
            return await self._quota.record(operation, seconds)
        target = self._upload if operation == _IMAGE_UPLOAD else self._global
        return target.extend(self.clock.monotonic(), seconds)

    @asynccontextmanager
    async def slot(
        self,
        operation: str,
        *,
        deadline: float,
        max_wait_seconds: float,
        on_wait: Callable[[float], Awaitable[None]],
    ) -> AsyncGenerator[None]:
        while True:
            if self._slots.locked():
                await self.check_available(
                    operation, deadline=deadline, max_wait_seconds=max_wait_seconds
                )
            async with self._slots:
                await self.check_available(
                    operation,
                    deadline=deadline,
                    max_wait_seconds=max_wait_seconds,
                    shared=True,
                )
                now = self.clock.monotonic()
                cooldown = self._cooldown(operation)
                delay = cooldown.remaining(now)
                if delay <= 0:
                    yield
                    return
                cooldown.reserve(now + delay)
            await on_wait(delay)
            remaining = now + delay - self.clock.monotonic()
            if remaining > 0:
                await self.clock.sleep(remaining)

    async def check_available(
        self,
        operation: str,
        *,
        deadline: float,
        max_wait_seconds: float,
        shared: bool = False,
    ) -> None:
        await self._quota.check(operation, shared=shared)
        now = self.clock.monotonic()
        delay = self._cooldown(operation).remaining(now)
        if delay > 0 and (delay > max_wait_seconds or now + delay >= deadline):
            raise SpotifyRateLimitError(
                "The shared rate limit exceeds the request budget",
                operation=operation,
                retry_after=delay,
                local=True,
            )

    def _cooldown(self, operation: str) -> _Cooldown:
        if operation == _IMAGE_UPLOAD and self._upload.until > self._global.until:
            return self._upload
        return self._global


class _Cooldown:
    def __init__(self, interval_seconds: float) -> None:
        self.until = 0.0
        self._next = 0.0
        self._interval_seconds = interval_seconds

    def extend(self, now: float, seconds: float) -> bool:
        deadline = now + seconds
        if deadline <= self.until or seconds == 0:
            return False
        self.until = deadline
        self._next = max(self._next, deadline)
        return True

    def remaining(self, now: float) -> float:
        return self._next - now if self.until > now else 0.0

    def reserve(self, target: float) -> None:
        self._next = target + self._interval_seconds


def _validate_options(account_key: str, interval_seconds: float) -> None:
    if not account_key.strip():
        raise ValueError("account_key must not be empty")
    if (
        isinstance(interval_seconds, bool)
        or not math.isfinite(interval_seconds)
        or interval_seconds < 0
    ):
        raise ValueError("resume_interval_seconds must be finite and nonnegative")
