import pytest
from pydantic import ValidationError

from spotifyify import Episode, LocalTrack, PagingPlaylistItem, PlaylistItem, Track
from tests.conftest import episode, paging, track


def test_local_files_do_not_require_catalog_fields_or_hide_other_playlist_items():
    local = track(
        id=None,
        is_local=True,
        uri="spotify:local:Artist:Album:Title:123",
        album={"name": "Album", "id": None, "album_type": None, "uri": None},
        artists=[{"name": "Artist", "id": None, "href": None}],
    )
    payload = paging(
        items=[
            {"item": track(id="a", is_local=False)},
            {"track": local, "is_local": True, "video_thumbnail": {"url": None}},
            {"item": episode(type="episode")},
            {"item": None},
        ]
    )
    page = PagingPlaylistItem.model_validate(payload)
    first, second, third, fourth = page.items
    assert isinstance(first.item, Track)
    assert isinstance(second.item, LocalTrack)
    assert second.track.album.name == "Album"
    assert second.item.artists[0].name == "Artist"
    assert second.video_thumbnail.url is None
    assert isinstance(third.item, Episode)
    assert fourth.item is None
    assert page.model_dump(mode="json", exclude_unset=True)["items"][1]["item"] == local


def test_catalog_track_still_rejects_an_incomplete_album():
    with pytest.raises(ValidationError, match="album_type"):
        PlaylistItem.model_validate({"item": track(is_local=False, album={"id": None})})
