from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any, ClassVar, Literal

from pydantic import AwareDatetime, Discriminator, Field, Tag

from spotifyify.models.base import SpotifyModel

if TYPE_CHECKING:
    from spotifyify.models.artists import SimplifiedArtist
    from spotifyify.models.episodes import Episode
    from spotifyify.models.paging import PagingPlaylistItem
    from spotifyify.models.primitives import (
        AlbumObjectType,
        ExternalId,
        ExternalUrl,
        Followers,
        Image,
        TrackObjectType,
    )
    from spotifyify.models.tracks import Track
    from spotifyify.models.users import PlaylistOwner, PlaylistUser


class PlaylistItemsRef(SpotifyModel):
    href: str | None = Field(
        None,
        description="A link to the Web API endpoint where full details of the playlist's tracks can be retrieved.\n",
    )
    total: int | None = Field(None, description="Number of tracks in the playlist.\n")


class SimplifiedPlaylist(SpotifyModel):
    _legacy_aliases: ClassVar[dict[str, str]] = {"tracks": "items"}
    primary_color: str | None = None
    collaborative: bool | None = Field(
        None,
        description="`true` if the owner allows other users to modify the playlist.\n",
    )
    description: str | None = Field(
        None,
        description="The playlist description. _Only returned for modified, verified playlists, otherwise_ `null`.\n",
    )
    external_urls: ExternalUrl | None = Field(
        None, description="Known external URLs for this playlist.\n"
    )
    href: str | None = Field(
        None,
        description="A link to the Web API endpoint providing full details of the playlist.\n",
    )
    id: str | None = Field(
        None,
        description="The [Spotify ID](/documentation/web-api/concepts/spotify-uris-ids) for the playlist.\n",
    )
    images: list[Image] | None = Field(
        None,
        description="Images for the playlist. The array may be empty or contain up to three images. The images are returned by size in descending order. See [Working with Playlists](/documentation/web-api/concepts/playlists). _**Note**: If returned, the source URL for the image (`url`) is temporary and will expire in less than a day._\n",
    )
    name: str | None = Field(None, description="The name of the playlist.\n")
    owner: PlaylistOwner | None = Field(
        None, description="The user who owns the playlist\n"
    )
    public: bool | None = Field(
        None,
        description="The playlist's public/private status (if it is added to the user's profile): `true` the playlist is public, `false` the playlist is private, `null` the playlist status is not relevant. For more about public/private status, see [Working with Playlists](/documentation/web-api/concepts/playlists)\n",
    )
    snapshot_id: str | None = Field(
        None,
        description="The version identifier for the current playlist. Can be supplied in other requests to target a specific playlist version\n",
    )
    items: PlaylistItemsRef | None = Field(
        None,
        description="A collection containing a link ( `href` ) to the Web API endpoint where full details of the playlist's items can be retrieved, along with the `total` number of items in the playlist. Note, a track object may be `null`. This can happen if a track is no longer available.\n",
    )
    type: str | None = Field(None, description='The object type: "playlist"\n')
    uri: str | None = Field(
        None,
        description="The [Spotify URI](/documentation/web-api/concepts/spotify-uris-ids) for the playlist.\n",
    )

    @property
    def tracks(self) -> PlaylistItemsRef | None:
        return self.items


class LocalAlbum(SpotifyModel):
    album_type: str | None = None
    artists: list[SimplifiedArtist] | None = None
    available_markets: list[str] | None = None
    external_urls: ExternalUrl | None = None
    href: str | None = None
    id: str | None = None
    images: list[Image] | None = None
    name: str | None = None
    release_date: str | None = None
    release_date_precision: str | None = None
    type: AlbumObjectType | None = None
    uri: str | None = None


class LocalTrack(SpotifyModel):
    album: LocalAlbum | None = None
    artists: list[SimplifiedArtist] | None = None
    available_markets: list[str] | None = None
    disc_number: int | None = None
    duration_ms: int | None = None
    explicit: bool | None = None
    external_ids: ExternalId | None = None
    external_urls: ExternalUrl | None = None
    href: str | None = None
    id: str | None = None
    is_local: Literal[True]
    name: str | None = None
    popularity: int | None = None
    preview_url: str | None = None
    track_number: int | None = None
    type: TrackObjectType
    uri: str | None = None


class VideoThumbnail(SpotifyModel):
    url: str | None = None


def _playlist_item_type(value: Any) -> str | None:
    if isinstance(value, LocalTrack):
        return "local"
    if isinstance(value, dict):
        kind = value.get("type")
        local = value.get("is_local")
    else:
        kind = getattr(value, "type", None)
        local = getattr(value, "is_local", False)
    if kind == "track" and local is True:
        return "local"
    return "episode" if kind == "EpisodeObject" else kind


class PlaylistItem(SpotifyModel):
    _legacy_aliases: ClassVar[dict[str, str]] = {"track": "item"}
    primary_color: str | None = None
    video_thumbnail: VideoThumbnail | None = None
    added_at: AwareDatetime | None = Field(
        None,
        description="The date and time the track or episode was added. _**Note**: some very old playlists may return `null` in this field._\n",
    )
    added_by: PlaylistUser | None = Field(
        None,
        description="The Spotify user who added the track or episode. _**Note**: some very old playlists may return `null` in this field._\n",
    )
    is_local: bool | None = Field(
        None,
        description="Whether this track or episode is a [local file](/documentation/web-api/concepts/playlists/#local-files) or not.\n",
    )
    item: (
        Annotated[
            Annotated[Track, Tag("track")]
            | Annotated[LocalTrack, Tag("local")]
            | Annotated[Episode, Tag("episode")],
            Discriminator(_playlist_item_type),
        ]
        | None
    ) = None

    @property
    def track(self) -> Track | LocalTrack | Episode | None:
        return self.item


class Playlist(SpotifyModel):
    _legacy_aliases: ClassVar[dict[str, str]] = {"tracks": "items"}
    primary_color: str | None = None
    followers: Followers | None = None
    collaborative: bool | None = Field(
        None,
        description="`true` if the owner allows other users to modify the playlist.\n",
    )
    description: str | None = Field(
        None,
        description="The playlist description. _Only returned for modified, verified playlists, otherwise_ `null`.\n",
    )
    external_urls: ExternalUrl | None = Field(
        None, description="Known external URLs for this playlist.\n"
    )
    href: str | None = Field(
        None,
        description="A link to the Web API endpoint providing full details of the playlist.\n",
    )
    id: str | None = Field(
        None,
        description="The [Spotify ID](/documentation/web-api/concepts/spotify-uris-ids) for the playlist.\n",
    )
    images: list[Image] | None = Field(
        None,
        description="Images for the playlist. The array may be empty or contain up to three images. The images are returned by size in descending order. See [Working with Playlists](/documentation/web-api/concepts/playlists). _**Note**: If returned, the source URL for the image (`url`) is temporary and will expire in less than a day._\n",
    )
    name: str | None = Field(None, description="The name of the playlist.\n")
    owner: PlaylistOwner | None = Field(
        None, description="The user who owns the playlist\n"
    )
    public: bool | None = Field(
        None,
        description="The playlist's public/private status (if it is added to the user's profile): `true` the playlist is public, `false` the playlist is private, `null` the playlist status is not relevant. For more about public/private status, see [Working with Playlists](/documentation/web-api/concepts/playlists)\n",
    )
    snapshot_id: str | None = Field(
        None,
        description="The version identifier for the current playlist. Can be supplied in other requests to target a specific playlist version\n",
    )
    items: PagingPlaylistItem | None = Field(
        None,
        description="Items visible to the caller for this playlist.",
    )
    type: str | None = Field(None, description='The object type: "playlist"\n')
    uri: str | None = Field(
        None,
        description="The [Spotify URI](/documentation/web-api/concepts/spotify-uris-ids) for the playlist.\n",
    )

    @property
    def tracks(self) -> PagingPlaylistItem | None:
        return self.items


class PlaylistItemProjection(SpotifyModel):
    _legacy_aliases: ClassVar[dict[str, str]] = {"track": "item"}
    # smelt: ignore[typing/untyped-dict-field] -- the caller selects the fields, and JsonValue would reject nested lookups
    item: dict[str, Any] | None = None
    added_at: AwareDatetime | None = None


class PlaylistProjection(SpotifyModel):
    items: list[PlaylistItemProjection] | None = None
    href: str | None = None
    limit: int | None = None
    offset: int | None = None
    total: int | None = None
    next: str | None = None
    previous: str | None = None


class PlaylistDetailsProjection(SpotifyModel):
    _legacy_aliases: ClassVar[dict[str, str]] = {"tracks": "items"}
    id: str | None = None
    name: str | None = None
    # smelt: ignore[typing/untyped-dict-field] -- the caller selects the fields, and JsonValue would reject nested lookups
    owner: dict[str, Any] | None = None
    items: PlaylistProjection | None = None
    snapshot_id: str | None = None
