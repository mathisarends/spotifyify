import math
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

import httpx2

from spotifyify.validation import integer

_RETRYABLE_SERVER_ERROR_STATUS_CODES = frozenset({500, 502, 503, 504})


def parse_retry_after(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


class HttpMethod(StrEnum):
    GET = "GET"
    POST = "POST"
    PUT = "PUT"
    PATCH = "PATCH"
    DELETE = "DELETE"
    HEAD = "HEAD"
    OPTIONS = "OPTIONS"


_IDEMPOTENT_METHODS = frozenset(
    {
        HttpMethod.GET,
        HttpMethod.PUT,
        HttpMethod.DELETE,
        HttpMethod.HEAD,
        HttpMethod.OPTIONS,
    }
)


@dataclass(frozen=True, slots=True)
class RetryDecision:
    retry_number: int
    max_retries: int
    delay_seconds: float


class RetryPolicy:
    def __init__(
        self,
        max_retries: int = 3,
        backoff_seconds: float = 1.0,
        *,
        max_backoff_seconds: float = 30.0,
        max_wait_seconds: float = 60.0,
        jitter: float = 0.0,
        max_elapsed_seconds: float = 90.0,
        hook_timeout_seconds: float = 1.0,
    ) -> None:
        integer("max_retries", max_retries)
        self.max_retries = max_retries
        self.backoff_seconds: float = _finite_nonnegative(
            "backoff_seconds", backoff_seconds
        )
        self.max_backoff_seconds: float = _finite_nonnegative(
            "max_backoff_seconds", max_backoff_seconds
        )
        self.max_wait_seconds: float = _finite_nonnegative(
            "max_wait_seconds", max_wait_seconds
        )
        self.jitter: float = _finite_nonnegative("jitter", jitter)
        self.max_elapsed_seconds: float = _positive(
            "max_elapsed_seconds", max_elapsed_seconds
        )
        self.hook_timeout_seconds: float = _positive(
            "hook_timeout_seconds", hook_timeout_seconds
        )

    def next_retry(
        self,
        *,
        method: HttpMethod,
        status_code: int | None,
        retries_used: int,
        retry_after: str | None = None,
        retry_safe: bool | None = None,
    ) -> RetryDecision | None:
        if retries_used >= self.max_retries:
            return None
        if not self.should_retry(method, status_code, retry_safe=retry_safe):
            return None

        delay = self.retry_delay(retries_used, retry_after=retry_after)
        if delay > self.max_wait_seconds:
            return None

        return RetryDecision(
            retry_number=retries_used + 1,
            max_retries=self.max_retries,
            delay_seconds=delay,
        )

    def should_retry(
        self,
        method: HttpMethod,
        status_code: int | None,
        *,
        retry_safe: bool | None = None,
    ) -> bool:
        if status_code == 429:
            return True
        if status_code is None:
            return (
                method in {HttpMethod.GET, HttpMethod.HEAD, HttpMethod.OPTIONS}
                and retry_safe is not False
            )
        return (
            method in _IDEMPOTENT_METHODS if retry_safe is None else retry_safe
        ) and status_code in _RETRYABLE_SERVER_ERROR_STATUS_CODES

    def retry_delay(self, attempt: int, *, retry_after: str | None = None) -> float:
        if (seconds := parse_retry_after(retry_after)) is not None:
            return seconds
        base = min(
            self.max_backoff_seconds, self.backoff_seconds * (2 ** min(attempt, 30))
        )
        return min(
            self.max_backoff_seconds, base + random.uniform(0, base * self.jitter)
        )


@dataclass(frozen=True, slots=True)
class RetryEvent:
    method: HttpMethod
    path: str
    response: httpx2.Response = field(repr=False)
    retry_number: int
    max_retries: int
    retry_in_seconds: float
    retry_at: datetime

    @property
    def status_code(self) -> int:
        return self.response.status_code

    @property
    def retry_after(self) -> float:
        return self.retry_in_seconds

    @property
    def server_retry_after(self) -> float | None:
        return parse_retry_after(self.response.headers.get("Retry-After"))


class RequestEventKind(StrEnum):
    RATE_LIMITED = "rate_limited"
    QUOTA_EXCEEDED = "quota_exceeded"
    WAIT_STARTED = "wait_started"
    RETRY_SCHEDULED = "retry_scheduled"
    TOKEN_REFRESHED = "token_refreshed"
    GAVE_UP = "gave_up"


@dataclass(frozen=True, slots=True)
class RequestEvent:
    kind: RequestEventKind
    operation: str
    method: HttpMethod
    attempt: int
    max_retries: int
    status_code: int | None = None
    reason: str | None = None
    retry_after: float | None = None
    wait_seconds: float | None = None
    retry_at: datetime | None = None


type OnRetryHook = Callable[[RetryEvent], Awaitable[None] | None]
type OnEventHook = Callable[[RequestEvent], Awaitable[None] | None]


def _positive(name: str, value: float) -> float:
    if _finite_nonnegative(name, value) == 0:
        raise ValueError(f"{name} must be positive")
    return value


def _finite_nonnegative(name: str, value: float) -> float:
    if isinstance(value, bool) or not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be finite and greater than or equal to 0")
    return value
