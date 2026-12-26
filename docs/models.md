# Spotify API maintenance

The SDK tracks two [Spotify Web API tiers](https://developer.spotify.com/personal/documentation/web-api/references/changes/december-2026).
The December 26, 2026 pins have the following coverage.

| Tier | Official specification | Local archive | Active operations | Deprecated |
| --- | --- | --- | ---: | ---: |
| Personal | [Personal OpenAPI](https://developer.spotify.com/reference/web-api/open-api-schema-personal.yaml) | [Personal pin](../schemas/spotify.personal.openapi.yaml.gz) | 55 | 0 |
| Business | [Business OpenAPI](https://developer.spotify.com/reference/web-api/open-api-schema-business.yaml) | [Business pin](../schemas/spotify.business.openapi.yaml.gz) | 62 | 34 |

[The manifest](../schemas/source.json) records each retrieval date, URL and
SHA-256 of the uncompressed source. It also pins the generator and its arguments.
Both documents currently use `info.version=1.0.0`. Always compare their actual
contents. The generic Spotify URL can resolve to just one tier.

## Offline checks

```bash
uv run python tools/generate_models.py --verify-only
uv run --group schema python tools/generate_models.py
uv run pytest tests/test_spotify_contracts.py tests/test_spotify_model_contracts.py
```

The generator writes `build/spotify-personal-baseline.py` and
`build/spotify-business-baseline.py`. Use `--tier personal` or `--tier business`
to select a single input. An explicit `--output` requires a tier. Generation
never writes into `spotifyify/`.

The [request matrix](../tests/test_spotify_contracts.py) invokes public methods
with a mock transport and compares their HTTP method, path, query parameters,
body keys, content type and known scopes with the active operations. It also
checks ID counts stated only in descriptions and URI batch limits. Mock
responses deliberately end those tests after the request is captured.

[Model checks](../tests/test_spotify_model_contracts.py) traverse schema
references reachable from successful responses. They check declared fields,
extra required fields, explicit nullability and enum acceptance. Separate payload
tests cover parsing and serialization. These checks complement real reads.
They cannot establish an app's access tier, scopes or market availability.

## Review upstream changes

```bash
uv run python tools/spotify_schema.py --check-upstream
uv run python tools/spotify_schema.py --tier personal --compare path/to/candidate.yaml
```

Find each candidate and JSON report in `build/spotify-schema/`. Changed bytes
produce exit status 1. Check the console for download or parsing errors.

Reports cover operations, scopes, parameters, bodies, responses, required fields,
limits, variants, enums, nullability and deprecations. Review the source even
when the report is empty. Descriptions can hide limits and other changes.

[CI](../.github/workflows/ci.yml) compares upstream on manual runs and the
first `main` push each UTC week. A successful result is cached for the same
pins and comparison code. Weeks without pushes need a manual run.
Failures upload review artifacts. PRs test local schemas. Only maintainers
update pins.

1. Review the candidate, compare the [changelog](https://developer.spotify.com/personal/documentation/web-api/references/changes/december-2026)
   and reference pages, then copy the candidate SHA-256 from the report.
2. Run `uv run python tools/spotify_schema.py --tier personal --pin REVIEWED_SHA256`
   or the corresponding Business command. It reads the local candidate again
   and verifies the reviewed digest before writing an archive.
3. Generate both baselines. Update the curated models, request builders,
   [operation templates](../spotifyify/http/operation.py), fixtures, contract
   matrix and coverage counts for any affected endpoints.
4. Run `uv run prek run --all-files`, `uv run pytest` and the relevant live checks.
   Include the archives, metadata, adaptation tests and release notes together.

## Curated model choices

- `spotifyify/models` contains the maintained Pydantic classes.
  `spotifyify.schemas` preserves the 0.9 imports. Unknown response fields and
  explicit nulls survive serialization with `exclude_unset=True`. Aliases and
  timestamps normalize.
- The combined models allow missing tier-specific fields. Personal omits
  album genres. A simplified audiobook can carry `total_chapters=null` in real
  search and chapter responses. Full books still require a count.
- `PlaylistItem` distinguishes local files with `is_local`. The wire names
  `items` and `item` also accept legacy `tracks` and `track`. Field projections
  allow omitted metadata. Show episode pages support both episodes and chapters.
- The type discriminator stays mandatory for full tracks and episodes.
  Cursor pages require an items array. The shared OpenAPI bases omit some of
  those requirements. The named exceptions live in the model contract test.
- For restored fields, the December changelog controls availability even if
  one of the source schemas still labels a field deprecated. The application
  may still see a missing value.

## Opt-in live reads

```bash
uv run python tools/smoke_api.py --app --market DE
uv run python tools/smoke_api.py --user --profile default
```

Both commands default to Personal. Pass `--tier business` for an eligible app.
`--app` uses client credentials and selects live IDs from search results,
ignoring user tokens and caches.

`--user` needs an [authorized user](authorization.md). It copies the selected
profile into memory and discards token updates on exit. Use a dedicated test
grant if refresh tokens rotate.

Request `user-library-read`, `user-follow-read`, `user-top-read`,
`playlist-read-private`, `playlist-read-collaborative`, `user-read-playback-state`,
`user-read-currently-playing` and `user-read-recently-played`.

Both commands use Web API GET requests plus OAuth exchanges. They print labels
and outcomes without IDs, payloads or credentials. Rate limits and failed
authorization stop the run. Empty accounts or unavailable content can skip
dependent checks. Failures and skips return a nonzero status.
