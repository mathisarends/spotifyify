import gzip
import json
import shutil
from copy import deepcopy

import pytest

from tools import spotify_schema
from tools.spotify_schema import changes, compare, parse, pinned, resolve, semantic_view


@pytest.fixture(scope="module")
def personal():
    return parse(pinned("personal"))


def test_semantic_delta_covers_routes_parameters_limits_scopes_and_response_variants(
    personal,
):
    changed = deepcopy(personal)
    changed["paths"].pop("/me")
    changed["paths"]["/future"] = {"post": {"security": []}}
    route = changed["paths"]["/tracks"]["get"]
    route["security"] = [{"oauth_2_0": ["user-library-read"]}]
    route["deprecated"] = True
    param = next(
        resolve(changed, p)
        for p in route["parameters"]
        if resolve(changed, p)["name"] == "ids"
    )
    param["schema"]["description"] = "Maximum: 51 IDs."
    param["required"] = False
    schema = changed["components"]["schemas"]["TrackBase"]
    schema["required"] = ["future"]
    schema["properties"]["type"]["enum"] = ["track", "future"]
    schema["properties"]["description"] = {"type": "string", "nullable": True}
    schema["properties"]["variant"] = {
        "oneOf": [{"type": "string"}, {"type": "number"}]
    }
    results = changes(semantic_view(personal), semantic_view(changed))
    paths = {result["path"] for result in results}
    assert ("operations", "GET /me") in paths
    assert ("operations", "POST /future") in paths
    assert ("operations", "GET /tracks", "deprecated") in paths
    assert ("operations", "GET /tracks", "security") in paths
    assert ("operations", "GET /tracks", "parameters", "query ids", "required") in paths
    assert (
        "operations",
        "GET /tracks",
        "parameters",
        "query ids",
        "schema",
        "description_limits",
    ) in paths
    assert ("components", "schemas", "TrackBase", "required") in paths
    assert (
        "components",
        "schemas",
        "TrackBase",
        "properties",
        "type",
        "enum",
    ) in paths
    assert (
        "components",
        "schemas",
        "TrackBase",
        "properties",
        "description",
    ) in paths
    assert ("components", "schemas", "TrackBase", "properties", "variant") in paths


def test_declaration_order_and_ordinary_documentation_do_not_generate_semantic_noise(
    personal,
):
    changed = deepcopy(personal)
    operation = changed["paths"]["/search"]["get"]
    operation["summary"] = "A new search description"
    operation["parameters"].reverse()
    operation["security"].reverse()
    assert changes(semantic_view(personal), semantic_view(changed)) == []


def test_a_byte_only_change_is_still_reported():
    original = pinned("personal")
    report = compare(original, original + b"\n")
    assert report["previous_sha256"] != report["candidate_sha256"]
    assert report["changes"] == []


@pytest.fixture
def review_workspace(monkeypatch, tmp_path):
    schemas = tmp_path / "schemas"
    shutil.copytree(spotify_schema.SCHEMAS, schemas)
    monkeypatch.setattr(spotify_schema, "SCHEMAS", schemas)
    monkeypatch.setattr(spotify_schema, "CANDIDATES", tmp_path / "review")
    return tmp_path


def test_review_does_not_replace_pins_and_requires_the_reviewed_digest(
    review_workspace,
):
    previous = pinned("personal")
    candidate = previous.replace(b"Maximum: 100 IDs.", b"Maximum: 99 IDs.")
    source = review_workspace / "changed.yaml.gz"
    source.write_bytes(gzip.compress(candidate))
    assert not spotify_schema.check("personal", local=source)
    assert pinned("personal") == previous
    with pytest.raises(ValueError, match="reviewed"):
        spotify_schema.pin("personal", spotify_schema.digest(previous))
    assert pinned("personal") == previous
    report = json.loads(
        (review_workspace / "review" / "personal.json").read_text(encoding="utf-8")
    )
    assert report["changes"]
    assert report["candidate_sha256"] == spotify_schema.digest(candidate)


def test_pin_changes_only_the_reviewed_tier(review_workspace):
    business = pinned("business")
    candidate = pinned("personal") + b"\n"
    source = review_workspace / "changed.yaml"
    source.write_bytes(candidate)
    assert not spotify_schema.check("personal", local=source)
    spotify_schema.pin("personal", spotify_schema.digest(candidate))
    assert pinned("personal") == candidate
    assert pinned("business") == business
    assert spotify_schema.check("personal", local=source)


def test_tampered_archive_fails_verification(review_workspace):
    source = spotify_schema.metadata()["sources"]["personal"]
    artifact = review_workspace / "schemas" / source["file"]
    artifact.write_bytes(gzip.compress(b"not the reviewed API"))
    with pytest.raises(ValueError, match="checksum mismatch"):
        pinned("personal")


@pytest.mark.parametrize("tier", ["business", "personal"])
def test_both_pins_have_their_own_operation_sets(tier):
    document = parse(pinned(tier))
    ops = semantic_view(document)["operations"]
    assert len(ops) == {"personal": 55, "business": 96}[tier]
    assert (
        sum(not v.get("deprecated") for v in ops.values())
        == {"personal": 55, "business": 62}[tier]
    )
