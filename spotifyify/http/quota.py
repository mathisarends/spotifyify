import logging
import math
from collections.abc import Callable
from typing import NamedTuple, Protocol

from spotifyify.exceptions import SpotifyQuotaExceededError, SpotifyQuotaStoreError
from spotifyify.http.clock import Clock

logger: logging.Logger = logging.getLogger(__name__)


class QuotaStore(Protocol):
    async def remaining_seconds(self, account_key: str, operation: str) -> float:
        """Return the TTL in seconds, or zero if the operation is available."""
        ...

    async def extend(self, account_key: str, operation: str, seconds: float) -> bool:
        """Atomically keep the longer TTL and report whether it changed."""
        ...


class _QuotaKey(NamedTuple):
    account: str
    operation: str


class MemoryQuotaStore:
    def __init__(self, *, clock: Clock | None = None) -> None:
        self._clock = clock if clock is not None else Clock()
        self._deadlines: dict[_QuotaKey, float] = {}

    async def remaining_seconds(self, account_key: str, operation: str) -> float:
        key = _QuotaKey(account_key, operation)
        remaining = self._deadlines.get(key, 0.0) - self._clock.monotonic()
        if remaining <= 0:
            self._deadlines.pop(key, None)
            return 0.0
        return remaining

    async def extend(self, account_key: str, operation: str, seconds: float) -> bool:
        key = _QuotaKey(account_key, operation)
        deadline = self._clock.monotonic() + seconds
        if seconds > 0 and deadline > self._deadlines.get(key, 0.0):
            self._deadlines[key] = deadline
            return True
        return False


class QuotaGate:
    def __init__(
        self,
        account_key: str,
        *,
        store: QuotaStore | None,
        clock: Clock,
        bucket: Callable[[str], str] | None,
    ) -> None:
        self._account = account_key
        self._bucket = bucket
        self._local = (
            store
            if isinstance(store, MemoryQuotaStore)
            else MemoryQuotaStore(clock=clock)
        )
        self._remote = store if store is not self._local else None

    async def record(self, operation: str, seconds: float) -> bool:
        key = self._key(operation)
        changed = await self._local.extend(self._account, key, seconds)
        if self._remote is None:
            return changed
        try:
            return await self._remote.extend(self._account, key, seconds)
        except Exception as exc:  # noqa: BLE001 -- preserve the original 429 and keep backend secrets out of logs
            logger.warning("Failed to share quota deadline (%s)", type(exc).__name__)
            return changed

    async def check(self, operation: str, *, shared: bool) -> None:
        key = self._key(operation)
        remaining = await self._local.remaining_seconds(self._account, key)
        if shared and remaining <= 0 and self._remote is not None:
            try:
                remaining = await self._remote.remaining_seconds(self._account, key)
                if not math.isfinite(remaining) or remaining < 0:
                    raise ValueError("Invalid quota TTL")
            except Exception as exc:
                raise SpotifyQuotaStoreError("Unable to read the shared quota") from exc
            if remaining > 0:
                await self._local.extend(self._account, key, remaining)
            remaining = await self._local.remaining_seconds(self._account, key)
        if remaining > 0:
            raise SpotifyQuotaExceededError(
                "Spotify quota exhausted for this operation",
                operation=operation,
                reason="QUOTA_EXCEEDED",
                retry_after=remaining,
                local=True,
            )

    def _key(self, operation: str) -> str:
        return self._bucket(operation) if self._bucket is not None else operation
