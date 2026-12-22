# Status

Last updated: 2026-12-21. Source of truth for the plan: [docs/design/architecture.md](design/architecture.md) §6.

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

- **Phase 2 step 2.1** (engine manager): suite green, reviewed. Commit `61c42cd`. Pushed.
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

- **Phase 2 step 2.2** (PoB2 headless worker): done. Commit `4496bf7`. Pushed.
  - Own `headless.lua`; worker subprocess with stdout protection.
  - `EngineClient`: 60 s boot timeout, 60 s load timeout, 10 s per op. Restart backoff 1/2/4/8/16/30 s. Safe `close()`.
  - `rough_fallback(verdict, err)` exists; wired in step 2.9 (per the verdict-engine plan).
  - Result `dps` field: `TotalDotDPS` for showAverage skills, otherwise `CombinedDPS`.
  - Warm item swap: about 9–13 ms.
  - Checked against the user's PoB2 0.26.0 GUI:
    - Jane_Lich (DoT, Soul Extraction): Life 693, ES 778, EHP 1307, DoT DPS 1846.1. All match.
    - Titan 2h: Full DPS 15,399.2 base; 9,015.2 with The Hammer of Faith in Weapon 1. Both match.
- **Legacy 0.5 passive tree add-on** (part of 2.2; commit `98dad12`. Pushed):
  - Optional click-to-install in Settings → Engine, after an "outdated for 1.0" warning.
  - One 400 KB Range download of `TreeData/0_5/tree.lua`, SHA-pinned in `pin.toml`.
  - Original 0_5 Titan build: Life 3616 exact. CombinedDPS +1.9% vs the build's saved number (unexplained; likely saved by an older PoB).
- Tests at step 2.2: 606 passed. The `pob` suite needs the engine and skips cleanly without it.
- **Steps 2.3–2.5** (commit `94e7dae`; plan: [verdict-engine.md](design/verdict-engine.md)):
  - Contract v2 (`poecoach/2`) and migration 0002.
  - PoB code paste and PoB2 save reader.
  - Unique data from the pinned PoB2.
  - Research note `docs/research/06-unique-verdict-data.md` (commit `9eaa387`).
- **Steps 2.6–2.9** (commit `4f4fbdf`; review fixes in `bbb5562`):
  - My build sync, guide lookup, PoB compare, verdict decision table.
  - Review fixes: shutdown races, row 5, stored PoB numbers.
- **Step 2.10** (commit `4d648e7`): verdict card, My build page, Now build line and Sync folder message.
- **Step 2.11** (labelled rare estimate, optional): not found in commits.
- `9eaa387`: verdict-engine plan and launch command fix.

## Phase 3 and independence steps (committed)

- **Steps I0–I10**: the commit messages name the steps. No plan doc for them is found in `docs/`. The only repo doc these commits add is `docs/research/07-independence-spikes.md` (commit `1d5cdb3`).
  - `1d5cdb3` I0: tree layout op, perf targets, spike research note.
  - `2f73a12` I1: log parser for refunds, log open, own chat and ascendancy.
  - `b9b613e` I2: migration 0003 and independence models.
  - `5199c44` I3: build composer, quest inputs and load check.
  - `a86746b` I4: quest rewards, auto-fill by act and quest precedence.
  - `ca028a5` I5: gear capture, migration 0004 and ask-before-replace.
  - `33b8872` I9: eval_nodes op, tree layout file and idle engine shutdown.
  - `b21b6ec` I6: calibration against the in-game panel.
  - `741fbbf` I10: passive tree replay, point budget and own-character marking. **Committed, not pushed.**
- **Step 3.0** (plan not found in `docs/`):
  - `ed9f233` part 1: build stats, card history, display mode, tree services and lock order.
  - `1ba6101` part 2: character slots, guide view and overlay digest.
- **Step 3.1** (plan not found in `docs/`): `7f4afce` Gilt & Soot theme, bundled fonts, tab restructure and window geometry. Pushed.
- **Step 3.2** (roadmap: Worth line, rare tier, Search on trade link): `847d355` Character view with paper doll, capture mode, compare with game and quest checklist. **Committed, not pushed.**

## Git state

- `origin/main` = `7f4afce`. Everything up to and including `7f4afce` is pushed.
- Local `main` is ahead by 2, both pending the owner's approval to push: `741fbbf` (I10) and `847d355` (3.2).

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

- The guide's named unique gets no boost.
- Guide websites (Maxroll, Mobalytics) are not fetched: use their .build export or PoB code.
- The CLI "database is busy" message also covers other SQLite operational errors.
- Two app instances installing the engine at once can collide (install lock is per process).
- Engine status checks that files exist but does not re-hash them.
- No Windows Job Object: a worker can be orphaned if the app is hard-killed.

## Visual v4 Qt build (uncommitted, on `main`)

- Plan: [docs/design/visual-v4/qt-plan.md](design/visual-v4/qt-plan.md) (steps S1–S8). Local handoff note `.hermes-handoff/LATEST.md` is local only, not committed.
- S1 done: theme v4 tokens, Vollkorn fonts replacing Alegreya SC / Source Sans 3, `test_theme.py`, `tests/ui/test_shots.py` harness.
- S4 done: `core/services.py` `item_class` / `is_two_handed` / `ghost_off_hand`, fixtures in `tests/fixtures/items/class/`, `tests/core/test_item_class.py`.
- S2 done, not reviewed: `ui/assets/symbols/` (33 SVGs), `ui/assets/grain.png`, `ui/art.py`, `tests/ui/test_art.py`.
- Last reported suite: 1570 passed, with S2 included. Not re-run for this update.
- Review of S1+S4: no Critical. Six improvements not yet routed:
  1. Label roles render flat 14 px until S5/S6; h3 colour GILT → BONE. Fix: route `make_label` through `apply_font`, or accept until S5/S6. (frontend)
  2. `theme.font()` smcp ≥ 16 guard is an assert: raise `ValueError` and update the test. (frontend)
  3. `load_fonts()` raises `OSError` on a missing or unreadable file: report it like the -1 case. (frontend)
  4. `_features_ok`: pointless `except AttributeError`; skipped when a font failed, so the fallback never turns on. (frontend)
  5. Two-handed sword/axe/mace (no Item Class line) return `None`, so no ghost off hand. Add keyword entries; needed for S5b. (backend)
  6. `tests/fixtures/items/class/*.txt` missing from SOURCES.md; names look hand-built. (backend)
- Known issues:
  - The S1 builder ran `ruff format .` repo-wide and reformatted 34 untracked design scripts (formatting only).
  - `docs/design/visual-v4` is 37 MB. Trim pending the owner's approval; the list is in `.hermes-handoff/LATEST.md`.
  - Empty stray scratch folder `poe-coach/visual-v4-bak-v4b`: delete by hand.

## Next

- Visual v4 Qt build, in order:
  1. Route review fixes 1–4 to frontend and 5–6 to backend.
  2. Reviewer on S2 and the fixes.
  3. S3: painters and icons.
  4. S5a/b/c: Character page.
  5. S6 (card) and S7a (strip) in parallel.
  6. S7b: frameless chrome, alone.
  7. S8: cleanup.
- Commit and push of `741fbbf` (I10) and `847d355` (3.2): pending the owner's approval.
- Trim `docs/design/visual-v4` (37 MB): pending the owner's approval.
- Verdict engine step 2.11 (labelled rare estimate): status not found in commits.
- Roadmap after 3.2 ([architecture.md](design/architecture.md) §6):
  - 3.3 Opt-in trade search, off by default.
  - 4.1 Diff engine and next 3 actions; 4.2 Guide tab, Now actions, deaths per session.
  - 5.1 Hermes skill on the CLI; 5.2 MCP server; 5.3 Adapter registry and Ask tab; 5.4 SDK chat.
  - 6 Installer, start with Windows, docked overlay, `oauth_ggg` stub.
- Before 3.2: verify the trade link format. Open: the 3.2 commit does not say it was checked.
- Before 5.3: verify the Hermes stream-json format.
- Contributor files (`CONTRIBUTING.md` and related) after the first proper release (roadmap R.1).
