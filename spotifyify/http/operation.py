import re

from spotifyify.http.retry import HttpMethod

_PATHS = (
    "/albums",
    "/albums/{id}",
    "/albums/{id}/tracks",
    "/artists",
    "/artists/{id}",
    "/artists/{id}/albums",
    "/artists/{id}/top-tracks",
    "/artists/{id}/related-artists",
    "/audiobooks",
    "/audiobooks/{id}",
    "/audiobooks/{id}/chapters",
    "/browse/categories",
    "/browse/categories/{category_id}",
    "/browse/new-releases",
    "/chapters",
    "/chapters/{id}",
    "/episodes",
    "/episodes/{id}",
    "/markets",
    "/me",
    "/me/albums",
    "/me/audiobooks",
    "/me/episodes",
    "/me/following",
    "/me/library",
    "/me/library/contains",
    "/me/player",
    "/me/player/currently-playing",
    "/me/player/devices",
    "/me/player/next",
    "/me/player/pause",
    "/me/player/play",
    "/me/player/previous",
    "/me/player/queue",
    "/me/player/recently-played",
    "/me/player/repeat",
    "/me/player/seek",
    "/me/player/shuffle",
    "/me/player/volume",
    "/me/playlists",
    "/me/shows",
    "/me/top/{type}",
    "/me/tracks",
    "/playlists/{playlist_id}",
    "/playlists/{playlist_id}/images",
    "/playlists/{playlist_id}/items",
    "/search",
    "/shows",
    "/shows/{id}",
    "/shows/{id}/episodes",
    "/tracks",
    "/tracks/{id}",
    "/users/{user_id}",
    "/users/{user_id}/playlists",
)
_TEMPLATES = tuple(
    (path, re.compile(re.sub(r"{\w+}", "[^/]+", path))) for path in _PATHS
)


def operation_name(method: HttpMethod, path: str) -> str:
    clean = path.partition("?")[0].partition("#")[0].rstrip("/")
    for template, pattern in _TEMPLATES:
        if pattern.fullmatch(clean):
            return f"{method.value} {template}"
    return f"{method.value} /{{other}}"
