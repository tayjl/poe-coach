# Status

Last updated: 2026-12-24. Plan: [docs/design/architecture.md](design/architecture.md) §6.

**Git:** `main` is pushed to `origin` with S1 to S7 of [the easier plan](design/easier-plan.md) (2026-12-24). Commit, push and deletion each need the owner's yes.

**Goal:** a public Mobalytics replacement for PoE2: a Windows app plus an in-game overlay, for players with one monitor. The decision engine ("better or worse?") is the core.

**State:** every roadmap step that can be done without the real game, a clean PC or the owner's decision is built. What is left is under "Waiting on the owner" and "Not verified".

## Decided by the owner

- Overlay mock version 2 is approved ([ui-spec](design/overlay/ui-spec.md), [mock-2.html](design/overlay/mock-2.html)).
- Looking at another guide stage is only looking. Item checks always use the character's current stage.
- A unique the guide wants leads the verdict. Otherwise the engine leads and the guide's line sits below.
- No PoB numbers means "Can't tell", never a rough verdict. No public accuracy claims.
- Wrong weapon, but the skill still works from the other weapon set (2026-12-23): show the lower DPS. "Stops" only when no weapon set can use the skill.
- No trade search inside the app (2026-12-23). "Search on trade" opens the browser. The code for it is deleted; the empty `trade_searches` table stays, as removing it would need a migration.
- Parallel work, one review per batch; a separate review only for wrong answers, wrong gear or data loss.

Decided by the agent, open to a no:

- An item the main skill can't use is always Worse, even if a spare weapon in set 2 is stronger.
- The "Guide pick" bar is stone, not green (one constant, `GUIDE_BAR`).
- Prices: `~38 ex`, with `Unsure` when the data is thin. Rares get words only ("Likely worth selling"). A price never changes an answer.
- One running copy per database. "Start with Windows" is off until ticked and starts in the tray.
- The strip and the AI are off until the player turns them on.

## Built

| Part | Where |
|---|---|
| Decision engine, steps 1 to 9 ([plan](design/decision-engine-plan.md) §13) | `calc/`, `verdict/`, `Services.check_item`, `finish_checks` |
| Card: six answers, warnings, "What would make this work?" | `ui/card.py`, `ui/answerview.py` |
| "Best stats" on a pinned item of the Character page | `calc/statrank.py`, `ui/beststats.py` |
| Overlay O1 to O6: Next, Gear, Skills, Tree, strip, settings, the engine's answer ([plan](design/overlay/build-plan.md) §6) | `ui/overlay*.py`, `core/guidepanel.py` |
| "Change stage" with "Set by you" on every page, the card and the overlay | `Services.set_stage_pin`, `ui/progress.py` |
| Guide fixes (2026-12-23), tried on a real Mobalytics and a real Maxroll guide: every flask and charm slot, all listed stats, uniques first in Next, "Ready for Endgame? Change stage", Maxroll's markup, "Uniques" on the Progress page | `ingest/buildfile.py`, `guide/stages.py`, `core/guidepanel.py`, `ui/uniques.py` |
| S1: add a downloaded guide zip to the game on a click; updates ask first and keep the old files | `guide/download.py`, `ui/guidepicker.py` |
| S2: the engine is a 5.3 MiB download, each file checked against a pinned hash; the full zip is the way back | `engine/manager.py`, `engine/engine_files.json` |
| S3: item answers without a PoB build, from the log, the guide and copied gear | `core/ownbuild.py`, `core/ownstore.py`, `Services.check_item` |
| S4: setup on the Character page, one question at a time: who, guide, gear, gems, calculator, attributes, a check against the game. The overlay shows which gear to copy ([as built](design/easier-plan.md)) | `core/setup.py`, `ui/setup.py`, `CharacterView._sync_setup` |
| S5: "Wrong?" on the Loot page saves a report without names, ready to paste in a chat ([as built](design/easier-plan.md)); [a page for testers](testers.md) | `core/report.py`, `ui/report.py`, `Services.save_report` |
| S6: short questions in town, Done and Undo on gem steps, rewards by zone, how to get a unique, a passive order, the weakest slot ([as built](design/easier-plan.md)) | `core/questions.py`, `core/gemstore.py`, `ui/told.py`, `tree/advise.py`, `Services.weakest_slot` |
| S7: a button for each "Can't tell" with a fix, "Does the game show these?" at the end of setup, one line for what was guessed, the 3% limit the same both ways, lines PoB never counts are named ([as built](design/easier-plan.md)) | `FIXES` in `ui/answerview.py`, `Services.numbers_match`, `verdict/certainty.py` |
| Prices from poe2scout, "Search on trade" opens the browser | `pricing/`, `ui/prices.py` |
| Ask tab: the player's own AI program or API key ([docs/ai.md](ai.md)) | `ai/`, `ui/ask.py`, `ui/ai_settings.py` |
| CLI, MCP server and OpenCode skill ([docs/opencode.md](opencode.md)) | `cli/`, `tools.py`, `integrations/` |
| App bundle, installer script, release workflow ([docs/packaging.md](packaging.md)) | `packaging/`, `.github/workflows/release.yml` |
| Database schema 15 (0014: what a player says about a character without a PoB build; 0015: gems socketed since a PoB save); shared JSON `poecoach/5` | `storage/migrations/` |

Not built on purpose: the labelled rare estimate (2.11), the `oauth_ggg` stub (GGG's registration is closed), contributor files (after the first release), blind labels (engine step 10, needs a public test version).

## Tests

2026-12-24, on a still tree (same fingerprint of `src` and `tests` before and after):

| Command | Result |
|---|---|
| `uv run pytest -q` (all of it, `pob` and the benchmark included; 15 to 20 min) | 5430 passed, 34 skipped |
| `uv run ruff check .` and `uv run ruff format --check .` | pass |
| `packaging\build.ps1 -Engine ...` (packaged app as a made-up player, with a check on PoB) | pass; no installer, Inno Setup isn't on this PC |

- Skipped: 32 take screenshots only when `POECOACH_SHOTS` or `POECOACH_OVERLAY_SHOTS` is set, 2 need the owner's own game files.
- Benchmark digest `06d6f8d061278a8f` (`456547312e3bb524` before S7 made the 3% limit the same both ways). It holds no `Sure` answers, so only unit tests cover those.
- One review of S7 (2026-12-24): five findings, all fixed, each with a test. The fixes had no second review.
- One review of S6 (2026-12-24): seven findings, all fixed, each with a test. The fixes had no second review.
- Before S6, two independent reviews (app and services; engine and verdicts). All confirmed findings are fixed. One suspicion is left, under "Known limits" (starting again while quitting).

### Speed

16 busy processes on 16 threads, 2026-12-23, screen drawn offscreen, before the last review fixes. The two panel rows are from one run, the rest from two:

| What | Median | p95 | Limit |
|---|---|---|---|
| Hotkey to painted panel | 4 ms | 42 ms | 100 ms |
| First open of the panel | 11 ms | 45 ms | 250 ms |
| Building the overlay's data | 0.3 ms | 0.7 ms | 15 ms |
| First answer for a ring | 48 to 55 ms | 89 to 153 ms | |
| The same while the later checks still run | 53 ms | 112 to 122 ms | at most 10 ms more |

The last row can't be called met or missed: the two runs differ by more than the limit.

## Waiting on the owner

1. **Try the overlay in the real game** (lists in the [build plan](design/overlay/build-plan.md), O0 and §9). The first question is whether the game ignores clicks on the panel. Trial copy: `C:\poe-trial\try-poe-coach-10.ps1` (with S7); with `-Fresh` it starts without data, which shows the setup.
2. **The testers:** send them the link to the [test version 0.1.1](https://github.com/tayjl/poe-coach/releases/tag/v0.1.1) (public, 2026-12-24, from `7218e00`, with S6) and [testers.md](testers.md). S6 was not tried in the game first.
3. Trial answers still open: Skills marks, tree smoothness, main skill pick, card speed, level 11 stage, "Real database unchanged".

## Not verified

In the real game:

- Setup with the game running: the overlay opening by itself, copies while it shows, and what an item in another language looks like.
- The buttons on a "Can't tell" card (S7) over the game, and whether the numbers in "Does the game show these?" match what the
  game's character panel really shows.
- The questions, rewards and buttons of S6 on the overlay; the town and hideout names come from the owner's own log.
- Clicks on the panel and through the strip, the card above the strip, the message in exclusive fullscreen, focus staying in the game, Esc.
- Cruel zone data (from web notes, not real logs; the towns of acts 5 and 6 are in the owner's log); whether the tree directions match what the game draws.
- Real weapon set 2, quiver and dual-wield saves (no fixtures); minions with a real limit.
- Mirrored and rune line wording, and charm descriptions, against the live client.
- Speed beside the running game.

On real machines:

- The installer on a player's PC. On GitHub's clean PC it installs, updates and removes the app (2026-12-23, `packaging/check_installer.ps1`). By hand is left: the clean PC checklist in [docs/packaging.md](packaging.md).
- SmartScreen with an unsigned installer (Defender on this PC finds nothing in the app folder); the engine download (5 MiB) on a clean or slow PC. A new PC's nearly empty certificate list was only imitated here. Credential Manager from the packaged app.
- Pasting a report into a real chat. That only the file is on the clipboard is tested.
- Mixed monitor scaling; the tray icon at 16 px.

With outside services:

- The MCP server in a real AI app, and any real AI model in the Ask tab.
- Whether the trade link opens without a login.

## Known limits

- A report leaves out party buffs, and says so: PoB then gives other numbers for the build in it.
- A gem called done has no level of its own: a skill gem gets the highest level the character can use, a support its first. The app doesn't check that there is a free socket.
- The passive order adds up what each route gives alone and on top of the ones before it. Jewel sockets count as nothing, and passives PoB can't weigh come last.
- Lines PoB reads but never counts ("Enemies you Curse have -8% to Chaos Resistance", "while you have a Bestial Minion") are named
  from a short list (`NEVER_TRUE` in `calc/worker/headless.lua`), made by hand for v0.26.0. Look again with a new PoB.
- "Only counts on ..." can still be said of a line the main skill can't use when PoB has no plain switch for it (charges, rage), when
  the line waits for two things, or beyond the four checks per item.
- Files whose names say nothing of their order ("Bossing", "Farming") get no "next stage" unless one starts at a later level.
- Mobalytics' endgame files all start at the same level, so the player has to move from Early Endgame to Endgame by hand; the app says so.
- `.build` files don't say where to find an item, which runes to use or why. Mobalytics' give no level or order for passives; the order the app shows is its own.
- Guide websites (Maxroll, Mobalytics) are not fetched. Use their `.build` export or a PoB code.
- The CLI "database is busy" message also covers other SQLite errors.
- Engine status checks that files exist but does not re-hash them.
- Without a PoB build, from the review of S3: the stats on the Character page also show when the player puts setup's gear step off, so resistances look too low; a late log and a guide that both lack Giant's Blood take an off hand that wasn't copied for empty; with only weapon set 2 copied, nobody asks for set 1.
- Setup asks for weapon set 1 only. Gear for set 2 is copied with "Copy your gear" or by clicking the slot.
- After a remake, the first new thing said (a gem, an empty slot, an attribute count) drops all that was said about the old character, so "keep" then brings back only its gear.
- A passive taken right after a restart, before the log names anyone, keeps the "some passives" note for good, although it is counted. With two characters of one class, a respec at that moment also puts a doubt on the other one.
- An update of a guide without a link that renames one stage leaves the old stage file there, and the guide then splits into single files.
- Without a PoB build: jewels aren't counted (the card says so), "Best stats" is off while passives are assumed, and so is "What would make this work?".
- Guides without a link are told apart by title only. A renamed one is added beside the old one, never in its place.
- A character that followed the guide selected in the game stays with the updated guide after an update, and no longer follows a later choice in the game.
- Starting the app again in the few seconds an older copy takes to quit opens no window. Start it once more.
