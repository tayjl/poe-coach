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

- **Phase 2 step 2.1** (engine manager): suite green, reviewed. Not committed yet; commit hash to be added.
  - `src/poecoach/engine/manager.py`; `pin.toml` pins PoB2 v0.26.0; `_SimpleGraphic.def.lua` shipped in the repo, hash-checked.
  - Downloads the 402 MiB release only on a click. Checks size and SHA-256.
  - Extracts an allow-list (~92 MB). Checks the two DLL hashes.
  - Switches the active version atomically (`active.json`). Keeps the previous version for rollback.
  - Sweeps crash leftovers. Free-disk check.
  - Settings → Engine page: download, update, re-download, progress with Cancel, rollback.
  - Now panel engine line follows the engine status.
  - Quit cancels a running download (waits up to 3 s).
  - NOTICE updated (PoB2, LuaJIT, lua-utf8, base64.lua LGPL note).
  - `.gitattributes` keeps the def file's bytes.
  - Release zip layout checked by reading its central directory with HTTP Range requests: flat (no wrapper folder); every allow-list entry present.

## Not verified (needs the user in-game)

- Step 2.1: a real 402 MiB download and install end to end.
- Step 2.1: Defender / SmartScreen on a clean machine.
- Step 2.1: locked-file cases.
- Step 2.1: quit mid-download in the real app.
- Step 2.1: the Engine page has not been looked at by a human.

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
- Two app instances installing the engine at once can collide (install lock is per process).
- Engine status checks that files exist but does not re-hash them.

## Next

- **Phase 2 step 2.2**: headless worker.
  - `headless.lua` (own file); `worker.py` with stdout protection.
  - Smoke test on `tests/fixtures/pob/jane_lich.xml`: Life 585, ES 704, CombinedDPS 665.917 (within 1%).
  - Full DPS via `calcFunc`. Weapon and ring swaps. Rough fallback.
  - Open: Windows Defender / SmartScreen behaviour with unsigned PoB DLLs is untested.
- Before 3.2: verify the trade link format.
- Before 5.3: verify the Hermes stream-json format.
- Contributor files (`CONTRIBUTING.md` and related) after the first proper release (roadmap R.1).
