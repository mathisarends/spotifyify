import asyncio
import inspect
import logging
from collections.abc import Awaitable, Callable

from spotifyify.exceptions import retry_time
from spotifyify.http.context import RequestContext
from spotifyify.http.retry import (
    HttpMethod,
    RequestEvent,
    RequestEventKind,
    RetryEvent,
    RetryPolicy,
)

logger: logging.Logger = logging.getLogger(__name__)


class RequestObserver:
    def __init__(
        self,
        context: RequestContext,
        policy: RetryPolicy,
        *,
        method: HttpMethod,
        operation: str,
    ) -> None:
        self.attempt = 1
        self.operation = operation
        self._method = method
        self._context = context
        self._policy = policy

    async def waiting(self, seconds: float) -> None:
        await self.emit(
            RequestEventKind.WAIT_STARTED, status_code=429, wait_seconds=seconds
        )

    async def retry(self, event: RetryEvent) -> None:
        hook = self._context.retry_hook()
        if hook is not None:
            await self._notify(hook, event)

    async def emit(
        self,
        kind: RequestEventKind,
        *,
        status_code: int | None = None,
        reason: str | None = None,
        retry_after: float | None = None,
        wait_seconds: float | None = None,
    ) -> None:
        hook = self._context.event_hook()
        if hook is None:
            return
        event = RequestEvent(
            kind=kind,
            operation=self.operation,
            method=self._method,
            attempt=self.attempt,
            max_retries=self._policy.max_retries,
            status_code=status_code,
            reason=reason,
            retry_after=retry_after,
            wait_seconds=wait_seconds,
            retry_at=retry_time(
                wait_seconds if wait_seconds is not None else retry_after
            ),
        )
        await self._notify(hook, event)

    async def _notify[T](
        self, hook: Callable[[T], Awaitable[None] | None], event: T
    ) -> None:
        try:
            async with asyncio.timeout(self._policy.hook_timeout_seconds):
                result = hook(event)
                if inspect.isawaitable(result):
                    await result
        except Exception as exc:  # noqa: BLE001 -- isolate user hooks without logging their payloads
            logger.warning("Request observer failed (%s)", type(exc).__name__)
