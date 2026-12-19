# Status

Last updated: 2026-12-19. Source of truth for the plan: [docs/design/architecture.md](design/architecture.md) §6.

## Done

- **Phase 0** (scaffold): commit `7da5f0c`.
- **Phase 1** (roadmap 1.1–1.7): commits `36d05d3` and fixture fix `fe7eb67`. On GitHub. CI run `50550417607` green: 463 passed, 4 skipped, windows-latest.
- CI: `actions/checkout@v7`, `setup-uv` pinned to SHA `36300bab` (v10.4.2), Node 24.

## What Phase 1 contains

- SQLite storage (WAL) with migrations.
- `Client.txt` live tracking: level; deaths (only with a known roster); zone and act; rotation-safe.
- `Config.ini`: active builds.
- BuildPlanner `.build` parser: guide stages.
- Item text parser. Mod data `mods.json` from PoB2 v0.26.0 data.
- Heuristic verdict (method `rough`):
  - `upgrade`: coverage ≥ 0.50 and matched priorities ≥ min(2, readable priorities).
  - `sidegrade`: coverage ≥ 0.25.
  - `fix_resists`: total elemental resistance < 30.
  - Otherwise `skip`.
- `core/services.py` facade.
- PySide6 tray app: verdict card, Now panel, card-trigger settings.
  - Esc closes the card while it is shown (setting `card.esc_closes`).
  - Trial mode.
  - One-time fullscreen tip.
  - Ctrl+D is rejected for EE2.
- CLI: `poecoach status`, `poecoach item`, `poecoach guide next`.
  - `--json` uses schema `poecoach/1`.
  - Exit codes: 0 ok, 1 no data, 2 usage, 3 DB busy.

## Not verified (needs the user in-game)

- The card does not steal focus from PoE2.
- Esc capture feels right. Fallback: set `card.esc_closes` to `false`.
- Card placement over the game window.
- Exclusive fullscreen behaviour.
- Real tray icon at 16 px.
- CLI clipboard path on a real clipboard (untested).
- Act 5/6 and Cruel zone data come from web notes, not real logs.
- Item parser: Mirrored and rune line wording, and charm descriptions, not checked against the live client.

## Known limits

- No DPS or EHP numbers yet (Phase 2, headless PoB).
- No comparison against worn gear yet.
- The guide's named unique gets no boost.
- The CLI "database is busy" message also covers other SQLite operational errors.

## Next

- **Phase 2**: headless PoB engine.
  - Open: Windows Defender / SmartScreen behaviour with unsigned PoB DLLs is untested.
- Before 3.2: verify the trade link format.
- Before 5.3: verify the Hermes stream-json format.
- Contributor files (`CONTRIBUTING.md` and related) after the first proper release (roadmap R.1).
