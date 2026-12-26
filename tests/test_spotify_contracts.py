import json
import re
from functools import cache

import httpx2
import pytest

from spotifyify import ApiMode, SpotifyAPIError, SpotifyClient, SpotifyScope
from spotifyify.http import HttpMethod, operation_name
from tools.spotify_schema import TIERS, operations, parse, pinned, resolve

SHARED = {
    "GET /albums": lambda sp: sp.albums.get_many(["a"], market="DE"),
    "GET /albums/{id}": lambda sp: sp.albums.get("a", market="DE"),
    "GET /albums/{id}/tracks": lambda sp: sp.albums.tracks("a", market="DE"),
    "GET /artists": lambda sp: sp.artists.get_many(["a"]),
    "GET /artists/{id}": lambda sp: sp.artists.get("a"),
    "GET /artists/{id}/albums": lambda sp: sp.artists.albums(
        "a", include_groups="album", market="DE"
    ),
    "GET /audiobooks": lambda sp: sp.audiobooks.get_many(["a"], market="DE"),
    "GET /audiobooks/{id}": lambda sp: sp.audiobooks.get("a", market="DE"),
    "GET /audiobooks/{id}/chapters": lambda sp: sp.audiobooks.chapters(
        "a", market="DE"
    ),
    "GET /chapters": lambda sp: sp.chapters.get_many(["a"], market="DE"),
    "GET /chapters/{id}": lambda sp: sp.chapters.get("a", market="DE"),
    "GET /episodes": lambda sp: sp.episodes.get_many(["a"], market="DE"),
    "GET /episodes/{id}": lambda sp: sp.episodes.get("a", market="DE"),
    "GET /me": lambda sp: sp.users.me(),
    "GET /me/albums": lambda sp: sp.library.saved_albums(market="DE"),
    "GET /me/audiobooks": lambda sp: sp.library.saved_audiobooks(),
    "GET /me/episodes": lambda sp: sp.library.saved_episodes(market="DE"),
    "GET /me/following": lambda sp: sp.users.following(after="a"),
    "GET /me/library/contains": lambda sp: sp.library.check(["spotify:track:a"]),
    "PUT /me/library": lambda sp: sp.library.save(["spotify:track:a"]),
    "DELETE /me/library": lambda sp: sp.library.remove(["spotify:track:a"]),
    "GET /me/player": lambda sp: sp.player.state(
        market="DE", additional_types=["episode"]
    ),
    "PUT /me/player": lambda sp: sp.player.transfer("d", play=True),
    "GET /me/player/currently-playing": lambda sp: sp.player.currently_playing(
        market="DE", additional_types=["episode"]
    ),
    "GET /me/player/devices": lambda sp: sp.player.devices(),
    "POST /me/player/next": lambda sp: sp.player.skip(device_id="d"),
    "PUT /me/player/pause": lambda sp: sp.player.pause(device_id="d"),
    "PUT /me/player/play": lambda sp: sp.player.play(
        device_id="d", uris=["spotify:track:a"], position_ms=0, offset={"position": 0}
    ),
    "POST /me/player/previous": lambda sp: sp.player.previous(device_id="d"),
    "GET /me/player/queue": lambda sp: sp.player.queue(),
    "POST /me/player/queue": lambda sp: sp.player.add_to_queue(
        "spotify:track:a", device_id="d"
    ),
    "GET /me/player/recently-played": lambda sp: sp.player.recently_played(
        after=1, market="DE"
    ),
    "PUT /me/player/repeat": lambda sp: sp.player.repeat("track", device_id="d"),
    "PUT /me/player/seek": lambda sp: sp.player.seek(100, device_id="d"),
    "PUT /me/player/shuffle": lambda sp: sp.player.shuffle(state=True, device_id="d"),
    "PUT /me/player/volume": lambda sp: sp.player.volume(50, device_id="d"),
    "GET /me/playlists": lambda sp: sp.playlists.list(),
    "POST /me/playlists": lambda sp: sp.playlists.create("test"),
    "GET /me/shows": lambda sp: sp.library.saved_shows(),
    "GET /me/top/{type}": lambda sp: sp.library.top_artists(),
    "GET /me/tracks": lambda sp: sp.library.saved_tracks(market="DE"),
    "GET /playlists/{playlist_id}": lambda sp: sp.playlists.get(
        "a", market="DE", fields="name", additional_types=["episode"]
    ),
    "PUT /playlists/{playlist_id}": lambda sp: sp.playlists.update(
        "p", name="name", public=False, collaborative=False, description="test"
    ),
    "GET /playlists/{playlist_id}/images": lambda sp: sp.playlists.cover_image("p"),
    "PUT /playlists/{playlist_id}/images": lambda sp: sp.playlists.upload_cover_image(
        "p", b"\xff\xd8\xff\xd9"
    ),
    "GET /playlists/{playlist_id}/items": lambda sp: sp.playlists.items(
        "p", market="DE", fields="total", additional_types=["episode"], limit=100
    ),
    "POST /playlists/{playlist_id}/items": lambda sp: sp.playlists.add(
        "p", ["spotify:track:a"], position=0
    ),
    "PUT /playlists/{playlist_id}/items": lambda sp: sp.playlists.reorder(
        "p", range_start=1, insert_before=3, snapshot_id="snap"
    ),
    "DELETE /playlists/{playlist_id}/items": lambda sp: sp.playlists.remove(
        "p", ["spotify:track:a"], snapshot_id="snap"
    ),
    "GET /search": lambda sp: sp.search(
        "test",
        types=["track", "artist"],
        market="DE",
        best_match=True,
        include_external="audio",
    ),
    "GET /shows": lambda sp: sp.shows.get_many(["a"], market="DE"),
    "GET /shows/{id}": lambda sp: sp.shows.get("a", market="DE"),
    "GET /shows/{id}/episodes": lambda sp: sp.shows.episodes("a", market="DE"),
    "GET /tracks": lambda sp: sp.tracks.get_many(["a"], market="DE"),
    "GET /tracks/{id}": lambda sp: sp.tracks.get("a", market="DE"),
}
BUSINESS = {
    "GET /artists/{id}/top-tracks": lambda sp: sp.artists.top_tracks("a", market="DE"),
    "GET /browse/categories": lambda sp: sp.browse.categories(locale="de_DE"),
    "GET /browse/categories/{category_id}": lambda sp: sp.browse.category(
        "a", locale="de_DE"
    ),
    "GET /browse/new-releases": lambda sp: sp.albums.new_releases(),
    "GET /markets": lambda sp: sp.browse.markets(),
    "GET /users/{user_id}": lambda sp: sp.users.get("u"),
    "GET /users/{user_id}/playlists": lambda sp: sp.playlists.list(user_id="u"),
}
CASES = {"personal": SHARED, "business": {**SHARED, **BUSINESS}}


@cache
def contract(tier):
    document = parse(pinned(tier))
    return document, {
        key: op for key, op in operations(document).items() if not op.get("deprecated")
    }


@pytest.mark.parametrize("tier", TIERS)
def test_coverage_includes_every_active_operation_and_oauth_scope(tier):
    _, active = contract(tier)
    assert set(CASES[tier]) == set(active)
    scopes = {
        scope
        for op in active.values()
        for condition in op["security"]
        for scope in condition["oauth_2_0"]
    }
    assert scopes <= set(SpotifyScope)


def assert_parameters(request, parameters):
    query = dict(request.url.params)
    defined = {p["name"]: p for p in parameters.values() if p["in"] == "query"}
    assert query.keys() <= defined.keys()
    assert {
        name for name, spec in defined.items() if spec.get("required")
    } <= query.keys()
    for name, value in query.items():
        spec = defined[name]["schema"]
        if "enum" in spec:
            assert value in spec["enum"]
        if spec["type"] == "integer":
            assert spec.get("minimum", -1) <= int(value) <= spec.get("maximum", 2**63)
        if spec["type"] == "boolean":
            assert value in {"true", "false"}
        if spec["type"] == "array":
            assert set(value.split(",")) <= set(spec["items"]["enum"])


def assert_body(request, document, spec):
    body = resolve(document, spec.get("requestBody", {})).get("content", {})
    if not body:
        assert not request.content
        return
    content_type = request.headers["Content-Type"]
    assert content_type in body
    schema = resolve(document, body[content_type]["schema"])
    if content_type == "application/json":
        data = json.loads(request.content)
        assert data.keys() <= schema["properties"].keys()
        assert set(schema.get("required", [])) <= data.keys()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tier,operation",
    [pytest.param(tier, op, id=f"{tier} {op}") for tier in TIERS for op in CASES[tier]],
)
async def test_public_method_matches_pinned_operation(tier, operation):
    document, active = contract(tier)
    spec = active[operation]
    seen = []

    def respond(request):
        seen.append(request)
        return httpx2.Response(
            400, json={"error": {"message": "end of request contract"}}
        )

    async with (
        SpotifyClient(
            api_mode=tier, transport=httpx2.MockTransport(respond)
        ) as spotify,
        spotify.request_context(access_token="test"),
    ):
        with pytest.raises(SpotifyAPIError, match="end of request contract"):
            await CASES[tier][operation](spotify)
    assert len(seen) == 1
    request = seen[0]
    assert request.headers["Authorization"] == "Bearer test"
    assert request.url.path.startswith("/v1/")
    assert operation_name(HttpMethod(request.method), request.url.path[3:]) == operation
    assert_parameters(request, spec["parameters"])
    assert_body(request, document, spec)


@pytest.mark.parametrize("tier", TIERS)
def test_search_bounds_match_published_parameters(tier):
    _, active = contract(tier)
    params = active["GET /search"]["parameters"]
    assert params["query limit"]["schema"]["maximum"] == ApiMode(tier).search_limit
    assert params["query offset"]["schema"]["maximum"] == 1000


@pytest.mark.asyncio
@pytest.mark.parametrize("tier", TIERS)
@pytest.mark.parametrize(
    "resource",
    ["albums", "artists", "audiobooks", "chapters", "episodes", "shows", "tracks"],
)
async def test_batch_sizes_are_derived_from_the_numeric_limit_in_the_published_text(
    tier, resource
):
    _, active = contract(tier)
    ids = active[f"GET /{resource}"]["parameters"]["query ids"]
    limit = int(re.search(r"Maximum: (\d+) IDs", ids["schema"]["description"])[1])
    sizes = []

    def respond(request):
        size = len(request.url.params["ids"].split(","))
        sizes.append(size)
        return httpx2.Response(200, json={resource: [None] * size})

    async with (
        SpotifyClient(
            api_mode=tier, transport=httpx2.MockTransport(respond)
        ) as spotify,
        spotify.request_context(access_token="x"),
    ):
        await getattr(spotify, resource).get_many([str(n) for n in range(limit + 1)])
    assert sizes == [limit, 1]


@pytest.mark.asyncio
@pytest.mark.parametrize("tier", TIERS)
async def test_library_limit_matches_the_published_uri_limit(tier):
    _, active = contract(tier)
    uris = active["PUT /me/library"]["parameters"]["query uris"]
    limit = int(re.search(r"Maximum: (\d+) URIs", uris["schema"]["description"])[1])
    sizes = []

    def respond(request):
        sizes.append(len(request.url.params["uris"].split(",")))
        return httpx2.Response(204)

    async with (
        SpotifyClient(
            api_mode=tier, transport=httpx2.MockTransport(respond)
        ) as spotify,
        spotify.request_context(access_token="x"),
    ):
        await spotify.library.save_tracks([str(n) for n in range(limit + 1)])
    assert sizes == [limit, 1]
