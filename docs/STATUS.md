# Status

Last updated: 2026-12-22. Plan: [docs/design/architecture.md](design/architecture.md) §6.

**Git:** `main` at `14e416f`, 3 commits ahead of `origin/main` (`7f4afce`). Not pushed. Push needs the owner's approval. Working tree had no uncommitted changes at this update.

## Decided by the owner (2026-12-22)

- Overlay mock version 2 is approved ([ui-spec](design/overlay/ui-spec.md), [mock-2.html](design/overlay/mock-2.html)).
- Looking at another guide stage is only looking. Item checks always use the character's current stage.
- A unique the guide wants leads the verdict. Otherwise the engine leads and the guide's line sits below.
- No PoB numbers means "Can't tell", never a rough verdict.

## Works (committed)

- Phases 0–1: scaffold, SQLite (WAL), `Client.txt` tracking, `Config.ini`, BuildPlanner parser, item parser, tray app, CLI (`poecoach status`, `item`, `guide next`).
- Phase 2: PoB2 engine manager and headless worker (pinned v0.26.0), PoB code and save readers, unique data, My build sync, guide lookup, PoB compare, verdict card. Legacy 0.5 tree add-on. Step 2.11 (labelled rare estimate): not found in commits.
- Independence steps I0–I10 (`1d5cdb3` … `741fbbf`): tree layout, log parser, build composer, quests, gear capture, passive tree replay.
- Phase 3: `ed9f233`, `1ba6101` (3.0), `7f4afce` (3.1 Gilt & Soot theme), `847d355` (3.2 Character view).
- `14e416f` (v4 look):
  - new look; Skills and Tree pages; main skill choice; tracked pairs
  - card fixes: click guard, pinning, sizing
  - item stats in the Character page's item box

## Tests

Last full run, just before `14e416f`:

- Outside `tests/ui`: 1849 passed, 2 skipped.
- `tests/ui`, file by file: 1870 passed, 31 skipped. One outdated test was fixed and passes.
- `uv run pytest -q -m pob`: 91 passed.

## In progress

- Decision engine step 1: stop the one-sided "Upgrade". Plan: [decision-engine-plan.md](design/decision-engine-plan.md).
- Overlay step O1: right guide stage. Plan: [overlay/build-plan.md](design/overlay/build-plan.md).

## Next

- Order of work: the merged table in [overlay/build-plan.md](design/overlay/build-plan.md) (E and O steps).
- Overlay step O0 comes first: the owner runs a probe panel in the real game.
- Push `741fbbf`, `847d355`, `14e416f`: owner's approval.
- Trim `docs/design/visual-v4` (37 MB): owner's approval.
- Roadmap after 3.2 ([architecture.md](design/architecture.md) §6):
  - 3.3 opt-in trade search, off by default. Verify the trade link format first.
  - 4.1 diff engine and next 3 actions; 4.2 Guide tab, Now actions, deaths per session.
  - 5.1 Hermes skill on the CLI; 5.2 MCP server; 5.3 adapter registry and Ask tab (verify the Hermes stream-json format first); 5.4 SDK chat.
  - 6 installer, start with Windows, `oauth_ggg` stub.
- Contributor files (`CONTRIBUTING.md` and related) after the first proper release (roadmap R.1).

## Not verified

- Whether a panel over the real game can be clicked without it losing focus (step O0).
- Real monitors with mixed scaling.
- Speed beside the real game under load. Judge it on a busy PC, not a quiet one.
- Card does not steal focus from PoE2; Esc capture; card placement over the game window; exclusive fullscreen.
- Real tray icon at 16 px. CLI clipboard path on a real clipboard.
- Act 5/6 and Cruel zone data come from web notes, not real logs.
- Item parser: Mirrored and rune line wording, and charm descriptions, against the live client.
- Engine (2.1, 2.2): a real 402 MiB download and install; Defender / SmartScreen with unsigned PoB DLLs; locked-file cases; quit mid-download; the Engine page has not been checked by a person; no live download test for the legacy tree add-on.
- Review items from the S1/S4 visual review (fonts, label roles, two-handed weapons, fixture list): fixed status unknown.

## Known limits

- The guide's named unique gets no boost.
- Guide websites (Maxroll, Mobalytics) are not fetched. Use their `.build` export or PoB code.
- The CLI "database is busy" message also covers other SQLite errors.
- Two app instances installing the engine at once can collide (install lock is per process).
- Engine status checks that files exist but does not re-hash them.
- No Windows Job Object: a worker can be orphaned if the app is hard-killed.
