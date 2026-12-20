# Status

Last updated: 2026-12-20. Source of truth for the plan: [docs/design/architecture.md](design/architecture.md) §6.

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

- **Phase 2 step 2.1** (engine manager): suite green, reviewed. Commit `61c42cd`; not pushed yet.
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

- **Phase 2 step 2.2** (PoB2 headless worker): done. Commit `4496bf7`; not pushed yet.
  - Own `headless.lua`; worker subprocess with stdout protection.
  - `EngineClient`: 60 s boot timeout, 60 s load timeout, 10 s per op. Restart backoff 1/2/4/8/16/30 s. Safe `close()`.
  - `rough_fallback(verdict, err)` exists but is not called yet (wired in 2.3).
  - Result `dps` field: `TotalDotDPS` for showAverage skills, otherwise `CombinedDPS`.
  - Warm item swap: about 9–13 ms.
  - Checked against the user's PoB2 0.26.0 GUI:
    - Jane_Lich (DoT, Soul Extraction): Life 693, ES 778, EHP 1307, DoT DPS 1846.1. All match.
    - Titan 2h: Full DPS 15,399.2 base; 9,015.2 with The Hammer of Faith in Weapon 1. Both match.
- **Legacy 0.5 passive tree add-on** (part of 2.2; commit `98dad12`, not pushed):
  - Optional click-to-install in Settings → Engine, after an "outdated for 1.0" warning.
  - One 400 KB Range download of `TreeData/0_5/tree.lua`, SHA-pinned in `pin.toml`.
  - Original 0_5 Titan build: Life 3616 exact. CombinedDPS +1.9% vs the build's saved number (unexplained; likely saved by an older PoB).
- Tests: 606 passed. The `pob` suite needs the engine and skips cleanly without it.

## Not verified (needs the user in-game)

- Step 2.1: a real 402 MiB download and install end to end.
- Step 2.1: Defender / SmartScreen on a clean machine.
- Step 2.1: locked-file cases.
- Step 2.1: quit mid-download in the real app.
- Step 2.1: the Engine page has not been looked at by a human.
- Step 2.2: Windows Defender / SmartScreen behaviour with unsigned PoB DLLs is untested.
- Step 2.2: no live GitHub download test for the legacy tree add-on.

- The card does not steal focus from PoE2.
- Esc capture feels right. Fallback: set `card.esc_closes` to `false`.
- Card placement over the game window.
- Exclusive fullscreen behaviour.
- Real tray icon at 16 px.
- CLI clipboard path on a real clipboard (untested).
- Act 5/6 and Cruel zone data come from web notes, not real logs.
- Item parser: Mirrored and rune line wording, and charm descriptions, not checked against the live client.

## Known limits

- No DPS or EHP in verdicts yet (step 2.3 wires PoB numbers in).
- No comparison against worn gear yet.
- The guide's named unique gets no boost.
- Guide websites (Maxroll, Mobalytics) are not fetched: use their .build export or PoB code.
- The CLI "database is busy" message also covers other SQLite operational errors.
- Two app instances installing the engine at once can collide (install lock is per process).
- Engine status checks that files exist but does not re-hash them.
- No Windows Job Object: a worker can be orphaned if the app is hard-killed.

## Next

- Verdict engine (steps 2.3–2.11, [docs/design/verdict-engine.md](design/verdict-engine.md)). Next up: 2.3, 2.4 and 2.5 in parallel.
- Origin push of steps 2.1–2.2: pending the user's approval.
- Before 3.2: verify the trade link format.
- Before 5.3: verify the Hermes stream-json format.
- Contributor files (`CONTRIBUTING.md` and related) after the first proper release (roadmap R.1).
