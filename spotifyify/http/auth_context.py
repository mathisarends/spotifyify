from contextvars import ContextVar

from spotifyify.http.context import default_context

current_access_token: ContextVar[str | None] = default_context.access_token
