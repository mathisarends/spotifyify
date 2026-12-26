from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class AccessTokenProvider(Protocol):
    async def get_access_token(
        self,
        *,
        require_user: bool,
        scope: str | list[str] | tuple[str, ...] | None = None,
    ) -> str:
        """Return a bearer token, a user token with the given scopes if required."""
        ...


@runtime_checkable
class RefreshingTokenProvider(AccessTokenProvider, Protocol):
    async def refresh_access_token(
        self,
        rejected_token: str,
        *,
        require_user: bool,
        scope: str | list[str] | tuple[str, ...] | None = None,
    ) -> str | None:
        """Replace a rejected token once, reusing a concurrent refresh if available."""
        ...


@dataclass(frozen=True, slots=True)
class RequestAuth:
    provider: AccessTokenProvider
    require_user: bool
    scopes: tuple[str, ...]

    async def token(self) -> str:
        return await self.provider.get_access_token(
            require_user=self.require_user, scope=list(self.scopes)
        )

    async def refresh(self, rejected_token: str) -> str | None:
        if not isinstance(self.provider, RefreshingTokenProvider):
            return None
        return await self.provider.refresh_access_token(
            rejected_token, require_user=self.require_user, scope=list(self.scopes)
        )
