import argparse
import gzip
import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.request import urlopen

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = ROOT / "schemas"
CANDIDATES = ROOT / "build" / "spotify-schema"
TIERS = ("personal", "business")
METHODS = frozenset(
    {"get", "put", "post", "delete", "patch", "head", "options", "trace"}
)
_LIMIT = re.compile(
    r"\b(?:maximum|minimum|max|min|up to|at most|at least|limit|default)"
    r"(?:\s+(?:of|is|value|size|to|per\s+\w+)){0,3}[\s:*=\x60]+(\d+(?:\.\d+)?)"
    r"|(?<![\w/])(\d+(?:\.\d+)?)\s*(?:KB|KiB|MB|IDs|URIs|items|tracks|seconds|milliseconds)\b",
    re.IGNORECASE,
)
_DOC_KEYS = frozenset({"summary", "title", "example", "examples", "externalDocs"})
_UNORDERED = frozenset(
    {"required", "enum", "security", "oneOf", "allOf", "anyOf", "oauth_2_0"}
)


def metadata() -> dict[str, Any]:
    return json.loads((SCHEMAS / "source.json").read_text(encoding="utf-8"))


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def pinned(tier: str) -> bytes:
    source = metadata()["sources"][tier]
    raw = gzip.decompress((SCHEMAS / source["file"]).read_bytes())
    if digest(raw) != source["sha256"]:
        raise ValueError(f"{tier} schema checksum mismatch")
    return raw


def parse(raw: bytes) -> dict[str, Any]:
    document = yaml.safe_load(raw)
    if not isinstance(document, dict) or not str(document.get("openapi")).startswith(
        "3."
    ):
        raise ValueError("Expected an OpenAPI 3 document")
    if not document.get("paths") or not document.get("components", {}).get("schemas"):
        raise ValueError("Missing Spotify operations or response schemas")
    return document


def resolve(document: dict[str, Any], value: dict[str, Any]) -> dict[str, Any]:
    seen = set()
    while "$ref" in value:
        ref = value["$ref"]
        if ref in seen or not ref.startswith("#/"):
            raise ValueError(f"Expected a local, acyclic reference, received {ref}")
        seen.add(ref)
        value = document
        for key in ref[2:].split("/"):
            value = value[key.replace("~1", "/").replace("~0", "~")]
    return value


def operations(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result = {}
    for path, group in document["paths"].items():
        for method, operation in group.items():
            if method not in METHODS:
                continue
            params = {}
            for entry in [
                *group.get("parameters", []),
                *operation.get("parameters", []),
            ]:
                param = resolve(document, entry)
                params[f"{param['in']} {param['name']}"] = param
            result[f"{method.upper()} {path}"] = {**operation, "parameters": params}
    return result


def semantic_view(document: dict[str, Any]) -> dict[str, Any]:
    return _normalize(
        {
            "openapi": document["openapi"],
            "servers": document.get("servers", []),
            "security": document.get("security", []),
            "operations": operations(document),
            "components": document["components"],
        }
    )


def _normalize(value: Any, name: str = "") -> Any:
    if isinstance(value, dict):
        result = {}
        for key, child in value.items():
            if name != "properties" and key in _DOC_KEYS:
                continue
            if key == "description" and isinstance(child, str):
                limits = [
                    " ".join(match.group().lower().split())
                    for match in _LIMIT.finditer(child)
                ]
                if limits:
                    result["description_limits"] = limits
                continue
            result[str(key)] = _normalize(child, str(key))
        return result
    if isinstance(value, list):
        entries = [_normalize(item) for item in value]
        if name in _UNORDERED:
            return sorted(entries, key=lambda item: json.dumps(item, sort_keys=True))
        return entries
    return value


def changes(
    before: Any, after: Any, path: tuple[str, ...] = ()
) -> list[dict[str, Any]]:
    if isinstance(before, dict) and isinstance(after, dict):
        result = []
        for key in sorted(before.keys() | after.keys()):
            location = (*path, key)
            if key not in before:
                result.append({"path": location, "kind": "added", "after": after[key]})
            elif key not in after:
                result.append(
                    {"path": location, "kind": "removed", "before": before[key]}
                )
            else:
                result.extend(changes(before[key], after[key], location))
        return result
    if type(before) is type(after) and before == after:
        return []
    return [{"path": path, "kind": "changed", "before": before, "after": after}]


def compare(previous: bytes, candidate: bytes) -> dict[str, Any]:
    old = semantic_view(parse(previous))
    new = semantic_view(parse(candidate))
    return {
        "previous_sha256": digest(previous),
        "candidate_sha256": digest(candidate),
        "operations": len(new["operations"]),
        "changes": changes(old, new),
    }


def download(tier: str) -> bytes:
    url = metadata()["sources"][tier]["url"]
    with urlopen(url, timeout=30) as response:
        return response.read()


def check(tier: str, *, local: Path | None = None) -> bool:
    current = pinned(tier)
    raw = download(tier) if local is None else local.read_bytes()
    if raw.startswith(b"\x1f\x8b"):
        raw = gzip.decompress(raw)
    report = compare(current, raw)
    CANDIDATES.mkdir(parents=True, exist_ok=True)
    (CANDIDATES / f"{tier}.yaml").write_bytes(raw)
    report_path = CANDIDATES / f"{tier}.json"
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(
        f"{tier}  {report['operations']} operations  "
        f"{len(report['changes'])} semantic changes  {digest(raw)}"
    )
    if current == raw:
        return True
    for change in report["changes"][:25]:
        print(change["kind"], " / ".join(change["path"]))
    if not report["changes"]:
        print("Source bytes changed outside the compared fields. Review the raw diff.")
    print(f"Review {report_path} and {tier}.yaml before updating the pin.")
    return False


def pin(tier: str, expected_digest: str) -> None:
    candidate = (CANDIDATES / f"{tier}.yaml").read_bytes()
    if digest(candidate) != expected_digest:
        raise ValueError("The candidate differs from the reviewed SHA-256")
    parse(candidate)
    manifest = metadata()
    source = manifest["sources"][tier]
    source["sha256"] = expected_digest
    source["retrieved_on"] = datetime.now(UTC).date().isoformat()
    (SCHEMAS / source["file"]).write_bytes(
        gzip.compress(candidate, compresslevel=9, mtime=0)
    )
    (SCHEMAS / "source.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Pinned {tier}  {expected_digest}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Review Spotify Web API changes and pin reviewed candidates."
    )
    parser.add_argument("--tier", choices=TIERS)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check-upstream", action="store_true")
    action.add_argument("--compare", type=Path, metavar="FILE")
    action.add_argument("--pin", metavar="REVIEWED_SHA256")
    args = parser.parse_args()
    if not args.check_upstream and args.tier is None:
        parser.error("--compare and --pin require --tier")
    if args.pin is not None:
        pin(args.tier, args.pin)
        return
    tiers = (args.tier,) if args.tier else TIERS
    results = [check(tier, local=args.compare) for tier in tiers]
    if not all(results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
