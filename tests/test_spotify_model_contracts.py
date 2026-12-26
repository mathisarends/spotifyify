from functools import cache

import pytest
from pydantic import TypeAdapter

import spotifyify.models as models
from tools.spotify_schema import TIERS, operations, parse, pinned, resolve

NAMES = {
    "PlaylistCatalogTrackObject": "Track",
    "PlaylistTrackObject": "PlaylistItem",
    "PlaylistTracksRefObject": "PlaylistItemsRef",
    "PagingPlaylistTrackObject": "PagingPlaylistItem",
    "LocalArtistObject": "SimplifiedArtist",
    "QueueObject": "PlayerQueue",
    "CurrentlyPlayingContextObject": "PlaybackState",
    "CurrentlyPlayingItemObject": "CurrentlyPlaying",
    "PrivateUserObject": "User",
    "TrackBase": "Track",
    "ShowEpisodeItem": "ShowEpisode",
    "EpisodeFields": "EpisodeBase",
}
REQUIRED_FOR_DISPATCH = {
    "TrackBase": {"type"},
    "TrackObject": {"type"},
    "PlaylistCatalogTrackObject": {"type"},
    "EpisodeFields": {"type"},
    "CursorPagingObject": {"items"},
    "CursorPagingPlayHistoryObject": {"items"},
    "CursorPagingSimplifiedArtistObject": {"items"},
}


@cache
def schema(tier):
    return parse(pinned(tier))


def successful_responses(document):
    for operation in operations(document).values():
        if operation.get("deprecated"):
            continue
        for status, response in operation["responses"].items():
            if str(status).startswith("2"):
                yield response


def response_components(tier):
    document = schema(tier)
    found = set()

    def visit(value):
        if isinstance(value, list):
            for entry in value:
                visit(entry)
        elif isinstance(value, dict):
            ref = value.get("$ref", "")
            if (
                ref.startswith(("#/components/schemas/", "#/components/responses/"))
                and ref not in found
            ):
                found.add(ref)
                visit(resolve(document, value))
            else:
                for entry in value.values():
                    visit(entry)

    for response in successful_responses(document):
        visit(response)
    return sorted(
        ref.split("/")[-1] for ref in found if ref.startswith("#/components/schemas/")
    )


def properties(document, node):
    component = resolve(document, node)
    fields = dict(component.get("properties", {}))
    required = set(component.get("required", []))
    for parent in component.get("allOf", []):
        inherited, mandatory = properties(document, parent)
        fields.update(inherited)
        required.update(mandatory)
    return fields, required


@pytest.mark.parametrize(
    "tier,component",
    [
        pytest.param(tier, component, id=f"{tier} {component}")
        for tier in TIERS
        for component in response_components(tier)
    ],
)
def test_success_models_cover_all_fields_and_accept_declared_nulls_and_enums(
    tier, component
):
    document = schema(tier)
    node = document["components"]["schemas"][component]
    if component == "UnavailableBatchItem":
        assert node["enum"] == [None] and node["nullable"]
        return
    model = getattr(models, NAMES.get(component, component.removesuffix("Object")))
    fields, required = properties(document, node)
    aliases = (
        {"tracks": "items", "track": "item"}
        if component
        in {"PlaylistObject", "SimplifiedPlaylistObject", "PlaylistTrackObject"}
        else {}
    )
    names = {aliases.get(key, key) for key in fields}
    assert names <= model.model_fields.keys()
    mandatory = {
        name for name, field in model.model_fields.items() if field.is_required()
    }
    assert mandatory - required <= REQUIRED_FOR_DISPATCH.get(component, set())
    for name, detail in fields.items():
        field = model.model_fields[aliases.get(name, name)]
        if detail.get("nullable"):
            assert TypeAdapter(field.annotation).validate_python(None) is None
        for value in detail.get("enum", []):
            accepted = TypeAdapter(field.annotation).validate_python(value)
            assert getattr(accepted, "value", accepted) == value
