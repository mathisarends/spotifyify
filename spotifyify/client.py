import math
from collections.abc import Iterable
from types import TracebackType
from typing import Any, Self

import httpx2
from pydantic import BaseModel

from spotifyify.auth import AccessTokenProvider, RequestAuth
from spotifyify.config import ApiMode
from spotifyify.exceptions import SpotifyClientClosedError
from spotifyify.http import (
    HttpMethod,
    HttpRequest,
    HttpTransport,
    JsonPayload,
    QueryParams,
    RateLimiter,
    RequestContext,
    RetryPolicy,
    default_context,
    dump_params,
    dump_payload,
    parse_response,
    validate_response_model,
)
from spotifyify.validation import integer, normalize_scopes


class SpotifyAPIClient:
    # smelt: ignore-next[complexity/excess-constructor-parameters] -- 0.9 public API
    def __init__(
        self,
        token_provider: AccessTokenProvider,
        scopes: Iterable[str] | str | None,
        *,
        base_url: str,
        # smelt: ignore-next[modeling/implicit-duration-unit] -- 0.9 keyword, seconds
        timeout: float = 10.0,
        max_retries: int = 3,
        retry_backoff_seconds: float = 1.0,
        context: RequestContext | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
        retry_policy: RetryPolicy | None = None,
        api_mode: ApiMode | str = ApiMode.PERSONAL,
        concurrency: int = 8,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self._token_provider = token_provider
        self.api_mode: ApiMode = ApiMode(api_mode)
        integer("concurrency", concurrency, minimum=1)
        self.rate_limiter: RateLimiter = (
            rate_limiter if rate_limiter is not None else RateLimiter(concurrency)
        )
        self.concurrency: int = self.rate_limiter.concurrency
        self._scopes = normalize_scopes(scopes)
        self._context = context if context is not None else default_context
        self._closed = False
        self._transport = HttpTransport(
            base_url=base_url,
            timeout_seconds=_positive_seconds(timeout),
            retry_policy=_default_retry_policy(
                retry_policy,
                max_retries=max_retries,
                backoff_seconds=retry_backoff_seconds,
            ),
            context=self._context,
            transport=transport,
            rate_limiter=self.rate_limiter,
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.close()

    async def open(self) -> None:
        self._require_open()
        await self._transport.open()

    async def close(self) -> None:
        if not self._closed:
            try:
                await self._transport.close()
            finally:
                self._closed = True

    async def _request_json(
        self,
        method: HttpMethod,
        path: str,
        *,
        params: QueryParams | BaseModel | dict[str, Any] | None = None,
        payload: JsonPayload = None,
        content: str | bytes | None = None,
        require_user: bool = True,
        headers: dict[str, str] | None = None,
        response_model: type[BaseModel] | None = None,
        retry_safe: bool | None = None,
    ) -> Any:
        self._require_open()
        request_headers: dict[str, str] = {}
        if headers is not None:
            request_headers.update(headers)
        auth = None
        if not any(key.lower() == "authorization" for key in request_headers):
            token = self._context.token()
            if token is None:
                auth = RequestAuth(
                    self._token_provider, require_user, tuple(self._scopes)
                )
            else:
                request_headers["Authorization"] = f"Bearer {token}"

        request = HttpRequest(
            method=method,
            path=path,
            headers=request_headers,
            auth=auth,
            params=dump_params(params),
            json=None if content is not None else dump_payload(payload),
            content=content,
            retry_safe=retry_safe,
        )
        response = await self._transport.request(request)
        parsed = parse_response(
            response,
            operation=request.operation,
            allow_non_json=path.startswith("/me/player") and method != HttpMethod.GET,
        )
        return validate_response_model(parsed, response_model)

    def _require_open(self) -> None:
        if self._closed:
            raise SpotifyClientClosedError(
                "Spotify client is closed; create a new instance"
            )

    async def get(
        self,
        path: str,
        *,
        params: QueryParams | BaseModel | dict[str, Any] | None = None,
        require_user: bool = True,
        headers: dict[str, str] | None = None,
        response_model: type[BaseModel] | None = None,
        retry_safe: bool | None = None,
    ) -> Any:
        return await self._request_json(
            HttpMethod.GET,
            path,
            params=params,
            require_user=require_user,
            headers=headers,
            response_model=response_model,
            retry_safe=retry_safe,
        )

    async def post(
        self,
        path: str,
        *,
        params: QueryParams | BaseModel | dict[str, Any] | None = None,
        payload: JsonPayload = None,
        content: str | bytes | None = None,
        require_user: bool = True,
        headers: dict[str, str] | None = None,
        response_model: type[BaseModel] | None = None,
        retry_safe: bool | None = None,
    ) -> Any:
        return await self._request_json(
            HttpMethod.POST,
            path,
            params=params,
            payload=payload,
            content=content,
            require_user=require_user,
            headers=headers,
            response_model=response_model,
            retry_safe=retry_safe,
        )

    async def put(
        self,
        path: str,
        *,
        params: QueryParams | BaseModel | dict[str, Any] | None = None,
        payload: JsonPayload = None,
        content: str | bytes | None = None,
        require_user: bool = True,
        headers: dict[str, str] | None = None,
        response_model: type[BaseModel] | None = None,
        retry_safe: bool | None = None,
    ) -> Any:
        return await self._request_json(
            HttpMethod.PUT,
            path,
            params=params,
            payload=payload,
            content=content,
            require_user=require_user,
            headers=headers,
            response_model=response_model,
            retry_safe=retry_safe,
        )

    async def patch(
        self,
        path: str,
        *,
        params: QueryParams | BaseModel | dict[str, Any] | None = None,
        payload: JsonPayload = None,
        content: str | bytes | None = None,
        require_user: bool = True,
        headers: dict[str, str] | None = None,
        response_model: type[BaseModel] | None = None,
        retry_safe: bool | None = None,
    ) -> Any:
        return await self._request_json(
            HttpMethod.PATCH,
            path,
            params=params,
            payload=payload,
            content=content,
            require_user=require_user,
            headers=headers,
            response_model=response_model,
            retry_safe=retry_safe,
        )

    async def delete(
        self,
        path: str,
        *,
        params: QueryParams | BaseModel | dict[str, Any] | None = None,
        payload: JsonPayload = None,
        content: str | bytes | None = None,
        require_user: bool = True,
        headers: dict[str, str] | None = None,
        response_model: type[BaseModel] | None = None,
        retry_safe: bool | None = None,
    ) -> Any:
        return await self._request_json(
            HttpMethod.DELETE,
            path,
            params=params,
            payload=payload,
            content=content,
            require_user=require_user,
            headers=headers,
            response_model=response_model,
            retry_safe=retry_safe,
        )


# smelt: ignore-next[idioms/redundant-name-alias] -- 0.9 compatibility name
SpotifyClient = SpotifyAPIClient


def _positive_seconds(seconds: float) -> float:
    if isinstance(seconds, bool) or not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("timeout must be finite and positive")
    return seconds


def _default_retry_policy(
    retry_policy: RetryPolicy | None, *, max_retries: int, backoff_seconds: float
) -> RetryPolicy:
    if retry_policy is not None:
        return retry_policy
    return RetryPolicy(
        max_retries=max_retries, backoff_seconds=backoff_seconds, jitter=0.1
    )
