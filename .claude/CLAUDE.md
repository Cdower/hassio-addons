# hassio-addons

## Environment

- Python is managed by uv, with one project and `.venv/` each (no root venv): `acpro-thermostat` and `calibre-web-automated` (3.13), `tests/claude_hooks` (3.13), `tests/sleeptracker` (3.14)
- Run tools with `uv run --project <dir> --locked ...`; there is nothing to activate
- After editing a `pyproject.toml`, refresh its lock with `uv lock --project <dir>`

## Linting

- All checks: `prek run --all-files` (hooks in `prek.toml`; CI runs the same ones)
- Covers ruff, bandit, shellcheck, hadolint, actionlint, zizmor, yamllint and secret scanning
- Some hooks fix files in place; review and re-stage what they change

## Testing

- Add-ons: `uv run --project <addon> --locked --group test pytest <addon>/tests` (`acpro-thermostat`, `calibre-web-automated`)
- Sleeptracker: `uv run --project tests/sleeptracker --locked pytest -c tests/sleeptracker/pytest.ini tests/sleeptracker`
- Claude Code hooks: `uv run --project tests/claude_hooks --locked pytest -c tests/claude_hooks/pytest.ini tests/claude_hooks`
- Single test: replace the test directory with `path/to/test_file.py::test_name`
- `homebox` has only `homebox/tests/smoke.sh`, which needs a built image (see `ci.yaml`)
