import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Self

import httpx2

from spotifyify.auth import RequestAuth
from spotifyify.exceptions import (
    SpotifyAuthError,
    SpotifyQuotaStoreError,
    SpotifyRateLimitError,
    SpotifyTimeoutError,
    SpotifyTransportError,
    retry_time,
)
from spotifyify.http.context import RequestContext, default_context
from spotifyify.http.observer import RequestObserver
from spotifyify.http.operation import operation_name
from spotifyify.http.rate_limiter import RateLimiter
from spotifyify.http.response import RateLimit
from spotifyify.http.retry import (
    HttpMethod,
    RequestEventKind,
    RetryDecision,
    RetryEvent,
    RetryPolicy,
    parse_retry_after,
)
from spotifyify.http.serialization import QueryValue, SerializedJsonPayload

logger: logging.Logger = logging.getLogger(__name__)

_TRANSIENT_ERRORS = (
    httpx2.ConnectError,
    httpx2.ConnectTimeout,
    httpx2.ReadError,
    httpx2.ReadTimeout,
    httpx2.RemoteProtocolError,
)


@dataclass(frozen=True, slots=True)
class HttpRequest:
    method: HttpMethod
    path: str
    headers: Mapping[str, str] = field(repr=False)
    params: Mapping[str, QueryValue] | None = None
    json: SerializedJsonPayload = None
    content: str | bytes | None = field(default=None, repr=False)
    retry_safe: bool | None = None
    auth: RequestAuth | None = field(default=None, repr=False)

    @property
    def operation(self) -> str:
        return operation_name(self.method, self.path)

    def authorized(self, token: str) -> Self:
        return replace(
            self, headers={**self.headers, "Authorization": f"Bearer {token}"}
        )


class HttpTransport:
    def __init__(
        self,
        *,
        base_url: str,
        timeout_seconds: float,
        retry_policy: RetryPolicy,
        context: RequestContext | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self._base_url = base_url
        self._timeout_seconds = timeout_seconds
        self._policy = retry_policy
        self._client: httpx2.AsyncClient | None = None
        self._context = context if context is not None else default_context
        self._transport = transport
        self._limiter = rate_limiter if rate_limiter is not None else RateLimiter()
        self._clock = self._limiter.clock

    async def request(self, request: HttpRequest) -> httpx2.Response:
        observer = RequestObserver(
            self._context,
            self._policy,
            method=request.method,
            operation=request.operation,
        )
        budget = asyncio.timeout(self._policy.max_elapsed_seconds)
        deadline = self._clock.monotonic() + self._policy.max_elapsed_seconds
        try:
            async with budget:
                return await self._execute(request, observer, deadline)
        except SpotifyAuthError:
            await observer.emit(RequestEventKind.GAVE_UP, reason="authorization")
            raise
        except SpotifyQuotaStoreError:
            await observer.emit(RequestEventKind.GAVE_UP, reason="quota_store")
            raise
        except SpotifyRateLimitError as exc:
            await observer.emit(
                RequestEventKind.GAVE_UP,
                status_code=429,
                reason=exc.reason or "cooldown",
                wait_seconds=exc.retry_after,
            )
            raise
        except TimeoutError as exc:
            if not budget.expired():
                raise
            await observer.emit(RequestEventKind.GAVE_UP, reason="timeout")
            raise SpotifyTimeoutError(
                f"Request budget exhausted for {observer.operation}"
            ) from exc

    async def open(self) -> None:
        await self._open_client()

    async def close(self) -> None:
        if self._client is None:
            return
        logger.debug("Closing HTTP transport: base_url=%s", self._base_url)
        await self._client.aclose()
        self._client = None

    async def _execute(
        self, request: HttpRequest, observer: RequestObserver, deadline: float
    ) -> httpx2.Response:
        retries = 0
        auth = request.auth
        if auth is not None:
            await self._limiter.check_available(
                observer.operation,
                deadline=deadline,
                max_wait_seconds=self._policy.max_wait_seconds,
            )
            token = await auth.token()
            request = request.authorized(token)
        while True:
            try:
                response, limit = await self._attempt(
                    request, observer, deadline=deadline, retries=retries
                )
            except httpx2.HTTPError as error:
                if not await self._retry_network(
                    request, error, observer, retries=retries, deadline=deadline
                ):
                    raise SpotifyTransportError(
                        f"HTTP request failed: {observer.operation} "
                        f"({type(error).__name__})"
                    ) from error
            else:
                if response.status_code < 400:
                    return response
                if response.status_code == 401 and auth is not None:
                    rejected = request.headers["Authorization"].removeprefix("Bearer ")
                    replacement = await auth.refresh(rejected)
                    auth = None
                    if replacement and replacement != rejected:
                        request = request.authorized(replacement)
                        await observer.emit(
                            RequestEventKind.TOKEN_REFRESHED, status_code=401
                        )
                        observer.attempt += 1
                        continue
                retry = self._retry_decision(request, response, limit, retries=retries)
                if not await self._schedule(
                    request,
                    observer,
                    retry,
                    response=response,
                    deadline=deadline,
                    reason=limit.reason if limit is not None else None,
                ):
                    return response
            retries += 1
            observer.attempt += 1

    async def _attempt(
        self,
        request: HttpRequest,
        observer: RequestObserver,
        *,
        deadline: float,
        retries: int,
    ) -> tuple[httpx2.Response, RateLimit | None]:
        client = await self._open_client()
        async with self._limiter.slot(
            observer.operation,
            deadline=deadline,
            max_wait_seconds=self._policy.max_wait_seconds,
            on_wait=observer.waiting,
        ):
            logger.debug("Sending %s attempt=%d", observer.operation, observer.attempt)
            response = await client.request(
                request.method.value,
                request.path,
                headers=dict(request.headers),
                params=dict(request.params) if request.params is not None else None,
                json=request.json,
                content=request.content,
            )
            if response.status_code != 429:
                return response, None
            limit = RateLimit.from_response(response, self._policy, retries)
            extended = await self._limiter.record(
                observer.operation,
                limit.delay_seconds,
                quota=limit.quota,
            )
        if extended or limit.delay_seconds == 0:
            kind = (
                RequestEventKind.QUOTA_EXCEEDED
                if limit.quota
                else RequestEventKind.RATE_LIMITED
            )
            await observer.emit(
                kind,
                status_code=429,
                reason=limit.reason,
                retry_after=limit.retry_after,
                wait_seconds=limit.delay_seconds,
            )
        return response, limit

    async def _open_client(self) -> httpx2.AsyncClient:
        if self._client is None:
            logger.debug("Opening HTTP transport: base_url=%s", self._base_url)
            self._client = httpx2.AsyncClient(
                base_url=self._base_url,
                timeout=self._timeout_seconds,
                transport=self._transport,
            )
        return self._client

    def _retry_decision(
        self,
        request: HttpRequest,
        response: httpx2.Response,
        limit: RateLimit | None,
        *,
        retries: int,
    ) -> RetryDecision | None:
        if limit is not None and not limit.retry_allowed:
            return None
        retry_after = (
            str(limit.delay_seconds)
            if limit is not None
            else response.headers.get("Retry-After")
        )
        return self._policy.next_retry(
            method=request.method,
            status_code=response.status_code,
            retry_after=retry_after,
            retries_used=retries,
            retry_safe=request.retry_safe,
        )

    async def _retry_network(
        self,
        request: HttpRequest,
        error: httpx2.HTTPError,
        observer: RequestObserver,
        *,
        retries: int,
        deadline: float,
    ) -> bool:
        retry = None
        if isinstance(error, _TRANSIENT_ERRORS):
            retry = self._policy.next_retry(
                method=request.method,
                status_code=None,
                retries_used=retries,
                retry_safe=request.retry_safe,
            )
        return await self._schedule(
            request,
            observer,
            retry,
            reason=type(error).__name__,
            deadline=deadline,
        )

    async def _schedule(
        self,
        request: HttpRequest,
        observer: RequestObserver,
        retry: RetryDecision | None,
        *,
        deadline: float,
        response: httpx2.Response | None = None,
        reason: str | None = None,
    ) -> bool:
        status = response.status_code if response is not None else None
        server_delay = (
            parse_retry_after(response.headers.get("Retry-After"))
            if response is not None
            else None
        )
        if retry is None or self._clock.monotonic() + retry.delay_seconds >= deadline:
            await observer.emit(
                RequestEventKind.GAVE_UP,
                status_code=status,
                retry_after=server_delay,
                reason="budget" if retry is not None else reason,
            )
            return False
        logger.warning(
            "Retrying %s status_code=%s retry_in_seconds=%s retry=%d/%d",
            observer.operation,
            status,
            retry.delay_seconds,
            retry.retry_number,
            retry.max_retries,
        )
        await observer.emit(
            RequestEventKind.RETRY_SCHEDULED,
            status_code=status,
            reason=reason,
            retry_after=server_delay,
            wait_seconds=retry.delay_seconds,
        )
        target = retry_time(retry.delay_seconds)
        if response is not None and target is not None:
            await observer.retry(
                RetryEvent(
                    method=request.method,
                    path=request.path,
                    response=response,
                    retry_number=retry.retry_number,
                    max_retries=retry.max_retries,
                    retry_in_seconds=retry.delay_seconds,
                    retry_at=target,
                )
            )
        if status != 429:
            await self._clock.sleep(retry.delay_seconds)
        return True
