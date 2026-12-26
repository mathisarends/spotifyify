from collections.abc import Iterable
from ipaddress import ip_address
from typing import Any


def page(limit: int, offset: int = 0, *, maximum: int = 50) -> None:
    integer("limit", limit, minimum=1, maximum=maximum)
    integer("offset", offset)


def playback_offset(value: dict[str, Any]) -> None:
    if set(value) == {"position"}:
        integer("offset.position", value["position"])
    elif set(value) == {"uri"}:
        uri(value["uri"])
    else:
        raise ValueError("offset must contain exactly one of position or uri")


def integer(
    name: str, value: int, *, minimum: int = 0, maximum: int | None = None
) -> None:
    if type(value) is not int or not _is_within(value, minimum, maximum):
        bound = f"{minimum}..{maximum}" if maximum is not None else f">= {minimum}"
        raise ValueError(f"{name} must be an integer {bound}")


def market(value: str | None) -> str | None:
    if value is None:
        return None
    if len(value) != 2 or not value.isascii() or not value.isalpha():
        raise ValueError("market/country must be a two-letter country code")
    return value.upper()


def _is_within(value: int, minimum: int, maximum: int | None) -> bool:
    return value >= minimum and (maximum is None or value <= maximum)


def uri(value: str, *, kinds: tuple[str, ...] = ("track", "episode")) -> str:
    if not isinstance(value, str):
        raise ValueError("Expected a Spotify URI")
    parts = value.split(":")
    if len(parts) != 3 or parts[0] != "spotify" or parts[1] not in kinds:
        raise ValueError(f"Expected a Spotify URI for {', '.join(kinds)}")
    spotify_id(parts[2])
    return value


def spotify_id(value: str) -> str:
    if not isinstance(value, str) or not _is_bare_id(value.strip()):
        raise ValueError(
            "Expected a nonempty Spotify ID, without a URI, URL, or path separators"
        )
    return value.strip()


def is_loopback_host(hostname: str | None) -> bool:
    try:
        return ip_address(hostname or "").is_loopback
    except ValueError:
        return False


def _is_bare_id(value: str) -> bool:
    return value not in {"", ".", ".."} and not any(
        character.isspace() or character in "/?#:,\\%" for character in value
    )


def normalize_scopes(scopes: Iterable[str] | str | None) -> list[str]:
    if scopes is None:
        return []
    if isinstance(scopes, str):
        scopes = [scopes]
    parts: set[str] = set()
    for scope in scopes:
        if not isinstance(scope, str):
            raise TypeError("Scopes must be strings")
        parts.update(scope.replace(",", " ").split())
    return sorted(parts)


def additional_types(values: Iterable[str]) -> str:
    kinds = coalesce_csv(values)
    if set(kinds.split(",")) - {"track", "episode"}:
        raise ValueError("Choose track or episode for additional_types")
    return kinds


def coalesce_csv(ids_or_uris: Iterable[str]) -> str:
    return ",".join(coalesce_items(ids_or_uris))


def coalesce_items(ids_or_uris: Iterable[str]) -> list[str]:
    if isinstance(ids_or_uris, (str, bytes)):
        raise ValueError(
            "Pass a collection of IDs or URIs, for example [item_id], "
            "rather than a single string"
        )
    result = []
    for value in ids_or_uris:
        if not isinstance(value, str):
            raise ValueError("IDs and URIs must be strings")
        if not value.strip():
            raise ValueError("IDs and URIs must not be blank")
        result.append(value.strip())
    return result
