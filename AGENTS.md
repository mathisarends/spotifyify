# Repository conventions

Write code in the style of its neighbors, then run `uv run smelt check --changed`
and fix the findings.

- spotifyify is a typed async client for the Spotify Web API. Resource
  namespaces build requests, `spotifyify/client.py` sends them through
  `spotifyify/http`, and `spotifyify/spotify.py` wires the public `SpotifyClient`.
  The layers in `smelt.yml` enforce this direction.
- Only the HTTP modules listed under `importers` in `smelt.yml` import httpx2.
  Tests replace the network with `httpx2.MockTransport` through `transport=`.
- Response models in `spotifyify/models` follow Spotify's OpenAPI schema and
  keep its wire names; see `docs/models.md`.
- Keep the public names and import paths that `docs/migration-0.9.md` promises.
  A compatibility alias gets a reasoned `# smelt: ignore-next[...]`.
- Raise a `SpotifyError` subclass that names the failure. `TypeError` and
  `ValueError` stay for invalid arguments.
- Put the reason for a special case in a name or in a test named after it,
  not in a comment, and document behaviour for users in `README.md`.
- Unit tests mirror the package: `tests/http/test_transport.py` covers
  `spotifyify/http/transport.py`, and `test_<module>_<topic>.py` adds a topic.
- Document user-visible changes in `CHANGELOG.md` under `Unreleased`.

Before finishing a change, run:

```bash
uv run prek run --all-files
uv run pytest
```

`prek` runs Ruff, Pyright and Smelt. Never edit the managed `.smelt/base.yml`;
deviations belong in `smelt.yml`. Ruff settings live in `.smelt/ruff.toml` and
`pyproject.toml`.
Give every `noqa` and `type: ignore` a reason. Use
`# smelt: ignore[family/rule-name] -- reason` for an inline Smelt exception. Do not
relax `smelt.yml` or record debt to pass a check.
