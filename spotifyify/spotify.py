from collections.abc import AsyncGenerator, Generator, Iterable
from contextlib import asynccontextmanager, contextmanager
from functools import cached_property
from types import TracebackType
from typing import Self

import httpx2

from spotifyify.auth import AccessTokenProvider
from spotifyify.cache_handler import CacheFileHandler, CacheHandler
from spotifyify.client import SpotifyAPIClient
from spotifyify.config import ApiMode
from spotifyify.credentials import SpotifyCredentials
from spotifyify.http import (
    OnEventHook,
    OnRetryHook,
    RateLimiter,
    RequestContext,
    RetryPolicy,
)
from spotifyify.namespaces import (
    Albums,
    Artists,
    Audiobooks,
    Browse,
    Chapters,
    Episodes,
    Library,
    Player,
    Playlists,
    Search,
    Shows,
    Tracks,
    Users,
)
from spotifyify.oauth2 import SpotifyOAuth, SpotifyScope
from spotifyify.validation import normalize_scopes


class SpotifyClient:
    # smelt: ignore-next[complexity/excess-constructor-parameters] -- 0.9 public API
    def __init__(
        self,
        credentials: SpotifyCredentials | None = None,
        scopes: Iterable[SpotifyScope | str] | str | None = None,
        cache_handler: CacheHandler | None = None,
        # smelt: ignore-next[modeling/implicit-duration-unit] -- 0.9 keyword, seconds
        timeout: float = 10.0,
        max_retries: int = 3,
        retry_backoff_seconds: float = 1.0,
        *,
        token_provider: AccessTokenProvider | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
        cache_profile: str = "default",
        retry_policy: RetryPolicy | None = None,
        api_mode: ApiMode | str = ApiMode.PERSONAL,
        concurrency: int = 8,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self._scopes = normalize_scopes(scopes)
        self._oauth: SpotifyOAuth | None = None
        provider = token_provider
        if provider is None:
            self._oauth = _default_oauth(
                credentials,
                cache_handler,
                cache_profile=cache_profile,
                timeout_seconds=timeout,
            )
            provider = self._oauth
        self._http = SpotifyAPIClient(
            token_provider=provider,
            scopes=self._scopes,
            base_url="https://api.spotify.com/v1",
            timeout=timeout,
            max_retries=max_retries,
            retry_backoff_seconds=retry_backoff_seconds,
            context=self._context,
            transport=transport,
            retry_policy=retry_policy,
            api_mode=api_mode,
            concurrency=concurrency,
            rate_limiter=rate_limiter,
        )

    async def aclose(self) -> None:
        try:
            await self._http.close()
        finally:
            if self._oauth is not None:
                await self._oauth.close()

    close = aclose

    async def __aenter__(self) -> Self:
        await self._http.open()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    @cached_property
    def _context(self) -> RequestContext:
        return RequestContext()

    @contextmanager
    def retry_hook(self, hook: OnRetryHook) -> Generator[None]:
        token = self._context.on_retry.set(hook)
        try:
            yield
        finally:
            self._context.on_retry.reset(token)

    @asynccontextmanager
    async def request_context(
        self,
        *,
        access_token: str | None = None,
        on_retry: OnRetryHook | None = None,
        on_event: OnEventHook | None = None,
    ) -> AsyncGenerator[None]:
        if access_token is not None and not access_token.strip():
            raise ValueError("access_token must not be empty")
        access = (
            self._context.access_token.set(access_token)
            if access_token is not None
            else None
        )
        retry = self._context.on_retry.set(on_retry) if on_retry is not None else None
        event = self._context.on_event.set(on_event) if on_event is not None else None
        try:
            yield
        finally:
            if event is not None:
                self._context.on_event.reset(event)
            if retry is not None:
                self._context.on_retry.reset(retry)
            if access is not None:
                self._context.access_token.reset(access)

    session = request_context

    @asynccontextmanager
    async def user_token(self, access_token: str) -> AsyncGenerator[None]:
        async with self.request_context(access_token=access_token):
            yield

    @property
    def http(self) -> SpotifyAPIClient:
        return self._http

    @cached_property
    def search(self) -> Search:
        return Search(self._http)

    @cached_property
    def tracks(self) -> Tracks:
        return Tracks(self._http)

    @cached_property
    def artists(self) -> Artists:
        return Artists(self._http)

    @cached_property
    def albums(self) -> Albums:
        return Albums(self._http)

    @cached_property
    def audiobooks(self) -> Audiobooks:
        return Audiobooks(self._http)

    @cached_property
    def chapters(self) -> Chapters:
        return Chapters(self._http)

    @cached_property
    def browse(self) -> Browse:
        return Browse(self._http)

    @cached_property
    def playlists(self) -> Playlists:
        return Playlists(self._http)

    @cached_property
    def player(self) -> Player:
        return Player(self._http)

    @cached_property
    def library(self) -> Library:
        return Library(self._http)

    @cached_property
    def shows(self) -> Shows:
        return Shows(self._http)

    @cached_property
    def episodes(self) -> Episodes:
        return Episodes(self._http)

    @cached_property
    def users(self) -> Users:
        return Users(self._http)


def _default_oauth(
    credentials: SpotifyCredentials | None,
    cache_handler: CacheHandler | None,
    *,
    cache_profile: str,
    timeout_seconds: float,
) -> SpotifyOAuth:
    configuration = credentials if credentials is not None else SpotifyCredentials()
    cache = (
        cache_handler
        if cache_handler is not None
        else CacheFileHandler(client_id=configuration.client_id, profile=cache_profile)
    )
    return SpotifyOAuth(configuration, cache_handler=cache, timeout=timeout_seconds)
