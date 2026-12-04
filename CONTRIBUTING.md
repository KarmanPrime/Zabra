# Contributing to Zabra

Thanks for considering a contribution! By contributing, you agree that your
contributions are licensed under the Apache-2.0 license (inbound = outbound).

## Ground rules

1. **Safety invariants are non-negotiable:** Recycle-Bin-only deletes; ebook
   and document trees never touched; incomplete/in-progress downloads never
   touched; duplicates never deleted; only the app's own child encoder process
   may be terminated; interrupted jobs resume. See docs/development.md.
2. **Tests and experiments use temporary folders and synthetic media only.**
   Never point tests or experiments at a real media library. App runs use a
   temp APPDATA/LOCALAPPDATA and a temp config.
3. **Characterization-first:** pin current behavior with tests in `tests/`
   before refactoring the engine boundary.
4. **No personal paths or usernames in code.** Factory defaults + config
   overrides; the developer's own setup keeps working through `config.json`.
5. **Keep the engine command stable for existing configs.** Protocol changes
   need a capability probe and a fallback (see `hb_json_progress`).

## Workflow

1. Branch from `main`.
2. Make the change; add/extend tests.
3. Gates (all must pass):
   - `python -m pyflakes zabra.py hb_backend.py pyside6_gui.py platform_ops.py wizard.py`
   - `python -m pip install pytest PySide6` (once)
   - `set QT_QPA_PLATFORM=offscreen` (PowerShell: `$env:QT_QPA_PLATFORM = "offscreen"`) then `python -m pytest tests -q`
   - `python zabra.py --config <temp folder>\config.json --selftest` with a temp config
   - CI runs the same pytest command on windows-latest for every pull request.
4. Commit with an imperative subject (`feat:`, `fix:`, `refactor:`, `docs:`,
   `test:`, `chore:`). One logical change per commit.
5. Open a pull request describing the change and the gates you ran.

## Development setup & test details

See [docs/development.md](docs/development.md) — architecture, fixtures, the
fake-CLI stub, and machine-specific pitfalls.

## Reporting bugs

Include the per-file encoder log (`logs\handbrake\<name>.log`) and the relevant
`events.jsonl` lines. Redact personal paths and media titles before posting.
