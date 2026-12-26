import argparse
import subprocess
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path

from spotify_schema import ROOT, TIERS, metadata, pinned


def generate(tier: str, raw: bytes, output: Path) -> None:
    config = metadata()
    if version("datamodel-code-generator") != config["generator_version"]:
        raise SystemExit("Use uv run --group schema python tools/generate_models.py")
    output = output.resolve()
    if output.is_relative_to(ROOT / "spotifyify"):
        raise SystemExit(
            "Generate a comparison baseline outside the maintained spotifyify package"
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / f"spotify.{tier}.openapi.yaml"
        source.write_bytes(raw)
        subprocess.run(
            [
                sys.executable,
                "-m",
                "datamodel_code_generator",
                "--input",
                str(source),
                "--output",
                str(output),
                *config["generator_args"],
            ],
            check=True,
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Verify pinned Spotify schemas or generate review baselines."
    )
    parser.add_argument("--tier", choices=TIERS)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    if args.output and not args.tier:
        parser.error("--output requires --tier")
    tiers = (args.tier,) if args.tier else TIERS
    for tier in tiers:
        raw = pinned(tier)
        print(f"Verified the pinned {tier} schema")
        if not args.verify_only:
            output = args.output or ROOT / "build" / f"spotify-{tier}-baseline.py"
            generate(tier, raw, output)


if __name__ == "__main__":
    main()
