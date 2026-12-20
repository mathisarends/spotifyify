import asyncio
import inspect
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2

from spotifyify.exceptions import SpotifyTransportError
from spotifyify.http.context import RequestContext, default_context
from spotifyify.http.retry_event import RetryEvent
from spotifyify.http.retry_policy import HttpMethod, RetryDecision, RetryPolicy
from spotifyify.http.serialization import SerializedJsonPayload

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class HttpRequest:
    method: HttpMethod
    path: str
    headers: Mapping[str, str]
    params: Mapping[str, Any] | None = None
    json: SerializedJsonPayload = None
    content: str | bytes | None = None
    retry_safe: bool | None = None


class HttpTransport:
    def __init__(
        self,
        *,
        base_url: str,
        timeout_seconds: float,
        retry_policy: RetryPolicy,
        context: RequestContext | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url
        self._timeout_seconds = timeout_seconds
        self._retry_policy = retry_policy
        self._client: httpx2.AsyncClient | None = None
        self._context = context if context is not None else default_context
        self._transport = transport
        self._cooldown_until = 0.0

    async def request(self, request: HttpRequest) -> httpx2.Response:
        client = await self._open_client()
        retries_used = 0
        while True:
            await self._wait_cooldown()
            logger.debug(
                "Sending HTTP request: method=%s path=%s attempt=%d/%d",
                request.method.value,
                request.path,
                retries_used + 1,
                self._retry_policy.max_retries + 1,
            )
            response = await _send(client, request)
            if _quota_exhausted(response):
                return response
            retry = self._retry_policy.next_retry(
                method=request.method,
                status_code=response.status_code,
                retry_after=response.headers.get("Retry-After"),
                retries_used=retries_used,
                retry_safe=request.retry_safe,
            )
            if retry is None:
                return response
            await self._prepare_retry(request, response, retry)
            retries_used += 1

    async def open(self) -> None:
        await self._open_client()

    async def close(self) -> None:
        if self._client is None:
            return
        logger.debug("Closing HTTP transport: base_url=%s", self._base_url)
        await self._client.aclose()
        self._client = None

    async def _open_client(self) -> httpx2.AsyncClient:
        if self._client is None:
            logger.debug("Opening HTTP transport: base_url=%s", self._base_url)
            self._client = httpx2.AsyncClient(
                base_url=self._base_url,
                timeout=self._timeout_seconds,
                transport=self._transport,
            )
        return self._client

    async def _prepare_retry(
        self, request: HttpRequest, response: httpx2.Response, retry: RetryDecision
    ) -> None:
        rate_limited = response.status_code == 429
        if rate_limited:
            self._cooldown_until = max(
                self._cooldown_until,
                asyncio.get_running_loop().time() + retry.delay_seconds,
            )
        retry_event = RetryEvent(
            method=request.method,
            path=request.path,
            response=response,
            retry_number=retry.retry_number,
            max_retries=retry.max_retries,
            retry_in_seconds=retry.delay_seconds,
            retry_at=datetime.now(UTC) + timedelta(seconds=retry.delay_seconds),
        )
        logger.warning(
            "Retrying HTTP request: method=%s path=%s status_code=%d "
            "retry_in_seconds=%s retry=%d/%d",
            request.method.value,
            request.path,
            response.status_code,
            retry.delay_seconds,
            retry_event.retry_number,
            retry_event.max_retries,
        )
        if (hook := self._context.retry_hook()) is not None:
            result = hook(retry_event)
            if inspect.isawaitable(result):
                await result
        if not rate_limited:
            await asyncio.sleep(retry.delay_seconds)

    async def _wait_cooldown(self) -> None:
        while True:
            deadline = self._cooldown_until
            delay = deadline - asyncio.get_running_loop().time()
            if delay > 0:
                await asyncio.sleep(delay)
            if deadline == self._cooldown_until:
                return


async def _send(client: httpx2.AsyncClient, request: HttpRequest) -> httpx2.Response:
    try:
        response = await client.request(
            request.method.value,
            request.path,
            headers=dict(request.headers),
            params=dict(request.params) if request.params is not None else None,
            json=request.json,
            content=request.content,
        )
    except httpx2.HTTPError as exc:
        logger.exception(
            "HTTP request failed: method=%s path=%s",
            request.method.value,
            request.path,
        )
        raise SpotifyTransportError(
            f"HTTP request failed: {request.method.value} {request.path} "
            f"({type(exc).__name__})"
        ) from exc
    logger.debug(
        "Received HTTP response: method=%s path=%s status_code=%d",
        request.method.value,
        request.path,
        response.status_code,
    )
    return response


def _quota_exhausted(response: httpx2.Response) -> bool:
    if response.status_code != 429:
        return False
    try:
        error = response.json().get("error", {})
    except (ValueError, AttributeError):
        return False
    return isinstance(error, dict) and error.get("reason") == "QUOTA_EXCEEDED"
