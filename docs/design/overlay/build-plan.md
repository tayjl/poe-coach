# Guide overlay: build plan, merged with the decision engine

Written 22 Dec 2026 against HEAD `847d355` **plus about 190 uncommitted files** from other builders. Line numbers were read today in
that tree; re-check them at the start of each step. Marks: **[C]** checked in code or by running, **[A]** assumed.
Paths are under `src/poecoach/` unless they start with `tests/` or `docs/`.
Design: `ui-spec.md` version 2 ("spec"). Engine plan: [decision-engine-plan.md](../decision-engine-plan.md), steps **E1 to E10** here. Overlay steps are **O0 to O7**.

**Before any repo step:** the current uncommitted work must have landed (tests green, committed by whoever owns it). Every step below
touches files that are modified now.

## 1. What exists, and what is missing

### Reused
| Need | Where [C] | Note |
|---|---|---|
| Stages, act and level picking | `guide/stages.py` `build_family`, `pick_stage` | Two faults, §3 |
| Current and next stage | `core/services.py:1204` `guide_position`, `:2567` `_current_family_stage` | Honours the pin |
| Stage pin | `core/services.py:830` `set_stage_pin`, `core/pairs.py:360` | Stored on the pair as a label (`:580` `_stored_pin` ignores a number); cleared when the guide changes. Used only by `Use this stage` (§2.1) |
| Any stage as the guide lists it | `core/models.py:1028` `StageView`, `core/services.py:1317` `_stage_view` | Gear targets, skills with supports, from-levels, number of passives: enough for looking |
| Worn gear against guide | `core/services.py:1227` `character_slots`, `guide/lines.py` `check_priorities`, `_guide_slot`, `_wears_unique` | An empty slot carries no guide data, so rows must start from the guide's slots |
| Skills | `core/skillspage.py` `SkillsPage`, `SkillRow`, `SkillChange` | Complete for the Skills view |
| Tree advice | `core/treepage.py:31` `TreeRun`, `:39` `TreePage` | No points, reference node or direction |
| Resist numbers | `core/models.py:838` `BuildStats.res`, `res_missing` | cap = `res + res_missing`; shown only when missing > 0 |
| Off-thread refresh | `core/services.py:2146` `refresh_page_data`, `ui/main_window.py:760` `request_page_refresh`, `:801` `page_data_changed` | One job at a time, runs only on a change |
| 1 s tick | `ui/app.py:592`, `:609` | The only standing timer; the overlay adds none |
| Hotkeys | `ui/app.py:50` `HotkeyHub`, `:88` `chord_to_win32`, `:512` `try_hotkey`; `ui/main_window.py:77` `check_hotkey` | The hub takes several ids. `try_hotkey` is card-only |
| Focus and display checks | `platform/win32.py:60` `foreground_exe`, `:82` `is_poe_foreground`, `:98` `is_exclusive_fullscreen` | |
| Card window | `ui/card.py:411-418` flags, `:337` `place_card`, `:368` `clamp_to_screen`, `:930` `_tick` (pointer check), `ui/app.py:262` `show_last` | Same no-focus recipe as the panel needs |
| Painting | `ui/character.py:265` `Stone`, `:291` `BlockHead`; `ui/widgets.py:40` `MarkLabel`, `:88` `ElidedLabel`; `ui/ornament.py:73` `dashed_path`, `:115` `paint_gouge`; `ui/skilllist.py:76` `Pip`; `ui/theme.py` | No new colour, font or dependency |

`ui/tree.py:179` `_RunRow` is a focusable button; the spec's Tree rows are not buttons. Take its painting, not the class.

### Missing
- One model for the panel (§2); tree points, reference and direction; a state per guide slot.
- The panel and strip windows (`ui/overlay.py` does not exist), a second hotkey, "which screen is the game on".
- A way to choose the game log: today the path is only a constructor argument (`core/services.py:648-660`). The spec's `Find it` needs one.
- A way to look at another stage, and a separate way to correct a wrong one (§2.1).

### Old overlay leftovers to replace, not build on
- `DEFAULT_SETTINGS` holds an earlier design: `overlay.enabled, visible, collapsed, locked, opacity 0.90, geometry, sections, card_mode,
  auto_hide, hotkey None` (`core/services.py:136` on) [C].
- `OverlayDigest` (`core/models.py:1092`) and `overlay_digest()` (`core/services.py:1349`) have **no caller outside tests** [C]. They give gear
  only, as finished sentences. O2 replaces them.

## 2. The panel's data: one model, `GuidePanel`

**Where:** new pure module `core/guidepanel.py` (no Qt, database or services import). `Services._refresh_page_data` calls it and stores the
result as `PageData.panel`. The UI reads `services.page_data().panel` and nothing else.
**Why there:** gear, skills, tree and stage then always belong to the same moment; the GUI thread never computes; nothing polls. That job already
runs on each change for the main window, so the panel adds a few dictionary walks to it.
**Schema:** no change. `PageData` is in memory only and never written as JSON [C], so `poecoach/4` stays (the engine plan brings `/5` at E5).
**Database:** no change. New settings are JSON rows in the existing `settings` table; the pin column exists.
**Words:** core sends kinds, names and numbers. The UI owns the strings in spec §9.

```python
@dataclass(frozen=True)
class GuidePanel:
    status: str                     # ok | no_guide | guide_missing | no_log | level_unknown | no_stage
    title: str | None = None        # GuideView.family rule
    author: str | None = None
    guide_file: str | None = None   # file name, for guide_missing
    stage: PanelStage | None = None         # the character's current stage, never the one being looked at
    stages: tuple[StageView, ...] = ()      # reused; the guide's stages in order, for looking (§2.1)
    first_level: int | None = None  # no_stage: where the guide starts
    level: int | None = None        # None = not known; last known when the game is closed
    numbers: str = "no_build"       # ready | loading | failed | no_build
    gear: tuple[GearRow, ...] = ()
    open_slots: tuple[OpenSlot, ...] = ()
    skills: SkillsPage | None = None        # reused as it is
    tree: TreePage | None = None            # reused, TreeRun extended below
    counts: PanelCounts = PanelCounts()
    steps: tuple[PanelStep, ...] = ()       # at most 3: first of gear, of skills, of tree
    finished: bool = False                  # every count is 0 and there is no next stage
    advice: tuple[PanelAdvice, ...] = ()    # at most 2
    last: LastItem | None = None            # None = nothing checked yet

class PanelStage:   ordinal: int; position: int; total: int; label: str; lvl_min: int; lvl_max: int
                    by_hand: bool; auto: str | None         # auto: the stage Automatic would pick, only when it differs
class PanelCounts:  gear: int | None; skills: int | None; tree: int | None  # None = can't compare: hide the number
class PanelStep:    view: str                 # gear | skills | tree
                    kind: str                 # get_unique | get_rare | improve | add_skill | add_support | swap_support | spend
                    name: str; where: str | None; points: int | None; target: str   # slot, skill name or node id
class GearRow:      slot: str; label: str; state: str   # worn | partial | get | later | unknown
                    unique: str | None; base: str | None; from_level: int | None
                    mods: tuple[ModMark, ...]; hit: int; total: int
                    worn_name: str | None; worn_source: str | None; worn_at: str | None
class ModMark:      text: str; state: str     # hit | missing | unknown
class OpenSlot:     slot: str; label: str; element: str; value: int; cap: int
class PanelAdvice:  kind: str                 # resist | item (item arrives in O6)
                    slot: str | None; label: str | None; element: str | None; value: int | None; cap: int | None
class LastItem:     name: str; current: bool  # False = "Earlier: <name>", no answer. O6 adds the Answer
# core/treepage.py: TreeRun gains
    points: int = 0; now: bool = False; ref: str | None = None; direction: str | None = None  # n ne e se s sw w nw
```

### Rules (each is an acceptance test in O2)
| Field | Source and rule |
|---|---|
| `status` | First match wins: no pair or no guide → `no_guide`; `PairState.pair.guide.state == "missing"` → `guide_missing`; `log_found()` false and level unknown → `no_log`; level unknown and no stage set by hand → `level_unknown` (`pick_stage` returns the first stage for an unknown level [C], which would be a guess); `no_stage()` → `no_stage` |
| `stages` | All **non-empty** stages, variants included, so the arrows can reach a variant that is never auto-picked; plus the current one if it is empty. Filled for every status that has a guide, also when `stage` is None |
| `stage` | From `_current_family_stage`. `position` is its place in `stages`, from 1. `by_hand`: the stored label matched a stage. `auto`: label of `pick_stage` without the pin, when that is another stage |
| `gear` | One row per slot the current stage names, in guide order. `later`: level below `from_level`. Unique: `worn` if `_wears_unique`, else `get`. Rare: `check_priorities` gives `worn` (all), `partial` (some or none) |
| `gear` unknown | Nothing known for the slot: with a build imported → `get`; without → `unknown` ("Copy item to check"). Worn item unidentified → `unknown` |
| `open_slots` | Slots no guide row covers, in the order Ring 2, Ring 1, Amulet, Belt, Gloves, Boots, Helmet, Body Armour. The largest resist gap goes to the first slot, the next gap to the next. No gap left → no row. Empty unless `numbers == "ready"` |
| `counts` | Gear: `get` + `partial`; None when no worn item is known. Skills: `SkillChange` with `stage is None`; None when `SkillsPage.missing`. Tree: `TreePage.left` if `next` has a run with `now`, 0 if none, None when `left is None` |
| `steps` | Built from the same lists as `counts`, so they cannot disagree. No build: names without a verb (spec §8) |
| `TreeRun.points` | Nodes of the run that `tree/graph.py:25` `costs_point` counts |
| `TreeRun.now` | `from_level` reached **and** the running total of points ≤ `left`. `left` unknown → False |
| `ref`, `direction` | Run 1: nearest taken notable or keystone, walking taken nodes back from the run's first node. Later runs: the previous run's target. Eight 45° sectors from layout `x`, `y` with y pointing down (`ui/treecanvas.py:234` draws them unflipped [C]). Ascendancy run, or no reference → both None and the row shows the name only |
| `numbers` | No build → `no_build`; `engine_status().state` not `ready` or `update_available`, or `build_stats_error()` set → `failed`; stats None → `loading`; else `ready`. Without the engine check, a PC with no Path of Building would say "Checking" for ever: nothing computes and no error is set [C `ui/character.py:1407`] |
| `last` | `last_card()` if it is still valid → `current=True`; else the newest `PageData.cards` row → `current=False`; else None |

Not in `GuidePanel`: whether the game is running and in front. That is a window fact, read by the UI from `win32` (§4).
Known sources for the no-guide state ("Found on this PC"): `list_guide_sources()` (`core/services.py:881`), as a `Job`, only when that state is shown.
**Dropped from the spec:** the state `Guide changed` / `Reload`. It cannot happen: the tick re-reads changed `.build` files by itself (`tick` →
`_apply_guides`), pasted codes never change, and `"changed"` is only set for saves (`core/pairs.py:189`) [C].

### 2.1 Looking at a stage, and setting one (owner, 22 Dec 2026)
**Looking** is view state in `ui/overlay.py`: the ordinal shown, or None for the current stage. The arrows change nothing else.
- It draws a `StageView` the panel already holds: no service call, job or write (a test checks that `ui/overlay*.py` never names `set_stage_pin`). Verdicts, card,
  foot, Progress, next steps and strip stay about the character now. The view lists the guide by name: no comparison, order words, counts or Advice (spec §3.7).
- **Back to the current stage:** `go back`; an arrow that lands on it; closing the panel by hotkey or button, so it always opens on now; a new pair or guide
  (`pair_gen`, or the ordinals and labels in `stages`, differ). It survives a tab change and the automatic hide on Alt+Tab, which the player did not ask for.
  Levelling up doesn't move the view; if the shown stage becomes the current one, looking has ended.
- No current stage (level unknown, no stage fits): the later arrow starts at the first stage, the earlier one is dim.
**Setting** is one control in the main app, built in O5: Progress page, Guide stone, button `Change stage` beside `Change guide`. Its menu is headed `Use this
stage` and lists `Automatic`, then the stages (spec §3.8). It is the only caller of `set_stage_pin`, so the only thing that changes which stage item checks use.
- Why there: Progress already names the stage, a wrong one is rare, and no stray click in the panel can then change a check. Each label is listed once: the pin is
  stored by label, and `pick_stage` takes the first match [C].
- It lasts until `Automatic`, another choice or a new guide. **Levelling past it never switches silently:** the sign stays, and Progress adds `Your level fits <stage>`.
- **Sign:** `Set by you` stands before the stage name on the panel, Progress, Character, Skills, Tree and **the card's footer**, so a Guide pick from a forgotten
  choice always shows it. The card gets `CardResult.hand_stage: str | None` (memory only, no schema change), shown instead of `Verdict.stage_label`, which can
  name another stage [C `verdict/decide.py:156`]. Loot's list is history and gets no sign.

## 3. Gaps the panel would expose
| # | Gap | Checked | Fix first? |
|---|---|---|---|
| 1 | Progress says "No guide chosen" when a stage fits but no worn item has guide mods to count. `ui/progress.py` `_show_guide`: `none = no_stage or (known and not total)`, and `guide_total` counts mods only | [C] by reading | **Yes, O1.** Panel and Progress would contradict each other. With `no_stage` false, "no guide" means `data.skills` is there and `data.skills.stage is None`. Not `skills.missing`: it also says `no_guide` when the stage merely lists no skills [C]. Otherwise show a dash |
| 2 | Nothing outside tests calls `set_stage_pin`, so a wrong automatic stage can't be corrected | [C] search | **O5**, `Use this stage`. The arrows never call it |
| 2a | **New.** After `set_stage_pin` the next `tick()` returns False (the live state is already stored and `_stats_landed` is not set), so no page refreshes | [C] by reading | **O5, with its first caller.** Set `_stats_landed = True`, as `confirm_playing` does |
| 2b | **New.** `verdict_basis` (`core/services.py:1723`) leaves out the stage, so "Show last card" can present a guide line judged for another stage | [C] by reading | **O5, same change.** Add the stored pin and `self._live.stage_id`. E5 has added the level by then; a stage that changes with the act alone stays uncovered until O5 |
| 3 | Acts 5 and 6 never pick INTERLUDE | [C] by a stage-picking check run (script not kept): act 5 level 54 → ACT 4; act 6 level 60 → ACT 4; no act, level 60 → INTERLUDE | **Yes, O1.** For act ≥ 5 an interlude stage counts as the exact act |
| 4 | Act 3, level 35, guide with ACT 1, ACT 2, Lvl 30-50 → ACT 2 | [C] same run; act 4 level 45 too | **Yes, O1.** With no exact act file, a level-range stage whose floor is reached and higher than the earlier act's floor wins |
| 5 | The card never names its item: no `item_name` or `item_base` in `ui/card.py` or `ui/app.py` | [C] search | **Not for the first try.** The panel's foot names it. Goes into the E6 card spec |
| 6 | **New.** A guide file that has gone missing also ends as "No guide chosen" | [A] from reading `_current_family` | O1, same line as gap 1: say the file is missing |

Zone codes for acts 5 and 6 (`G5_`, `G6_`) are marked unverified in `guide/data/zones.toml` [C]. If they are wrong the act stays unknown, and level
picking then finds INTERLUDE anyway.

## 4. Windows behaviour

### Decisions
- **Panel:** `Tool | FramelessWindowHint | WindowStaysOnTopHint | WindowDoesNotAcceptFocus` with `WA_ShowWithoutActivating`. Checked with Qt 6.12.1 on
  this PC, hidden windows only: the style has NOACTIVATE, TOPMOST and TOOLWINDOW, not TRANSPARENT [C]. Never call `setWindowFlags` after it is
  built (it hides the window). See-through is `setWindowOpacity(0.92)`, which adds LAYERED [C].
- **Strip and hint:** the same plus `WindowTransparentForInput`: TRANSPARENT and LAYERED are set [C].
- **Pop-ups** are child widgets inside the panel, never windows, `QMenu` or `QComboBox`: those take focus or grab the mouse.
- **Drag:** move the panel in `mouseMoveEvent`. Not `startSystemMove`, whose focus effects are not known.
- **Order:** the card must be above the panel. `present()` shows it last; when the panel opens while a card is visible, raise the card.
- **Hiding:** on the existing tick, only while the panel or strip is wanted. Hide when neither PoE2 nor poe-coach is in front; show again when the
  game is back. Only after the game has been in front since opening, so it can be tried on the desktop. An unreadable foreground changes nothing.
  Worst case it stays up to 1 s after Alt+Tab. No system event hook for this.
- **Game running or not:** remember the game's window handle when it is seen in front; `IsWindow(handle)` false or never seen → `last known`.
- **Screen:** `MonitorFromWindow(handle)`, matched to a `QScreen`. No handle → primary screen. Position is saved per screen (name, logical size,
  scaling) in `overlay.geometry`. On a screen or scaling change: clamp, or use the default if it is off-screen.
- **Borderless or windowed only:** exclusive fullscreen shows the spec's message instead of the panel.
- **Pop-up closing:** while one is open, a 100 ms timer reads `QCursor.pos()`; 1 s outside the panel closes it. The timer is stopped otherwise.
- **Pause:** pausing item checks does not switch off the overlay hotkey.

### Hotkey
- Published key lists [web, five sites, not checked in game]: `G` = Skills panel; `Ctrl` = the second skill set, with `Ctrl+Q W E R T` bound;
  `Ctrl+U` = atlas. **None lists `Ctrl+G`.** The danger is the bare `G`: `RegisterHotKey` takes the chord from normal key messages, but a game that
  reads raw input may still see `G` and open Skills.
- The app's own rules allow `Ctrl+G` (`check_hotkey` refuses only Ctrl+D, Ctrl+Alt+D, Ctrl+C, Ctrl+Alt+C, Esc and keys without a modifier) [C].
  Add: overlay, next-view and card hotkeys must all differ.
- Default `Ctrl+G` if the probe passes, else `F6` (F-keys may stand alone; no list names F6 [A]).
- Clash detection from the game's `Config.ini`: not built. The only fixture has no key section [C], and the owner's real file was not opened.
- If registration fails at start: one tray message, and the settings row says so. The tray entry still opens the panel.

### O0, the riskiest unknown first: does the game leave the panel's clicks alone?
Not losing focus is only half of it. A game that reads raw mouse input could still attack or walk when the player clicks the panel. If so, a
clickable panel is a real problem and we must know before building it.
**Build** (frontend): a throwaway probe script, not kept in the repo, about 120 lines, PySide6 from the repo's `.venv`, no poecoach import. A 360 × 640 panel at the
default place with three buttons, a wheel-scrolled list, a pop-up and a drag head; a strip; `Ctrl+G` and `F6` registered. It writes to the panel and a text
file beside itself: each click, wheel step, hotkey press, which program is in front (name only), and screen sizes from Qt and Windows. It has a quit button.
**Owner runs it** with `.venv/Scripts/python.exe <probe script>` (repo root), game in Windowed Fullscreen, in a hideout first:
1. Stand still. Click each button 10 times, left and right. Does the character walk, attack or turn? **Must be no.**
2. Hold a movement key and click a button. Does movement carry on, and does every key still work without clicking the game first? **Must be yes.**
3. Hold an attack with the mouse in the game, slide onto the panel, let go there. Does the attack stop? Any stuck button is a fail.
4. Turn the wheel over the panel. The list must scroll and the game must not zoom.
5. Press `Ctrl+G` ten times: does the Skills panel flicker or open, or the skill bar change? Then `F6` ten times: does anything happen?
6. Click where the strip is: the click must reach the game.
7. Alt+Tab out and back; open the inventory, map and passive tree: does the panel stay on top, and what does it cover?
8. Look for a drop in frame rate with the panel open against closed (the game's own F1 display).
9. If the game is ever started as administrator, repeat 1, 2 and 5 that way.
**If 1, 2 or 3 fails:** stop before O3 and return to the owner. Fallback to propose: panel click-through as well, `Next view` hotkey to change view, pop-ups in
the main window only. O1 and O2 stay valid either way.

## 5. Performance
Numbers are targets (judgement), not measurements. Judge them with every core busy and the game running, never on a quiet PC.
| What | Limit |
|---|---|
| Hotkey to painted panel, under load | p95 ≤ 100 ms; the first open after a start ≤ 250 ms |
| Building `GuidePanel` inside the page job, under load | p95 ≤ 15 ms |
| Panel closed, strip off | no timer, no paint, no foreground check beyond today's |
| Panel open, nothing changing | 0 repaints in 60 s; at most one foreground check per tick |
| Extra memory once built | ≤ 15 MB |

- The panel listens to `MainWindow.page_data_changed`. Hidden: it only marks itself dirty. Visible: it compares the new `GuidePanel` with the drawn one and
  updates only the parts that differ. Build it on first open, then keep it.
- Opening never starts the engine and never reads a file or the network.
- Tests count paints and timer starts (steady on a busy build machine). Timings go through `tests/perf_targets.py`; the under-load figures are taken by hand in O7
  with a CPU burner on all cores, and again by the owner in game.

## 6. Steps and the merged order
**State (2026-12-23): O1 to O6 are built. O0 and the owner's session of O7 need the real game** (§9 lists), so whether the game leaves
the panel's clicks alone is still unknown. O7's other half is done: §5's times under load are met (figures in `docs/STATUS.md`), and
every view was looked at for 1920 × 1080, 3440 × 1440 and 1280 × 720 at 100, 125 and 150%. Differences from the spec: no `from <stat>` reason line, the comparison's column heads are
`You wear` and `New`, and the strip is hidden when the guide file is missing or another character is being played.

Every repo step also runs `uv run ruff check . && uv run ruff format --check .` and `uv run pytest -q`.

### One order for both plans
| # | Step | Profile | Can run beside | Why here |
|---|---|---|---|---|
| 1 | **E1** stop the one-sided "Upgrade" | backend | O0, O1 | Wrong answers today |
| 1 | **O0** probe (throwaway, not kept), owner runs it | frontend, owner | anything | Decides whether O3 is built as drawn |
| 1 | **O1** right stage, right words | backend, then frontend | E1, E2 | Shares no file with E1 or E2 |
| 2 | **E2** make every swap legal | backend | O0, O1 | Needs E1 |
| 3 | **O2** the `GuidePanel` model | backend | E3, E4 | `services.py` is free between E2 and E5 |
| 3 | **E3** proof without people, then **E4** facts from PoB | backend | O2 | Tests, worker and `calc/compare.py` only |
| 4 | **O3** panel window with Next. **First try in game** | frontend | E5, E6's spec | UI files only |
| 4 | **E5** the new answer, schema `/5` | backend | O3, O4 | After O2, so `services.py` has one owner at a time |
| 4 | **E6 spec** card wording, now also naming the item (gap 5) | ui-designer | anything | Can start once E5's `Answer` shape is fixed. Keep the footer's stage text: O5 puts `Set by you` in it |
| 5 | **O4** Gear, Skills, Tree and pop-ups | frontend | E5, E6 | `ui/overlay*.py` only |
| 5 | **E6** the card | frontend | O4 | `ui/card.py`, `loot*.py`, `theme.py`; O4 must not edit `theme.py` |
| 6 | **O5** `Use this stage`, strip, settings, remaining states | backend, then frontend | none | Touches `services.py`, `app.py`, `main_window.py`, and `card.py` after E6 |
| 7 | **O6** the engine's answer in the panel | backend, then frontend | none | Needs E5, E6, O4 |
| 8 | **O7** under load, scaling, owner's full pass | frontend, owner | E7 | **Overlay ready for release** |
| 8 | **E7** certainty checks | backend | O7 | `services.py` is free again after O6 |
| 9 | **E8** best stats, **E9** what would make it work | as in the engine plan | one at a time | E8 later improves `open_slots` |
| 10 | **E10** blind labels | later | | Not before E1 to E7 have shipped |

Rule for shared files: one step at a time in `core/services.py` (E1, E2, O2, E5, O5, O6, E7, E8, E9) and in `ui/app.py` (O3, O5, O6).

### O1. Right stage, right words
- Files: `guide/stages.py` `pick_stage`, `tests/guide/test_stages.py` (backend); `ui/progress.py` `_show_guide`, `tests/ui/test_progress.py` (frontend).
- Accept: act 5 level 54 and act 6 level 60 → INTERLUDE; without an interlude file they still give the latest act; act 3 level 35 and act 4 level 45 → Lvl
  30-50; act 2 level 20 → ACT 2; endgame is still never picked while an act is known. Progress says "No guide chosen" only with no guide; a missing file says so.
- Verify: `uv run pytest -q tests/guide/test_stages.py tests/ui/test_progress.py`

### O2. The `GuidePanel` model
- Files: new `core/guidepanel.py`; `core/treepage.py` (`TreeRun` fields); `core/services.py` (`PageData.panel`, `_refresh_page_data`);
  remove `overlay_digest`, `_digest_now`, `_digest_next` and `OverlayDigest`, moving tests that still mean something; tests
  `tests/core/test_guidepanel.py`, `test_treepage.py`, `test_page_data.py`.
- The settings defaults go in here, so O3 never opens `services.py` while E5 has it: `overlay.hotkey` = the probe's winner, `overlay.opacity` =
  `"solid"`, `overlay.geometry`. Delete the old overlay keys nothing reads and update `tests/core/test_surfaces_services.py:400-406`, which checks them [C].
- Today `_refresh_page_data` returns early without a pair; it must publish a panel with `no_guide` instead.
- Accept: one test per row of §2's rules; every `status` from a trimmed fixture; an unknown value is None, never 0; counts equal what the lists hold; `stages`,
  `by_hand` and `auto` as in §2, with and without a stored pin; a pair switch during the job publishes nothing of the old pair; `core/guidepanel.py` imports no Qt.
- Verify: `uv run pytest -q tests/core`

### O3. The panel in the game, with Next (first try)
- Files: new `ui/overlay.py` (window, head, stage row, foot, Next); `ui/app.py` (second hotkey id, wiring, hide rule on the tick); `platform/win32.py` (window
  handle, monitor, `IsWindow`); `ui/tray.py`, `ui/strip.py` (menu entry); `docs/design/architecture.md` Phase 6
  ("click-through" now means the strip only); `tests/ui/test_overlay.py`.
- Scope: Next with guide steps, resistance advice, arrows that only look with `go back` (§2.1, Next as in spec §3.7), foot with the item's **name only** (the old answer words are being replaced, so
  they are not shown). Tabs and the more-line arrive with O4. States: no guide, level unknown, no stage, numbers loading or failed, no build.
  `Try again` uses the Character page's own forced recompute (`ui/character.py:1405`).
- Accept: the window never becomes active on show, click, drag or hide; toggling works 50 times; `go back` and dim arrows as in spec §3.
  **Looking:** with a fake service, any number of arrow clicks makes no service call and no write, and `last_card()`, `page_data()` and the foot are unchanged; no
  Advice and no `Get`, `Add` or `Do now` on screen; each way back in §2.1 works; open again → current stage; Alt+Tab and back → still looking.
  Hidden panel paints nothing; hides and returns with the game; card stays above; sizes of spec §6 at 100, 125 and 150%.
- Verify: `uv run pytest -q tests/ui/test_overlay.py tests/ui/test_app.py tests/ui/test_tray.py tests/ui/test_strip.py`, then the owner plays with it.

### O4. Gear, Skills, Tree and pop-ups
- Files: `ui/overlay.py`, new `ui/overlay_views.py`, `tests/ui/test_overlay_views.py`, `tests/ui/test_shots.py`.
- `mock-2.html` is out of date for the stage arrows: build from spec §3.7; the differences are listed in spec §17.
- Accept: spec §3.2 to §3.4, §3.6 and §3.7 except the checked-item comparison (O6); while looking, no state mark, count, `Get` or Advice in any view; tab numbers and the more-line come from `counts`, None hides the number; 10 slots fit
  without scrolling in Normal at 1080p; wheel scrolling with a gouge when they don't; one pop-up at a time; it closes on each cause in the spec, including 1 s with
  the pointer away; its timer is off when closed; no row moves; §7 below holds; every state has a shape and a word or number.
- Verify: `uv run pytest -q tests/ui/test_overlay_views.py tests/ui/test_overlay.py tests/ui/test_shots.py`

### O5. `Use this stage`, strip, settings and the remaining states
**First, as its own commit: `Use this stage` (§2.1, spec §3.8).**
- Backend: `core/services.py`: `set_stage_pin(label | None, *, pair_gen)` refuses an old `pair_gen` as `set_quest` does, and sets `_stats_landed`; `verdict_basis`
  gains the pin and stage id; `evaluate_item_text` fills `CardResult.hand_stage`; `_refresh_page_data` drops a result whose stage changed while it ran.
- Frontend: `ui/progress.py` (button, menu, sign, `Your level fits`; emits `data_stale` and a new `stage_set`), `ui/app.py` (`stage_set` → `drop_cards`, like
  `old_gear_cleared` at `:565`), one shared helper for the sign in `ui/widgets.py`, used by `card.py`, `character.py`, `skills.py`, `tree.py`, `overlay.py`.
- Accept: after a choice and after `Automatic`, the next `tick()` is True, every page and the panel show the new stage, an open card closes, `last_card()` is None and a
  running check is not shown as current. A menu left open over a pair switch writes nothing. Level past the choice: kept, signed, `Your level fits <stage>` shown.
  A later-stage unique leads as Guide pick **only with `Set by you` on the card**, also with a long stage name and a main skill in the footer. A new guide clears it.
- Verify: `uv run pytest -q tests/core/test_page_data.py tests/core/test_services.py tests/ui/test_progress.py tests/ui/test_card.py tests/ui/test_app.py`. **Then the rest:**
- Backend: `core/services.py` `set_client_log(path)` with setting `log.path`, applied without a restart; defaults `overlay.strip` False, `overlay.view_hotkey`
  None, `overlay.text` `"auto"`, `overlay.hint_shown` False; tests in `tests/core/test_services.py`.
- Frontend: `ui/overlay.py` (strip, one-time hint), `ui/main_window.py` (Overlay settings group using the card's hotkey capture control, clash rule), `ui/app.py`.
- Accept: strip off by default, always input-transparent, redrawn only when its two lines change, hidden while the panel is open; hint once per install; a taken
  hotkey is reported and the old one kept; `Reset position`; exclusive-fullscreen message at most once a minute; guide missing, no log with `Find it`, and `Use` on
  a found guide all work without leaving a dead button. `Use` without a saved pair opens the main window's picker.
- Verify: `uv run pytest -q tests/core/test_services.py tests/ui/test_overlay.py tests/ui/test_settings.py tests/ui/test_main_window.py`

### O6. The decision engine's answer in the panel
- Backend: `core/guidepanel.py`, `core/services.py`. `LastItem.answer: Answer | None` (E5's type, passed through, never recomputed). `PanelAdvice(kind="item")` only
  when the answer is Better, PoB-checked, current and the item is not worn; it goes above the resistance row. On the matching `GearRow`:
  `compare: tuple[ModCompare, ...]` = `text, worn, new, worn_hit, new_hit`; `worn` and `new` are the rolled value as text, `"none"` when the item lacks the
  mod, None when it can't be read.
- Frontend: `ui/overlay.py`, `ui/overlay_views.py`: answer in the foot, Advice row, comparison pop-up with the answer first.
- Accept: panel, card and Loot show the same answer, certainty and number for one item; Guide pick, Not yet and Can't tell each render; numbers loading, failed or
  no build never shows an answer as current; a stage set by hand, a new worn item or level drops the old answer;
  while looking at another stage no answer appears outside the foot.
- Verify: `uv run pytest -q tests/core/test_guidepanel.py tests/ui/test_overlay.py tests/ui/test_overlay_views.py`

### O7. Under load and on other screens
- Take §5's figures under load; 1920 × 1080 at 100, 125, 150% and 3440 × 1440; someone looks at every picture, including 300 × 446, which the mock never drew.
- The owner plays a full session with a real guide (§9 list). Faults go back as small fixes with a test each.

### The first version to try in game
**After O3: fourth in the order, once E1, E2, O1 and O2 are in and the probe has passed.** The owner presses the hotkey in game and sees the next step for gear,
skills and tree, resistance advice and arrows to look at other stages. A wrong stage can be corrected from O5 on. The probe itself comes earlier, but it tests Windows behaviour and shows no guide.
O1 and O2 block it (wrong stage in acts 5 and 6; no data for the panel). Gap 5 does not.

## 7. Pop-up edges in Qt
In the mock a pop-up is inset 8 px left and right and ends wherever its text ends (`mock-2.html:184`), so slivers of the rows behind show at the sides and a
cut-off row can show below or above it.
- Put the box in an opaque full-width layer, a child of the body painted `PIT`. The box keeps its 8 px inset and 2 px `IRON` edge.
- The layer starts at the edge of the row that was clicked and grows to the next row or stone boundary past the box. If the body ends first, it stops there.
  So a row is either whole or fully covered.
- No translucent background anywhere in the panel; the only transparency is the whole-window 92%.
- A click on the layer beside the box counts as "any other click" and closes it.
- Test: render each pop-up at all three sizes and at 100, 125 and 150%. Every pixel of the layer outside the box is `PIT`, and no row is partly covered.

## 8. Left for later
- **Own tips, then shareable guide files:** no field, table or setting now. The anchors tips need already exist as `PanelStage` label, `GearRow.slot`, skill name
  and node id. With no tip the spec draws nothing, so nothing is reserved on screen.
- Showing the guide author's own slot note from `.build` (`ingest/buildfile.py:23` keeps `additional_text`) belongs with tips.
- Controller button; guide website; reading game key binds; a system event for instant hiding; a tree map; more than one hotkey page.
- Leave alone: `VerdictCard` layout and timing, the main window's tabs, `core/next_steps.py` (the main window still uses its `−12%` form), theme, pricing.

## 9. Risks, owner tests, questions
| Risk | Answer |
|---|---|
| The game reacts to clicks on the panel | O0 decides before any window code is written; fallback in §4 |
| `Ctrl+G` also opens the Skills panel | O0 test 5; `F6` instead |
| A global hotkey is taken from every program while poe-coach runs; `Ctrl+G` is "go to" or "find next" in some | Changeable in settings. `F6` has less of this. Look again after the first public testers |
| The tree is drawn the other way up in the game than in the layout | Owner checks one direction in O3. If it differs it is one sign to change |
| `services.py` (3,778 lines) is wanted by nine steps | One at a time, in the order above; new logic goes in `core/guidepanel.py` |
| A wrong stage makes every row and every guide line on the card wrong | O1, then `Use this stage` in O5. Until O5 it can be looked past, not corrected |
| A stage set by hand is forgotten | `Set by you` on every page and card, and `Your level fits <stage>` on Progress (§2.1). It is never cleared silently |
| Tray icon, fullscreen or administrator set-ups behave differently on other PCs | O0 test 9; the rest needs outside testers and stays unproven until then |

**Only the owner can test:** the O0 list; zone names in acts 5 and 6; whether the keep-out areas in spec §6 match the real interface; whether the game's tree search
finds a node by the name shown; whether the directions help; frame rate with the panel open; readability at playing distance.

**Decided by the owner (22 Dec 2026):** "agreed, looking ahead should only be looking". The arrows change only what the panel shows; "better or worse?" is always about
the character now; a wrong automatic stage is corrected with the separate `Use this stage` (§2.1). No open question.
