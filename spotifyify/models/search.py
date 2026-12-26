from __future__ import annotations

from enum import Enum, StrEnum
from typing import TYPE_CHECKING, Annotated, Any

from pydantic import Discriminator, Field, Tag

from spotifyify.models.base import SpotifyModel

if TYPE_CHECKING:
    from spotifyify.models.albums import Album
    from spotifyify.models.artists import Artist
    from spotifyify.models.audiobooks import SimplifiedAudiobook
    from spotifyify.models.episodes import SimplifiedEpisode
    from spotifyify.models.paging import (
        PagingArtist,
        PagingPlaylist,
        PagingSimplifiedAlbum,
        PagingSimplifiedAudiobook,
        PagingSimplifiedEpisode,
        PagingSimplifiedShow,
        PagingTrack,
    )
    from spotifyify.models.playlists import SimplifiedPlaylist
    from spotifyify.models.shows import SimplifiedShow
    from spotifyify.models.tracks import Track


class SearchType(StrEnum):
    ALBUM = "album"
    ARTIST = "artist"
    AUDIOBOOK = "audiobook"
    EPISODE = "episode"
    PLAYLIST = "playlist"
    SHOW = "show"
    TRACK = "track"


def _match_type(value: Any) -> str | None:
    kind = (
        value.get("type") if isinstance(value, dict) else getattr(value, "type", None)
    )
    return kind.value if isinstance(kind, Enum) else kind


class BestMatch(SpotifyModel):
    items: list[
        Annotated[
            Annotated[Track, Tag("track")]
            | Annotated[Artist, Tag("artist")]
            | Annotated[Album, Tag("album")]
            | Annotated[SimplifiedPlaylist, Tag("playlist")]
            | Annotated[SimplifiedShow, Tag("show")]
            | Annotated[SimplifiedEpisode, Tag("episode")]
            | Annotated[SimplifiedAudiobook, Tag("audiobook")],
            Discriminator(_match_type),
        ]
    ] = Field(max_length=1)


class SearchResults(SpotifyModel):
    best_match: BestMatch | None = None
    tracks: PagingTrack | None = None
    artists: PagingArtist | None = None
    albums: PagingSimplifiedAlbum | None = None
    playlists: PagingPlaylist | None = None
    shows: PagingSimplifiedShow | None = None
    episodes: PagingSimplifiedEpisode | None = None
    audiobooks: PagingSimplifiedAudiobook | None = None
