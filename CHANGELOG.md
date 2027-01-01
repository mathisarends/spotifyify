# Changelog

## Unreleased

### Breaking changes

- `SpotifyAPIError` and `SpotifyRateLimitError` no longer accept `details=None`.
  Omit the argument instead. They accept any mapping and copy it, and
  `error.details` is still a `dict`.
- `spotifyify.exceptions` is now `spotifyify.errors`. Imports of the error classes
  from `spotifyify` keep working.

### Removed

- The MCP server example and its `examples` dependency group.

### Fixed

- A token response with `"refresh_token": null` or `"scope": null` no longer drops
  the known refresh token or scopes. Both now count as omitted.
- Validate every ID and URI before sending a batch. A blank playlist URI now
  raises `ValueError`. An explicit `replace(id, [])` still clears the playlist.
- Enforce the 1,000-result search window, shorten the final iterator page,
  cap artist discographies at 10 and support 100 playlist items per page.
- Read local playlist tracks, mixed show episodes and chapters, missing album
  genres, nullable simplified audiobook counts and nested playback restrictions.
  Existing flat playback action accessors remain available.
- Preserve the longest rate-limit deadline after every 429, even on a final
  attempt. Handle malformed delays and unrepresentable UTC timestamps.
  Prevent ambiguous retries of play, seek and reorder commands.

### Changed

- Default to Spotify Personal. Select Business with `api_mode="business"`.
  The earlier `development` and `extended` values keep working. Both tiers use
  modern playlist and library routes. Accessible public playlist contents can
  use client credentials. `new_releases(country=...)` warns and ignores the
  retired parameter.
- Use tier-specific batch endpoints, deduplicate IDs per call and restore
  original positions. `concurrency` now limits active requests across the client.
  Later library write failures report partial progress through `SpotifyBatchError`.
- Retry transient read failures within a shared request budget. Refresh a
  rejected managed token once, coordinating concurrent 401 responses.
  Hook failures are isolated and async handlers have a configurable timeout.
- A closed `SpotifyAPIClient` raises `SpotifyClientClosedError`. It subclasses
  both `SpotifyError` and `RuntimeError`, so existing `except RuntimeError`
  handlers keep working.
- `artists.related()` emits a `DeprecationWarning` through `warnings.deprecated`
  instead of printing to stderr.
- `playlists.iter_items()` accepts `market` and `additional_types`,
  `player.iter_recently_played()` accepts `after` and `before`, and
  `users.iter_following()` accepts `type` and `after` as declared keywords.
  Other keywords raise `TypeError`; use `playlists.items(fields=...)` for
  field projections.
- `Confidence`, `HTTPStatusCode`, `MusicalKeyValue`, `TimeSignatureValue` and
  `VolumePercent` are declared with `type`. Validation is unchanged. Generated JSON
  schemas list them under `$defs`; read `Confidence.__value__` for the annotated type.
- `AccessTokenProvider.get_access_token()` declares keyword-only parameters, which is
  how the client has always called it. Existing providers still match.
- `RetryPolicy` names the invalid argument when a backoff, wait or jitter value
  is negative or not finite.
- `CacheHandler.get_cached_token()` and the JSON helpers in `spotifyify.http` are
  annotated with `JsonValue` instead of `Any`. Type checkers now ask callers to check
  a value before use. Custom handlers that return `dict[str, Any]` still match.

### Added

- Add multi-type `search` with `best_match`, audiobook and chapter resources,
  saved audiobooks, mixed library URI operations, playlist detail projections,
  cover upload and `player.currently_playing()`. Business apps can browse
  categories and markets. Player history accepts a market.
- Add `RateLimiter`, `QuotaStore`, `MemoryQuotaStore`, `SpotifyQuotaExceededError`,
  `SpotifyQuotaStoreError`, `SpotifyTimeoutError`, `RefreshingTokenProvider` and sanitized `on_event`
  notifications alongside the existing `on_retry` hook.
- `spotifyify.oauth2` exports `capture_local_code`, `parse_callback_url` and
  `TokenInfo`. The `spotifyify.oauth2.callback` import path still works.
- The published `Playlists(client=spotify)` constructor still accepts a
  high-level client alongside the low-level `Playlists(http)` form.

### Internal

- Pin both official Spotify contracts. Verify active operations, response
  models and batch limits offline. Compare upstream changes on manual CI runs
  and weekly main pushes. Add separate read-only app and user smoke checks.
- Check the installed package with `pyright --verifytypes` and declare explicit
  types for shared Pydantic configuration, HTTP options and context managers.
- `spotifyify.http.HttpTransport` takes `timeout_seconds` and sends one
  `HttpRequest` value. Resource namespaces receive the `SpotifyAPIClient`.
- `spotifyify.utils` moved into `spotifyify.validation`, and
  `spotifyify.models.common` is now `spotifyify.models.primitives`. Unused
  batching helpers were removed. Public imports from `spotifyify`,
  `spotifyify.models` and `spotifyify.schemas` are unchanged.
- [Smelt](https://github.com/mathisarends/smelt) 0.43.0 enforces the Smelt House
  Style in `.smelt/style.yml`. `smelt.yml` adds the choices of this project,
  rejects import cycles and access to private names of other modules, and keeps
  word budgets for `README.md` and `docs/`. prek runs Ruff, Pyright and Smelt as
  separate hooks from `uv.lock` in the commit hook and in CI.
- `spotifyify.http.retry` replaces the `retry_event`, `retry_policy` and
  `retry_context` modules. Import `RetryPolicy`, `RetryEvent`, `OnRetryHook` and
  `HttpMethod` from `spotifyify.http`, which still exports them. The unused
  `current_retry_hook` alias was removed.

## 0.9.0 (2026-11-03)

### Breaking changes

- Remove the optional CLI, the `spotifyify` console command and the `[cli]` extra.
  Use the async Python client and explicit OAuth helpers instead.
- Use HTTPX2 (`httpx2>=2.16.0,<3`) for API and OAuth requests. Injected transports,
  response type checks and underlying transport exceptions must use HTTPX2 types.
- Default to Spotify's Development Mode contract. Apps with Extended Quota
  access can select `api_mode="extended"`; this does not grant quota access.
- Require explicit user authorization before user-scoped calls. Tokens are
  cached per client ID and profile in the user's application data/cache directory,
  rather than automatically reading a project-local cache.
- Preserve missing `get_many()` results as `None` in input order. Canonical
  playlist model fields are `items`/`item`; field-filtered pages return
  `PlaylistProjection`.

### Added and improved

- Expose `SpotifyClient`, `SpotifyAPIClient` and `SpotifyError` as the preferred
  public names. Keep compatibility aliases including `Spotifyify`, `find()`,
  `playlists.tracks()`, `session()` and async `close()`.
- Isolate request tokens and retry hooks per client and async task through
  `request_context()`. Support caller-owned token providers and injectable HTTP
  transports; the client closes its HTTP transport during cleanup.
- Serialize refreshes, preserve token grants, discard revoked grants and write
  token caches atomically. Provide explicit loopback OAuth callback helpers.
- Validate inputs before authentication, paginate lazily and batch large reads
  and playlist writes. Report partial writes through `SpotifyBatchError`.
- Guard unsafe retries, cap backoff and retry waits, and share rate-limit cooldowns
  across requests on one client. Normalize transport and malformed-response errors.
- Maintain typed resource models with `py.typed`, legacy playlist aliases and
  a pinned OpenAPI source. Reject complete pages without an item collection.
- Validate Python and MCP examples and run CI on Windows and Linux with Python
  3.13 and 3.14, including linting, formatting, type checking and distribution builds.

See the [migration guide](docs/migration-0.9.md) before upgrading and the
[release checklist](docs/releasing.md) for publication steps.
