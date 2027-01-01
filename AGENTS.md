# Repository conventions

Write code in the style of its neighbors.

- Keep the layers in `smelt.yml`. Only the modules listed there under
  `third_party` import httpx2. Tests use `httpx2.MockTransport` through `transport=`.
- Models in `spotifyify/models` keep the wire names of Spotify's OpenAPI schema;
  see `docs/models.md`.
- Keep the public names and import paths that `docs/migration-0.9.md` promises.
- Raise a `SpotifyError` subclass that names the failure, or `TypeError` and
  `ValueError` for invalid arguments.
- Put the reason for a special case in a name or a test name, not in a comment.
- Name tests of one topic `test_<module>_<topic>.py`.
- Document behaviour for users in `README.md` or `docs/`, and user-visible changes
  in `CHANGELOG.md` under `Unreleased`.
- Never edit `.smelt/style.yml`, relax `smelt.yml` or record debt to pass a check.
- Give every `noqa`, `type: ignore` and `# smelt: ignore[family/rule-name] -- reason`
  a true reason.

Before finishing a change, run:

```bash
uv run smelt check --changed
uv run prek run --all-files
uv run pytest
```
