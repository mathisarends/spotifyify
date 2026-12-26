import asyncio
import base64
import copy
import logging
import time
from typing import Any
from urllib.parse import quote, urlparse

import httpx2
from pydantic import ValidationError

from spotifyify.cache_handler import CacheHandler, MemoryCacheHandler
from spotifyify.credentials import SpotifyCredentials
from spotifyify.exceptions import (
    SpotifyAPIError,
    SpotifyAuthError,
    SpotifyResponseError,
)
from spotifyify.http import parse_response
from spotifyify.oauth2.token import TokenInfo
from spotifyify.oauth2.views import TokenFormPayload
from spotifyify.validation import is_loopback_host, normalize_scopes

logger: logging.Logger = logging.getLogger(__name__)


_AUTHORIZE_URL = "https://accounts.spotify.com/authorize"


_TOKEN_URL = "https://accounts.spotify.com/api/token"


class SpotifyOAuth:
    def __init__(
        self,
        credentials: SpotifyCredentials,
        cache_handler: CacheHandler | None = None,
        # smelt: ignore-next[modeling/implicit-duration-unit] -- 0.9 keyword, seconds
        timeout: float = 10.0,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self.credentials = credentials
        self.cache_handler: CacheHandler = (
            cache_handler if cache_handler is not None else MemoryCacheHandler()
        )
        self.timeout = timeout
        self._http: httpx2.AsyncClient | None = None
        self._transport = transport
        self._closed = False
        self._token_info: TokenInfo | None = None
        self._app_token: TokenInfo | None = None
        self._cache_loaded = False
        self._refresh_revoked = False
        self._token_lock = asyncio.Lock()

    async def close(self) -> None:
        logger.debug("Closing Spotify OAuth HTTP client")
        if self._http is not None:
            await self._http.aclose()
        self._closed = True

    def _build_authorize_url(self, scope: str | None, state: str) -> str:
        client_id = self.credentials.client_id
        redirect_uri = _require_redirect_uri(self.credentials)
        if not client_id:
            raise SpotifyAuthError("Missing SPOTIFY_CLIENT_ID")

        params = [
            ("response_type", "code"),
            ("client_id", client_id),
            ("redirect_uri", redirect_uri),
            ("state", state),
            ("show_dialog", "true"),
        ]
        if scope:
            params.append(("scope", scope))

        query = "&".join(f"{key}={quote(value, safe='')}" for key, value in params)
        return f"{_AUTHORIZE_URL}?{query}"

    def authorization_url(
        self, *, state: str, scope: str | list[str] | tuple[str, ...] | None = None
    ) -> str:
        if not state:
            raise ValueError("state must not be empty")
        return self._build_authorize_url(self._normalize_scope(scope), state)

    async def exchange_code(
        self, code: str, *, scope: str | list[str] | tuple[str, ...] | None = None
    ) -> TokenInfo:
        if not code.strip():
            raise ValueError("code must not be empty")
        async with self._token_lock:
            issued = await self._request_token(
                TokenFormPayload(
                    grant_type="authorization_code",
                    code=code,
                    redirect_uri=_require_redirect_uri(self.credentials),
                )
            )
            if issued.scope is None:
                requested_scope = self._normalize_scope(scope)
                issued = copy.replace(issued, scope=requested_scope)
            self._save_token(issued)
            assert self._token_info is not None
            return self._token_info

    async def _get_token_locked(
        self, desired_scope: str | None, *, require_user: bool
    ) -> str:
        self._load_token()
        required_scope = desired_scope if require_user else None
        token = self._token_info
        if token and _can_serve(token, required_scope, require_user=require_user):
            return token.access_token

        refreshed = await self._refresh_token_info(required_scope)
        if refreshed and refreshed.permits(required_scope):
            return refreshed.access_token

        if require_user:
            missing = desired_scope or "a user token"
            raise SpotifyAuthError(
                f"User authorization required ({missing}). Use "
                "SpotifyOAuth.authorization_url() and exchange_code() with the "
                "required scopes, or supply a user token."
            )
        return await self._app_access_token()

    async def _refresh_token_info(self, required_scope: str | None) -> TokenInfo | None:
        token = self._token_info
        refresh_token = self._refresh_token_for(required_scope)
        if not refresh_token:
            return None
        try:
            refreshed = await self._request_token(
                TokenFormPayload(
                    grant_type="refresh_token", refresh_token=refresh_token
                )
            )
        except SpotifyAuthError as exc:
            if exc.code != "invalid_grant":
                raise
            self._forget_revoked_grant()
            raise SpotifyAuthError(
                "The user grant expired or was revoked. Reauthorize with "
                "SpotifyOAuth.authorization_url() and exchange_code().",
                code="invalid_grant",
            ) from exc
        if refreshed.refresh_token is None:
            refreshed = copy.replace(refreshed, refresh_token=refresh_token)
        if token and refreshed.scope is None:
            refreshed = copy.replace(refreshed, scope=token.scope)
        self._save_token(refreshed)
        return self._token_info

    async def _app_access_token(self) -> str:
        if self._app_token and not self._app_token.expired:
            return self._app_token.access_token
        issued = await self._request_token(
            TokenFormPayload(grant_type="client_credentials")
        )
        self._app_token = copy.replace(issued, auth_type="client_credentials", scope="")
        return self._app_token.access_token

    async def _request_token(self, payload: TokenFormPayload) -> TokenInfo:
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            **self._client_auth_header(),
        }
        logger.debug(
            "Requesting Spotify OAuth token: grant_type=%s", payload.grant_type
        )
        response = await self._post_token_form(payload, headers)
        return _read_token_response(response, grant_type=payload.grant_type)

    async def _post_token_form(
        self, payload: TokenFormPayload, headers: dict[str, str]
    ) -> httpx2.Response:
        if self._closed:
            raise SpotifyAuthError("OAuth provider is closed")
        if self._http is None:
            self._http = httpx2.AsyncClient(
                timeout=self.timeout, transport=self._transport
            )
        try:
            return await self._http.post(
                _TOKEN_URL,
                data=payload.model_dump(mode="json", exclude_none=True),
                headers=headers,
            )
        except httpx2.HTTPError as exc:
            logger.exception(
                "Spotify OAuth token request failed: grant_type=%s",
                payload.grant_type,
            )
            raise SpotifyAuthError(f"Token request failed: {exc}") from exc

    def _client_auth_header(self) -> dict[str, str]:
        client_id = self.credentials.client_id
        client_secret = self.credentials.client_secret
        if not client_id or not client_secret:
            raise SpotifyAuthError("Missing SPOTIFY_CLIENT_ID or SPOTIFY_CLIENT_SECRET")
        raw = f"{client_id}:{client_secret.get_secret_value()}".encode()
        encoded = base64.b64encode(raw).decode("ascii")
        return {"Authorization": f"Basic {encoded}"}

    def _load_token(self) -> None:
        if self._cache_loaded:
            return
        self._cache_loaded = True
        credentials = self.credentials
        if credentials.access_token:
            refresh_token = credentials.refresh_token
            token_info: Any = {
                "access_token": credentials.access_token.get_secret_value(),
                "refresh_token": refresh_token.get_secret_value()
                if refresh_token
                else None,
                "expires_at": credentials.token_expires_at,
                "scope": credentials.token_scopes,
                "auth_type": "user",
            }
        else:
            token_info = self.cache_handler.get_cached_token()
        if token_info is not None:
            try:
                self._token_info = TokenInfo.model_validate(token_info)
            except ValidationError:
                logger.warning("Ignoring invalid OAuth token cache")

    def _save_token(self, token: TokenInfo) -> None:
        logger.debug("Saving Spotify OAuth token")
        self._token_info = copy.replace(token, auth_type="user")
        self._cache_loaded = True
        self._refresh_revoked = False
        try:
            self.cache_handler.save_token_to_cache(
                self._token_info.model_dump(exclude_none=True)
            )
        except OSError as exc:
            raise SpotifyAuthError("Unable to persist the user token cache") from exc

    @property
    def token_info(self) -> TokenInfo | None:
        self._load_token()
        return self._token_info.model_copy(deep=True) if self._token_info else None

    async def get_access_token(
        self,
        require_user: bool,  # noqa: FBT001 -- 0.9 public positional argument
        scope: str | list[str] | tuple[str, ...] | None = None,
    ) -> str:
        if self._closed:
            raise SpotifyAuthError("OAuth provider is closed")
        desired_scope = self._normalize_scope(scope)
        async with self._token_lock:
            return await self._get_token_locked(
                desired_scope, require_user=require_user
            )

    async def refresh_access_token(
        self,
        rejected_token: str,
        *,
        require_user: bool,
        scope: str | list[str] | tuple[str, ...] | None = None,
    ) -> str | None:
        if self._closed:
            raise SpotifyAuthError("OAuth provider is closed")
        async with self._token_lock:
            self._load_token()
            token = self._token_info
            if token and token.access_token == rejected_token:
                if not token.refresh_token:
                    return None
                self._token_info = copy.replace(token, expires_at=0)
            elif self._app_token and self._app_token.access_token == rejected_token:
                self._app_token = None
            elif self._refresh_revoked:
                raise SpotifyAuthError(
                    "The user grant was revoked. Reauthorize with Spotify.",
                    code="invalid_grant",
                )
            return await self._get_token_locked(
                self._normalize_scope(scope), require_user=require_user
            )

    def _refresh_token_for(self, required_scope: str | None) -> str | None:
        if self._token_info:
            keeps_granted_scopes = self._token_info.permits(required_scope)
            return self._token_info.refresh_token if keeps_granted_scopes else None
        configured = self.credentials.refresh_token
        if configured is None or self._refresh_revoked:
            return None
        return configured.get_secret_value()

    def _forget_revoked_grant(self) -> None:
        self._token_info = None
        self._refresh_revoked = True
        try:
            self.cache_handler.delete_cached_token()
        except OSError as exc:
            raise SpotifyAuthError(
                "The user grant was revoked and its cache could not be removed",
                code="invalid_grant",
            ) from exc

    def _normalize_scope(
        self, scope: str | list[str] | tuple[str, ...] | None
    ) -> str | None:
        return " ".join(normalize_scopes(scope)) or None


# smelt: ignore-next[idioms/redundant-name-alias] -- 0.9 compatibility name
SpotifyifyOAuth = SpotifyOAuth


def _require_redirect_uri(credentials: SpotifyCredentials) -> str:
    if not credentials.redirect_uri:
        raise SpotifyAuthError(
            "Missing SPOTIFY_REDIRECT_URI for interactive user authorization."
        )
    parsed = urlparse(credentials.redirect_uri)
    names_a_host = parsed.hostname not in {None, "", "localhost"}
    carries_extras = parsed.username or parsed.password or parsed.fragment
    if not names_a_host or carries_extras:
        raise SpotifyAuthError(
            "Use an HTTPS redirect URI or an explicit loopback IP "
            "such as http://127.0.0.1:8888/callback"
        )
    loopback = is_loopback_host(parsed.hostname)
    if parsed.scheme != "https" and not (parsed.scheme == "http" and loopback):
        raise SpotifyAuthError("HTTP redirect URIs require an explicit loopback IP")
    return credentials.redirect_uri


def _can_serve(
    token: TokenInfo, required_scope: str | None, *, require_user: bool
) -> bool:
    if require_user and token.auth_type != "user":
        return False
    return not token.expired and token.permits(required_scope)


def _read_token_response(response: httpx2.Response, *, grant_type: str) -> TokenInfo:
    try:
        record = parse_response(response)
    except SpotifyResponseError as exc:
        raise SpotifyAuthError("Token request returned an invalid response") from exc
    except SpotifyAPIError as exc:
        error_code = exc.details.get("error")
        if not isinstance(error_code, str):
            error_code = None
        raise SpotifyAuthError(
            f"Token request failed: {exc.message}", code=error_code
        ) from exc
    if not isinstance(record, dict):
        logger.warning(
            "Spotify OAuth token request returned an unexpected response shape: "
            "grant_type=%s",
            grant_type,
        )
        raise SpotifyAuthError("Token request failed: unexpected response shape")
    logger.debug("Received Spotify OAuth token: grant_type=%s", grant_type)
    try:
        expires_in = record.get("expires_in")
        if type(expires_in) is not int or expires_in < 0:
            raise ValueError("Invalid expires_in")
        expires_at = int(time.time()) + expires_in
        return TokenInfo.model_validate({**record, "expires_at": expires_at})
    except ValueError as exc:
        raise SpotifyAuthError("Token request returned invalid token fields") from exc
