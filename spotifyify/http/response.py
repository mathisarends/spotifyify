import logging
from dataclasses import dataclass
from typing import Any, Self

import httpx2
from pydantic import BaseModel, JsonValue, ValidationError

from spotifyify.exceptions import (
    SpotifyAPIError,
    SpotifyQuotaExceededError,
    SpotifyRateLimitError,
    SpotifyResponseError,
    retry_time,
)
from spotifyify.http.retry import RetryPolicy, parse_retry_after

logger: logging.Logger = logging.getLogger(__name__)

type JsonResponse = dict[str, JsonValue] | list[JsonValue] | None


@dataclass(frozen=True, slots=True)
class RateLimit:
    quota: bool
    retry_after: float | None
    delay_seconds: float
    retry_allowed: bool

    @property
    def reason(self) -> str:
        return "QUOTA_EXCEEDED" if self.quota else "rate_limit"

    @classmethod
    def from_response(
        cls, response: httpx2.Response, policy: RetryPolicy, retries: int
    ) -> Self:
        try:
            data = response.json()
        except ValueError:
            data = None
        quota = _rate_limit_reason(data) == "QUOTA_EXCEEDED"
        seconds = parse_retry_after(response.headers.get("Retry-After"))
        if seconds is not None and retry_time(seconds) is not None:
            return cls(quota, seconds, seconds, not quota)
        fallback = policy.max_wait_seconds if quota else policy.retry_delay(retries)
        return cls(quota, seconds, max(1.0, fallback), not quota and seconds is None)


def parse_response(
    response: httpx2.Response,
    *,
    allow_non_json: bool = False,
    operation: str | None = None,
) -> JsonResponse:
    if response.status_code == 204:
        return None

    if not 200 <= response.status_code < 300:
        api_error = _decode_api_error(response, operation)
        logger.warning(
            "Spotify API returned an error response: status_code=%d",
            response.status_code,
        )
        raise api_error

    if not response.content:
        return None

    try:
        return response.json()
    except ValueError as exc:
        if allow_non_json:
            return None
        raise SpotifyResponseError(
            f"Expected JSON response, received HTTP {response.status_code}"
        ) from exc


def _decode_api_error(
    response: httpx2.Response, operation: str | None
) -> SpotifyAPIError:
    try:
        data = response.json()
        error = data.get("error", data) if isinstance(data, dict) else data
        message = (
            error.get("message", response.text)
            if isinstance(error, dict)
            else str(error)
        )
        if isinstance(data, dict) and isinstance(error, str):
            message = data.get("error_description", message)
    except ValueError:
        data = None
        message = response.text

    if response.status_code == 429:
        reason = _rate_limit_reason(data)
        error_type = (
            SpotifyQuotaExceededError
            if reason == "QUOTA_EXCEEDED"
            else SpotifyRateLimitError
        )
        return error_type(
            message,
            data if isinstance(data, dict) else {},
            retry_after=parse_retry_after(response.headers.get("Retry-After")),
            reason=reason,
            operation=operation,
        )
    return SpotifyAPIError(
        response.status_code,
        message,
        data if isinstance(data, dict) else {},
    )


def _rate_limit_reason(data: Any) -> str | None:
    error = data.get("error", data) if isinstance(data, dict) else None
    reason = error.get("reason") if isinstance(error, dict) else None
    return reason if isinstance(reason, str) else None


def validate_response_model(
    parsed: JsonResponse,
    response_model: type[BaseModel] | None,
) -> Any:
    if response_model is None:
        return parsed
    return validate_model(response_model, parsed)


def validate_model[T: BaseModel](model: type[T], data: Any) -> T:
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        fields = ", ".join(
            ".".join(map(str, error["loc"]))
            for error in exc.errors(include_input=False)[:5]
        )
        raise SpotifyResponseError(
            f"Invalid {model.__name__} response ({fields or 'unexpected shape'})"
        ) from exc


def list_response(data: Any, key: str | None = None) -> list[Any]:
    if key is not None:
        data = object_response(data).get(key)
    if not isinstance(data, list):
        raise SpotifyResponseError(
            f"Expected a list response{f' in {key}' if key else ''}"
        )
    return data


def object_response(data: Any) -> dict[str, JsonValue]:
    if not isinstance(data, dict):
        raise SpotifyResponseError("Expected an object response")
    return data
