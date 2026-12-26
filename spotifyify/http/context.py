from contextvars import ContextVar
from dataclasses import dataclass, field

from spotifyify.http.retry import OnEventHook, OnRetryHook


@dataclass(frozen=True, slots=True)
class RequestContext:
    access_token: ContextVar[str | None] = field(
        default_factory=lambda: ContextVar("spotify_access_token", default=None)
    )
    on_retry: ContextVar[OnRetryHook | None] = field(
        default_factory=lambda: ContextVar("spotify_retry_hook", default=None)
    )
    on_event: ContextVar[OnEventHook | None] = field(
        default_factory=lambda: ContextVar("spotify_event_hook", default=None)
    )

    def token(self) -> str | None:
        return self.access_token.get()

    def retry_hook(self) -> OnRetryHook | None:
        return self.on_retry.get()

    def event_hook(self) -> OnEventHook | None:
        return self.on_event.get()


default_context: RequestContext = RequestContext()
