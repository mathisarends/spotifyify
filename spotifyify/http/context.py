from contextvars import ContextVar
from dataclasses import dataclass, field

from spotifyify.http.retry_event import OnRetryHook


@dataclass(frozen=True, slots=True)
class RequestContext:
    access_token: ContextVar[str | None] = field(
        default_factory=lambda: ContextVar("spotify_access_token", default=None)
    )
    on_retry: ContextVar[OnRetryHook | None] = field(
        default_factory=lambda: ContextVar("spotify_retry_hook", default=None)
    )

    def token(self) -> str | None:
        return self.access_token.get()

    def retry_hook(self) -> OnRetryHook | None:
        return self.on_retry.get()


default_context = RequestContext()
