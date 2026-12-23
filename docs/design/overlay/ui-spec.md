# Guide overlay: UI spec (version 2)

Mock: `mock-2.html` in this folder (all data in it is made up). Research: [08-guide-overlays.md](../../research/08-guide-overlays.md).
Scope: screens, layout, interaction, wording; data and API shapes are listed for the architect, not designed. Audience: a first-time player who has never seen poe-coach. Priority one stays visual simplicity.
Version 2 keeps version 1's look, which the owner approved: same style, colours, type, panel frame, four tabs and source marks. It changes only what the review found; every visible difference is in §16.
The decision engine ("better or worse?") is the core feature and the overlay is the quickest way to reach it: the card stays on top, the foot brings the last card back, and Advice carries its checked verdict into the guide (§3.1, §3.2).
**Rendered** in headless Chrome: measurements in §14; screenshots are not kept in the repo. The pictures of this revision have not been looked at.

## 1. What changes and why
- New top-most **guide panel**, opened and closed with one hotkey, so a one-monitor player follows the guide without alt-tabbing.
- New optional **strip** (off by default): the next one or two steps, always visible, always click-through.
- The existing item card (`ui/card.py`, `VerdictCard`) sits above the panel, unchanged but for `Set by you` in its footer (§3.8).
- Small additions to the main window: an Overlay settings group, one tray/strip menu entry, and `Change stage` on Progress (§3.8).
### Views chosen: four, in one fixed-size panel
| View | Answers | Why it is its own view |
|---|---|---|
| **Next** (opens here) | What do I do now? | The glance: one dominant step, at most two more, then two advice rows. Each row jumps to its view. |
| **Gear** | Guide's gear for this stage against what I wear | One row per slot is the only way to compare 10 slots without prose. |
| **Skills** | Skills and supports | Pips with a count in words per skill, changes on top. |
| **Tree** | Next passive points | Ordered list: node name, points, direction from a named node. No map; the game's own tree search finds a name. |

Rejected: a fifth "Advice" view, a quests view, a settings view, a history view, one long scrolling page (research: scrolling and section toggling is the main complaint about Mobalytics pages). Tab names match the main window's tabs.

## 2. Three sources, always told apart (never by colour alone)
| Source | Mark (painted) | Word | Extra cue | Meaning |
|---|---|---|---|---|
| Guide | star | `Guide` | solid stone | From the `.build` file or PoB code |
| Advice | hollow diamond | `Advice` | 2 px dashed `IRON` left edge | Rules over Path of Building numbers. Never AI |
| Tip | speech bubble (outline, `BONE_2`, no box until hover) | `Tip` | opens on demand only | A person wrote it |
- Every stone head reads `<mark> <Source> <what>`, e.g. `★ Guide do now`, `◇ Advice from your numbers, not the guide`. The star already means "Guide pick" on the card (`WORDS`).
- **Answer words** (card, panel, strip, states): `Better`, `Worse`, `Trade-off`, `About the same`, `Not yet`, `Can't tell`; each but the last is marked `Sure` or `Likely` (`Better · Likely`; Better is normally Likely). A unique the guide wants now leads as `Guide pick`. No Path of Building numbers = `Can't tell`. The words replace `Upgrade` and the like.
- State marks: check `done` (`GOOD`), hollow ring `to do` (`WARN`), half ring `partly` (`WARN`), dashed ring `later` (`BONE_2` + a `Lv N` chip), question mark `not checked` (`BONE_2`). Each has a word or number beside it.
- **Numbers, one form each, everywhere.** A resistance is `value / cap%` (`63 / 75%`), never a bare minus number: `−12%` could be read as a resistance of minus twelve. A gain carries its sign and unit (`+6% DPS`). A match is `2 of 3`.
- The `?` button in the head opens a four-line key (strings in §9) in every view. The only other legend is the Skills key.
- Paint marks as paths, as `tree._Mark`, `skilllist.Pip` and `ornament` do. The bubble and diamond are not confirmed as Vollkorn glyphs.

## 3. Panel anatomy (Normal mode, 360 × 640 logical px)
Top to bottom. Heights are fixed; only the body's content changes between views, so nothing shifts.
1. **Head**, 40: star, guide name (`Role.HEADING`), `by <author>` (`Role.SMALL`, `BONE_2`, elides first; dropped in Compact), then three 28 px buttons: `?`, flip side, close. The head is the drag handle.
2. **Stage row**, 44, `BLOCK_HI`: earlier-stage arrow, stage label (`Role.VALUE`) over `Stage 2 of 5 · Lv 33–51` (Compact: `2 of 5 · Lv 33–51`), optional tip button, later-stage arrow, the player's level (`Role.FIGURE`) over `your level`. An arrow is dim and disabled at the first or last stage. The arrows only change what is shown (§3.7). A stage set by hand (§3.8) reads `Set by you · Stage 3 of 5` (Compact: `Set by you · 3 of 5`).
3. **Tabs**, 36: `Next`, `Gear 3`, `Skills 2`, `Tree 2`. The number is how many things that view asks for now; `0` is drawn dim, not hidden. Selected: `BONE` text, `BLOCK` ground, 2 px `EMBER` seam. Tabs are sized by content, with 6 px side padding (Compact 3). Every number comes from one count in core, the same one Next uses.
4. **Body**: what is left (470 in the mock), `BLOCK` stones on `PIT` joints of 4 px.
5. **Foot**, 30: `Last item <name> <answer>` (click shows the card again), and the hotkey as a key cap. While the engine is loading or has failed an old answer reads `Earlier: <name> <answer>`, not green. With no build it reads `Can't tell`. Nothing checked yet: `No item checked yet`, disabled.
- Looking: away from the current stage the sub-line reads `Just looking · Stage 3 of 5` (Compact: `Just looking · 3 of 5`) and the level box becomes a bordered button, level over `↶ go back` (tooltip `Back to your stage`). Same place and size, so nothing moves; the stage's tip button is not drawn meanwhile. (Version 1 put `Follow my level` in the tip button's place, where the words do not fit.)
- Edge: 2 px `IRON`, plus a 1 px `PIT` line outside it so the edge shows on dark, mid and bright scenes. Square corners, no shadow, no grain, no animation.
- Row text, as the approved mock draws it: line 1 is 14 px semibold `BONE`, line 2 and the stage sub-line `Role.BODY` `BONE_2` (one size up from `Role.SMALL`). (Version 1's text said `Role.VALUE` for line 1 but its picture drew 14 px; version 2 follows the picture.)
### 3.1 Next
- Stone `★ Guide do now`: **at most 3 rows, the first thing to do in each view** (gear, skills, tree), in the guide's order. Left: the numbers `1`, `2`, `3`, as on the strip. No chips.
- Row 1 is the step: 64 high (Compact 56, Large 74), `BLOCK_HI` ground, action and number in `Role.FIGURE` (20 px). `Get Widowhail` / `Bow · unique`.
- Rows 2 and 3: 44 high. `Add Martial Tempo` / `support for Lightning Arrow`; `2 points to spend` / `next: Heavy Ammunition`.
- Under them one quiet line, `3 more: Gear 2 · Skills 1`, each name a 28 px link to that tab. The count is the tab badge less the one row shown; tree points are all in row 3. No line when nothing is left.
- A row whose step has a tip shows the tip button (§3.5).
- Stone `◇ Advice from your numbers, not the guide`: at most 2 rows, 44 high: number left (`Role.VALUE`, 74 wide), **the action**, then why.
- Resistance under cap: `63 / 75%` (`BAD`) · `Ring 2: add fire resistance` · `the guide leaves it open`.
- A checked item that beats the worn one: `+6% DPS` (`GOOD`) · `Wear Dire Grip` · `Gloves · Better · Likely`. Only a PoB-checked `Better` becomes an Advice row. Guide mod counts live in the Gloves comparison only.
- Click: a guide row opens its view; an advice row opens Gear with that slot's popover open. Rows never expand in place.

Gone from Next since version 1, why, and where it lives now:
- `now` and `rare` chips: the head already says `do now`. Nowhere (also gone from Skills `change now` and Tree row 1).
- The `Gloves: 1 of 3 mods` guide row: two gloves stories on one screen, neither saying whether the checked pair meets the guide. Now one Advice row, with the detail in the Gear popover (§3.2).
- The stone `Guide coming · Act 4`: not something to do now. Gear, Skills and Tree show later steps with a `Lv N` chip.
- The four resistance cells: fire was shown twice and three cells said "fine" or "unknown". The one resistance that needs action is an Advice row.
- A fourth guide row: step 1 must dominate. The view's tab count carries it.
### 3.2 Gear
- Stone `★ Guide gear for this stage · what you wear`: one row per slot the guide names, 36 high: state mark, slot label (62 wide, `BONE_2`), target (unique name in `R_UNIQUE`, or `Rare` muted in `BONE_2`, since it repeats), status at right.
- Status words: `Get` · `2 of 3 mods` · `3 of 3 mods` · `Copy item to check` · `No set stats` (mark `–`, `BONE_2`: the guide names a base at most; the row shows that base) · chip `Lv 52`. A row with a tip has the tip button before the status.
- The tab number counts `Get` and partly matched slots; unchecked and later slots are not counted.
- Below, its own stone with the dashed left edge, `◇ Advice slots the guide leaves open`: one row per uncovered slot: slot, the stat that would help most, the number (`Ring 2 · Fire resistance · 63 / 75%`).
- Click a row: a popover (§3.6), head `<Slot> · the guide wants`, then one of:
  - the guide's mods as a checklist (the first three are counted; the rest follow small under `Also in the guide`), and `You wear <name> · Captured 2 h ago` (`Captured` / `From PoB` reused);
  - a unique: its name with `unique bow`, or `from Lv 52`, and what is worn;
  - not checked: the mods with question marks and `Copy item to check: hover it in game, Ctrl+C`;
  - **the last checked item is for this slot** (the one gloves story), head `<Slot> · <name>`. **Answer first:** `▲ Better · Likely`, then `+6% DPS` and `from attack speed`. Then columns `You wear <name>` and `New <name>`, one row per guide mod with its mark and value (`+24` / `+62`, `none` / `+9%`), so the mod that explains the gain is visible; a line `Guide mods  1 of 3  2 of 3`; the source. Answer, number and reason are the card's own, never recomputed here.
- `ItemTip` is not reused here: it is too wide and the game's own tooltip already shows the item.
### 3.3 Skills
- Stone `★ Guide change now`: one row per `SkillChange`, 44 high. Plus sign = add, up arrow = swap. No chip. The Lightning Arrow row in the list below has no tip button. `Add Martial Tempo` / `to Lightning Arrow`; `Scattershot II` / `replaces Scattershot I on Lightning Rod`.
- Stone `★ Guide skills and supports`: skill name, support pips, then **the count in words**, right-aligned in a 78 px column so the pips line up: `1 to add` (`WARN`), `1 to swap` (`WARN`), `1 not in guide` (`BONE_2`), nothing when every support is in use, chip `Lv 52` for a skill that comes later.
- Pips are 14 px (version 1: 10 to 12): full = in use, hollow `WARN` = add, dashed `IRON` = later, square = not in the guide.
- One-line key at the foot of the stone: `In use` `Add` `Later` `Not in guide`.
- Click a skill row or a change row: popover `<Skill> · supports`, each support by name with its mark and, where it applies, `add` · `replaces Scattershot I` · `Lv 52` · `not in the guide`; then `Your gems · From PoB, 2 h ago`.
### 3.4 Tree
- Two figures: `46 points used` · `2 to spend` (`Role.FIGURE`). Unknown shows `?` with the reason (§8).
- Up to 3 numbered rows (reuse `tree._RunRow`): the number's octagon (solid `WARN` when it can be taken now, dashed `IRON` when not), name over direction, and at right points over `now` or `Lv N`.
- Direction is from a named node: the last taken notable for step 1, the step before for the others (`up and right of Deadly Draw`, `right of Heavy Ammunition`, `below Feathered Fletching`). Eight directions, §9.
- One hint under the list: `Search a name in the game's passive tree.`
- No map. The rows are not buttons and have no hover. The space below stays empty.
### 3.5 Written tips (attach point only; no editor, no website)
- A tip attaches to a stage, an item slot, a skill or a tree step. With no tip there is no button and no reserved space.
- With a tip: one **28 px** speech-bubble button, quiet until hover, a real button of its own, on the stage row, the Gear rows, the change rows and Tree rows, **and the same step's row on Next**. On the strip it is a 12 px mark, not a button. The author is the guide's author unless someone else wrote it.
- **Rule: no order without its tip mark.** The app cannot read a tip, so it cannot tell a hint from a warning, and it must not try. What it can do is never show `Get X` without the mark that a person wrote something about X. What holds a step back is the guide's own data (`from_level`, stage), never a tip.
- Click: a popover (§3.6). Head `Tip · written by <author>`, the text (up to 280 characters, wraps), then one source line: `Written by a person. poe-coach has not checked it.`
- Several tips on one anchor: the popover shows the first and `1 of 3` with next/previous arrows.
- The same slot can show the guide author's own note from the file where the format has one (research: `.build` `additional_text`, PoB Notes). Source line then reads `From the guide file.`
- The mock's three example tips were rewritten so none argues with a visible order.
### 3.6 Popovers (key, tips, rows): one rule set
- Closed whenever the panel opens and whenever the view or the shown stage changes. At most one open per panel.
- It lies over the rows; no row moves or resizes. Width: the body less 8 px each side.
- Place: under its row; above it when there is no room below; at the bottom of the body when neither fits (the mock's Gloves comparison fits under its row at all three sizes; its head names the slot either way). The key and the stage tip open at the top of the body, in every view.
- Closes on: its own control again, any other click in the panel, a view change, the hotkey.
- A click outside the panel belongs to the game and the panel never sees it (§7). So it also closes when the pointer has been outside the panel for a short time (proposed 1 s; reuse the card's pointer check, as `MOUSE_AWAY_MS` does, only while a popover is open). The mock closes on any click on the page, which the app cannot do. To confirm in Qt.
### 3.7 Looking at another stage (owner: only looking)
The arrows change the stage row and the body, nothing else: not item checks, the card, the foot, Progress, the strip or anything saved. The body then lists what the guide has for that stage, by name. **No order words (`Get`, `Add`, `Do now`), no state marks, no counts, no Advice**, so nothing reads as a job for today. Every Guide head reads `★ Guide not for now`, for earlier and later stages alike.
| View | While looking |
|---|---|
| Stage row | Stage label over `Just looking · Stage 3 of 5`; level box is `go back` |
| Tabs | No numbers (the names stay) |
| Next | Up to 3 plain rows, 44 high, not numbered: first gear piece, first skill, passives: `Widowhail` / `Bow · unique`; `Lightning Arrow` / `3 supports`; `58 passives` / `in this stage`. No raised step 1, no more-line, **no Advice stone** |
| Gear | One row per piece the guide lists: slot, name (or `Rare`), then `unique`, `3 mods` or chip `Lv 52`. **No status**: nothing is compared with what you wear. No Advice stone. Popover: head `<Slot> · guide for <stage>`, the mods as a plain list |
| Skills | No `change now` stone. Skill name and `3 supports` (or chip `Lv 52`), no pips and no key. Popover: the supports by name |
| Tree | `58 passives in this stage`, then `Steps are worked out for the stage you are at.` No points to spend, no rows |
- The foot stays: the last item was checked for the character now.
- **Back to your stage:** `go back`; an arrow that reaches it; closing the panel, so it always opens on now; choosing another character or guide. Changing tab keeps the look, and so does the automatic hide on Alt+Tab. Levelling up does not move the view.
### 3.8 `Use this stage`: correcting a wrong stage (main app, Progress)
- Not in the panel: it is rarely needed, and there a stray click could change item checks. Progress already names the stage beside `Change guide`.
- Button `Change stage` right of `Change guide`, same style; hidden without a guide. It opens a menu headed `Use this stage`: `Automatic`, then each stage, `Act 4 · Lv 52–64`. A tick marks the present choice. One click sets it; item checks and every page follow at once and an open card closes.
- **Sign while it is on:** `Set by you · Act 4` wherever the current stage is named: panel, Progress, Character, Skills, Tree, and the card's footer. The words come first, so a long stage name is cut, not the sign.
- It stays until `Automatic`, another choice or a new guide, also when the character levels past it. Whenever Automatic would pick another stage, Progress adds one line under the Guide head, `Your level fits Act 5` (`WARN`).

## 4. The strip (off by default)
- Size: panel width × 54. One stone, same edge as the panel. Star, up to two numbered lines, hotkey key cap.
- Line 1 `Role.VALUE` in `BONE`; line 2 `Role.BODY` in `BONE_2`. Each elides to one line: `Get Widowhail · Bow`. A step with a tip ends with a 12 px bubble (§3.5).
- It sits exactly where the panel's head will be. Opening the panel hides the strip; closing shows it again. Always click-through. Redrawn only when its two lines change.
- States: nothing to do `✓ Done for Lv 33–51` / `Next stage at Lv 52`; level unknown `? Level unknown`; no guide: hidden.
- One-time hint, shown once per install the first time the game is in front, 8 s, then never again: `Guide overlay` / `Press Ctrl+G to open or close`. Same strip shape, no motion.

## 5. Card and panel together
- Z-order: card above panel above strip. The card stays near the cursor as today.
- If the card would cover more than half the panel's width, place it on the cursor's other side. Otherwise leave it. The panel never moves or resizes for the card.
- Esc closes the card only (existing `card.esc_closes`). The panel does not use Esc (§7).
- The panel's foot shows the last card (`last_card_name`, `last_card_kind`); clicking it is the existing "show last card".

## 6. Placement, size, opacity
| Mode | When (Qt logical pixels) | Panel | Rows (plain / two-line / step 1) | Type |
|---|---|---|---|---|
| Compact | logical width < 1600 | 300 × min(536, 62% of height) | 30 / 38 / 56 | `ROLES` sizes, unchanged |
| Normal | otherwise | 360 × min(640, 62% of height) | 36 / 44 / 64 | `ROLES` sizes |
| Large | logical height ≥ 1300 | 420 × 740 | 40 / 50 / 74 | `ROLES` × 1.15 |
- 1920 × 1080: Normal at 100%, Compact 300 × 536 at 125%, Compact 300 × 446 at 150%. 2560 × 1440 and 3440 × 1440: Large at 100%, Normal 360 × 640 at 125%, Normal 360 × 595 at 150%. Full table in the mock, section 5.
- Type never goes below the `ROLES` sizes (12.5 px smallest). Compact saves room with shorter rows and elision.
- When a view is taller than the body (300 × 446, or many slots), the body scrolls with the mouse wheel. No scrollbar is drawn; a gouge at the bottom edge means more below. Normal mode at 1080p must not need scrolling for 10 slots.
- Setting `Text size`: `Auto` (table above), `Normal`, `Large`.
### Place
- Default: left edge, 16 px in, top at 14% of the screen height, on the screen the game window is on.
- Flip button moves it to the same height on the other edge. Drag by the head to anywhere; clamped 8 px inside the screen.
- Remembered per screen (name + logical size + scaling), saved when a drag ends or the side flips. If the saved place is off-screen, use the default. Settings has `Reset position`.
- Default and reset never land on these (ASSUMED game interface, to check against the real game): bottom 24% of the screen (globes, flasks, skill bar); top-right 22% × 30% (map, quest list); top-left 30% × 12% (buffs); the middle 44% of the width (the character and the fight). Ultrawide docks to the real screen edge.
### Opacity (decided, §15)
- `Solid` (100%) by default. One other choice, `See-through` (92%). Nothing lower.
- Against a pure white scene at 92%, by arithmetic from the tokens (not measured on a render): every text pair stays ≥ 4.5:1. Lowest: disabled tab text `IRON` on `PIT` 4.51, then `R_UNIQUE` on `BLOCK_HI` 5.27. At 85% those two fall to 4.13 and 4.48; at 80% `BAD` on `BLOCK_HI` fails too (4.08). (Version 1's spec gave other figures; these replace them.)
- Whole-window opacity only. No blur, no per-pixel alpha, no screen capture.

## 7. Mouse, keyboard, controller (decided, §15)
- The panel takes clicks inside its own rectangle only. Clicks anywhere else reach the game as normal.
- It never takes keyboard focus and never becomes the active window, so the game keeps every key. Clicking a tab, row or tip button must not pull focus from the game.
- The strip and the one-time hint are always click-through.
- Open and close: the hotkey (proposed default `Ctrl+G`, changeable), or the close button. No Esc: registering Esc would take it away from the game while the panel is open.
- Optional second hotkey `Next view` (unset by default) cycles Next, Gear, Skills, Tree for keyboard-only use. Popovers need the mouse in the overlay; all of it is also in the main window, which is fully keyboard operable.
- Auto-hide: when the foreground window changes away from the game to another app, panel and strip hide; they return when the game is back. Uses the existing foreground check on the 1 s tick. No pixel or screen checks.
- Pressed with the game not running, the hotkey still opens the panel, so a new player can try it on the desktop.
- Reopens on the view last used this session, always at your current stage, with nothing unfolded; on Next after an app start.
- Controller: no controller button in the first version; to be looked at later. `RegisterHotKey` does not see pad buttons, the strip needs no input, and a player can map a pad button to the hotkey in Steam Input.
- poe-coach sends nothing to the game: no keys, no clicks, no window changes to the game's window.

## 8. States
The arrows work in every state that has a readable guide; while looking (§3.7) the body and tabs show that stage, and `go back` returns to the state. Head, stage row and tabs always stay. A blocking state fills the body with one mark + headline (`Role.FIGURE`), one line (`Role.BODY`, `BONE_2`), at most one main button; tabs are then disabled (`IRON` text on `PIT`), not removed.
| State | Where | Headline | Line | Button |
|---|---|---|---|---|
| No guide | body; head reads `Guide overlay`, stage `No guide` | `No guide yet` | `A guide is a Path of Building code or a .build file from the game's Build Planner.` then `Found on this PC` and up to 3 rows `<name>` / `.build file · today` with `Use` | `Add a guide` (opens the main window's picker) |
| No build | Advice stone; tab counts hidden; Guide head `for this stage`, rows name what the guide wants without `Get`/`Add`, no more-line; foot `Can't tell` | `Can't tell` | `Add your build to compare your gear.` | `Add my build` |
| Engine loading | Advice stone; foot `Earlier:` | `Checking your numbers` | `Guide steps are ready. Advice appears when Path of Building has finished.` | none |
| Engine failed | Advice stone; foot `Earlier:` | `Can't tell` | `Path of Building did not start. Guide steps still work.` | `Try again` |
| Level unknown | body; stage `Level unknown` / `No stage yet`, level `?` | `Level unknown` | `Enter an area in the game. Until then you can look through the guide with the arrows above.` + `poe-coach reads your level from the game's log.` | none |
| No stage for level | body; stage `No stage` / `Guide starts at Lv 12` | `No stage for your level` (existing `NO_STAGE`) | `This guide starts at Lv 12. You are Lv 4.` | `Show the first stage` (only looks, §3.7) |
| Guide finished | Guide stone on Next, head `finished`; counts `0` | `Guide complete` | `Nothing left in this guide. Advice still updates.` | none |
| Game not running | stage row only: `last known` under the level | none | none; every view stays as it was | none |
| Guide file missing | body | `Guide file is missing` | `<file> is no longer in its folder.` | `Choose again` |
| Guide file changed | body | `Guide changed` | `<file> was edited since it was read.` | `Reload` |
| No log | body | `Game log not found` | `poe-coach reads your level from the game's log.` | `Find it` |
- "Engine loading" is a static three-dot mark. No spinner. With no build, gear rows read `Copy item to check`.
- Tree, empty reasons (`TreePage.next_reason`): `level` → `Next point at Lv 36`; `complete` → `Tree matches the guide`; `log_incomplete` → `Tree unknown` / `Add your build to see your points.`; `no_route` → `No route from your tree`; `asc_full` → `Ascendancy is full`; `weapon_set`, `no_class`, `unknown_node` → `Can't work out the next point`.
- Exclusive fullscreen: nothing can be drawn there. On hotkey press while the game's config says fullscreen, show the tray message `Set Path of Exile 2 to Windowed Fullscreen to see the overlay.` (at most once a minute), and show the same sentence as a `WARN` row at the top of the Overlay settings group until the mode changes.
- Hotkey taken by another app (settings): `Ctrl+G is used by another app. Pick another.`

## 9. Other exact strings
- Head buttons: `What the marks mean` · `Move to the other side` · `Close (Ctrl+G)`. Stage arrows: `Earlier stage`, `Later stage`.
- Looking: `Just looking · Stage 3 of 5` · `go back` (tooltip and name `Back to your stage`) · head `Guide not for now` · `<n> passives` / `in this stage` · `<n> supports` · `Steps are worked out for the stage you are at.` Not running: `last known`.
- Stage set by hand: `Change stage` · `Use this stage` · `Automatic` · `Set by you · <stage>` · `Your level fits <stage>`.
- Key popover: `Guide from your guide file` · `Advice from your Path of Building numbers` · `Tip written by a person` · `done` `to do` `later` `not checked`.
- Tip button name: `Tip by <author>`; on the stage row `Tip for this stage, by <author>`.
- Gear comparison: `You wear` · `New` · `Guide mods` · `from <stat>`. Advice: `Wear <name>` / `<Slot> · Better · Likely`; `<Slot>: add <stat>` / `the guide leaves it open`.
- Next: `<n> more: Gear <n> · Skills <n>`.
- Skills counts: `1 to add` · `1 to swap` · `1 not in guide`. Popover source: `Your gems · From PoB, 2 h ago`.
- Tree: `<n> points` over `now` or `Lv <n>`. Direction: `above` / `up and right of` / `right of` / `down and right of` / `below` / `down and left of` / `left of` / `up and left of` + `<node>`. Hint: `Search a name in the game's passive tree.`
- Foot: `Last item <name> <answer>` · `Earlier: <name> <answer>`; with none: `No item checked yet`.
- Tray and title-strip menu: `Show guide overlay (Ctrl+G)`.
- Settings group `Overlay`: `Hotkey` · `Next view hotkey` · `Always show next steps` (the strip) · `Opacity: Solid / See-through` · `Text size: Auto / Normal / Large` · `Reset position`.

## 10. Accessibility
- Contrast: only `BONE` and `BONE_2` for text (never `BONE_3`), on `BLOCK`, `BLOCK_HI`, `GROUND` or `PIT`; nothing on `BLOCK_TOP`. Verdict and rarity colours as text only at 12.5 px or more with a word or number beside them.
- Worked out from the tokens (arithmetic, not a render): the lowest text pair is `R_UNIQUE` on `BLOCK_HI`, 6.11 solid; disabled tab text `IRON` on `PIT` is 4.53. Outer edge: `IRON` vs white 4.45, vs `PIT` 4.53; the `PIT` line covers mid-tones.
- Never colour alone: every state has a shape and a word or number (§2). Pips carry a count in words.
- Text: 12.5 px smallest, 14 body, 16 for numbers, 20 for step 1; `Large` scales all by 1.15.
- Targets: 28 px for head buttons, every tip button and the more-line links (height); rows 30 or more.
- Focus: in the main window the existing `MOLTEN` ring. The overlay takes no keyboard focus, so it shows hover (`EMBER` left line, `BLOCK_HI` ground) and no focus ring.
- Screen readers: the overlay is not focusable; the main window's tabs are the accessible route to the same data. Give the panel and rows accessible names anyway (`Gloves, rare, 1 of 3 mods`). No motion, so no reduced-motion variant.

## 11. Reuse and performance
- Colours, type: `ui/theme.py` tokens and `Role`/`ROLES`; no new colour, font or dependency.
- Stones, heads, gouge: `character.Stone`, `character.BlockHead`, `ornament.paint_gouge`, `taper_rule`.
- Marks, labels: `widgets.MarkLabel`, `v4_label`, `ElidedLabel`, `DASH`; `ornament.dashed_path` for the advice edge.
- Advice rows: `core/next_steps.NextStep` (count, label, target) as drawn by `rail.RailButton`.
- Skills: `skilllist.Pip`, `gem_pip`, `_state_pip` and its pip meanings.
- Tree: `tree._RunRow`.
- Tabs: `lootlist._Segment` look, or `strip.StripTabBar` painting. Hotkeys: `app.HotkeyHub` (`RegisterHotKey`), the card's hotkey capture control in settings.
- Game checks: `win32.is_poe_foreground`, `is_exclusive_fullscreen`, `Services.game_display_mode`.
- Card: `card.VerdictCard`, only its footer text changes (§3.8); `Services.last_card` for the foot; its pointer check for §3.6. Guide picker: `picker.PairMenu` in the main window (the overlay only links to it).
- New file: `ui/overlay.py` (already named in `architecture.md` Phase 6).
- Build the panel on first open and keep it; later opens only show a ready window. Opening it never starts the engine and never reads a file or the network.
- Read `overlay_digest()` on the existing 1 s tick, and only while the panel or strip is visible. Repaint only when the data differs from what is drawn.
- No timers of its own except the one-time hint's 8 s and the popover's pointer check while one is open.

## 12. Needs from architect
Data each view reads. "Have" = seen in `core/` today; "New" = the UI relies on it and it does not exist.
- **Head and stage row.** Have: `GuideView.family`, `author`, `current`, `stages` (`StageView.ordinal`, `label`, `lvl_min`, `lvl_max`, `act_from`, `act_to`); `OverlayDigest.level`, `act`. New: whether the current stage was set by hand and what Automatic would pick (§3.8); game state (`running_front` | `running_back` | `not_running`), last known level and act when not running.
- **Tab counts.** New: per view, the number of things to do now (gear slots in state get/partial, skill changes now, points to spend). Computed in core, not in the UI.
- **Next.** Have: `OverlayDigest.now`, `next_stage`, `next_from_level`, `res_gaps`, `res_capped`, `res_penalty`; `PageData.next_steps`.
  New: `now` today holds gear only, as a ready sentence. The UI needs at most 3 lines, **the first step of each view in guide order**, each with `view` (gear | skills | tree), `action`, `detail`, the target to jump to, and `has_tip`.
  New: a resistance as two numbers, `value` and `cap` (today `NextStep.count` is a ready `−12%`), with the free slot.
  New advice kind: the last checked item where it beats the worn one and was PoB-checked: slot, item name, the card's number and unit, guide mods hit by the checked item and by the worn item, and the total.
  New: engine state for advice: `ready` | `loading` | `failed` | `no_build`.
- **Gear.** Have: `character_slots()` → `SlotView` (`slot`, `label`, `name`, `rarity`, `source`, `at`, `mods_hit`, `mods_missing`, `guide`); `StageView.targets` → `GuideTarget` (`slot`, `label`, `unique_name`, `item_name`, `priorities`, `from_level`).
  New: one row per slot with a state decided in core: `worn` | `partial` | `get` | `later` | `unknown` | `not_in_guide`, with hit and total counts, for the current stage only. A stage being looked at needs just `StageView`.
  New: per guide mod, whether the last checked item for that slot has it (the comparison popover), with that card's verdict word, number and method.
- **Skills.** Have: `SkillsPage.rows` (`SkillRow`: `name`, `state`, `supports` of `GemRow`, `from_level`, `main`), `changes` (`SkillChange`: `kind`, `skill`, `gem`, `replaces`, `from_level`, `stage`). New: per skill, counts of supports to add, to swap and not in the guide; a cached, engine-free read on the tick.
- **Tree.** Have: `TreePage.next` (`TreeRun`: `nodes`, `target`, `from_level`, `stage`), `used`, `left`, `left_reason`, `next_reason`, `next_level`; `TreeNode.x`, `y`, `name`, `kind`.
  New: points per run as a number; whether each run can be taken now; per run a **reference node** by name (the last taken notable or keystone on its route, or the previous run's target) and the **direction** of the target from it, one of 8, worked out in core. Question: does the layout's x/y match the way the game draws the tree (same way up)?
- **Tips (new, shape expected only).** A list for the active guide: `anchor_kind` (stage | slot | skill | tree), `anchor_key` (stage ordinal, PoB slot name, gem id, node id), optional stage scope, `text` (≤ 280), `author`, `origin` (guide_file | mine | shared), `at`. The UI needs "tips for this anchor" in order, and `has_tip` on every step line (Next, strip). Nothing in core reads or classifies tip text. Storage, editing and sharing are not designed here. Question: does the `.build` parser keep hover text, and can it feed this list?
- **No-guide state.** New: up to 3 guide sources already known or found (`SourceInfo`-like: kind, label, level, at) and a call to make one the active guide without opening a dialog.
- **Window.** New: a top-most, never-activating window for the panel and an input-transparent one for the strip, changing only poe-coach's own windows; which screen the game window is on; whether a hotkey registration failed. Question: can a clash between the overlay hotkey and the game's own key binds be read from the PoE2 `Config.ini`?
- **Settings** (names proposed): `overlay.hotkey`, `overlay.view_hotkey`, `overlay.strip`, `overlay.opacity` (`solid` | `see_through`), `overlay.text`, `overlay.geometry` (per screen), `overlay.hint_shown`.

## 13. Leave alone
- `VerdictCard` layout, timing and Esc rule, and its strings apart from the answer words (§2) and `Set by you`. The main window's tabs and pages apart from §3.8. The theme. `ItemTip`.
- No guide website fetching, no AI text, no quest or act prose (the files do not carry it; never invent it).
- No reading of tip text by the app, and no "this tip contradicts the step" feature.
- No manual tick-off: steps clear themselves from worn gear, the build and the log; what cannot be known says so (`not checked`, `?`).

## 14. To verify
- **Version 2 mock: rendered and measured** (headless Chrome): no console errors; no clipped or overflowing text in any picture; popovers inside the body at all three sizes; no row or panel moves; lowest text contrast 4.53 solid, 4.51 at 92% over white; tab counts and the more-line agree in every picture; tabs and popovers work at all three sizes of the working panel; the other controls were clicked at Normal only.
- Still to do: someone must look at the rendered pictures (not kept in the repo). The 300 × 446 panel (150% at 1080p) is not drawn by the mock, so it is not measured.
- Over the real game, by the owner: the keep-out areas in §6; that `Ctrl+G` does nothing in PoE2; that clicking a tab leaves the game focused (decision 1 relies on it); that the panel shows in Windowed Fullscreen; that the direction from a named node helps, and whether the game's own tree search finds a node by the name shown.
- With the game running as administrator and poe-coach not (research lists this as a common overlay failure).
- At 1920 × 1080 with 100, 125 and 150% scaling, and at 3440 × 1440: no scrollbar in Normal, readable Compact.
- Under load (game running): hotkey to visible panel in under 100 ms; no measurable CPU while the panel is closed.
- Each state in §8 with a real trimmed fixture. A tip anchor with no tip leaves no gap.
- Not confirmed: PoE2's interface layout and default key binds (general knowledge, not checked in the game); that a no-activate Qt window keeps the game focused on every click; whether Mobalytics draws a PoE2 overlay at all.

## 15. Decided by the owner (22 Dec 2026)
1. **Clicks.** The panel takes clicks inside its own rectangle only and never takes focus. The strip is always click-through. (§3.6, §4, §7, §12 Window. `architecture.md` Phase 6 says "click-through" for the whole overlay and should be brought in line.)
2. **Opacity.** Solid by default, with one slightly see-through option (92%). Nothing lower. (§6, §9, §12 Settings.)
3. **Controller.** No controller button in the first version. To be looked at later. (§7.)
4. **Other stages.** "agreed, looking ahead should only be looking": the arrows change only what the panel shows, item checks are always about the character now, and a wrong automatic stage is corrected with a separate `Use this stage`. (§3.7, §3.8.)

Still open, new in version 2: the popover's pointer-away close (§3.6).

## 16. Every visible difference from version 1
1. Next: three guide rows, one per view, instead of four; the `Gloves: 1 of 3 mods` row is gone.
2. Next: step 1 is taller (64) on a raised ground with a 20 px title and a 20 px shape.
3. `now` and `rare` chips are gone (Next, Skills `change now`, Tree row 1).
4. Next: the `Guide coming · Act 4` stone is gone.
5. Next: the four resistance cells are gone.
6. Next: Advice rows are 44 high and lead with the action (`Ring 2: add fire resistance`, `Wear Dire Grip`); `−12%` is `63 / 75%`. Steps are numbered 1, 2, 3; a `3 more` line follows.
7. Next: steps 1 and 2 carry a tip button (a quiet speech bubble, was a pencil). The strip shows a small bubble after the same steps.
8. All three example tips have new text, by the guide's author.
9. Tip buttons are 28 px (were 24), and the Bow one on Gear is now a button.
10. Gear: Ring 2 reads `63 / 75%`; `Rare` is muted; an unchecked slot says `Copy item to check`; Advice is its own stone; nothing starts open.
11. Gear, Gloves popover: answer first (`Better · Likely`, `+6% DPS`), then worn against new with values.
12. Skills: pips are 14 px with a count in words to their right; the view starts with nothing open; rows open a supports popover.
13. Tree: steps 2 and 3 are dashed grey.
14. Tree: the map and its key are gone; each row gives name, direction from a named node, points and level; one search hint.
15. `?` and the stage tip open in every view, at the top of the body.
16. Stage arrows work, for looking only: `Just looking · Stage 3 of 5` and `go back` on the level box; an arrow at the end of the list is dim.
17. States are whole Compact panels with head, stage row and tabs; no build, engine loading and engine failed keep the guide rows; `Guide changed` and `Game log not found` (with `Find it`) are drawn; no answer is shown as current when it cannot be; game not running is only `last known` under the level.
18. All sizes: tabs sized by content, second lines one size up, answers use the new words. Compact: the stage sub-line drops the word `Stage`; the author is dropped from the head.
19. Page: both scenes at true 1920 × 1080 (dark, working; bright, picture); new rows of opened, Compact (four views) and Large (four views) pictures; `Picture` labels; a mock control bar.

## 17. Where `mock-2.html` is out of date (for the O3 and O4 builders)
The mock was drawn before decision 4 and is not changed. This text wins.
1. The sub-line says `Pinned · …`; build `Just looking · …`. The tooltip `Follow my level` is now `Back to your stage`.
2. With another stage shown, the mock's body is only a note that says "rows of the pinned stage". Build §3.7: names only, no Advice.
3. In that case its tabs keep their numbers; build them without.
4. Level unknown says "pick a stage with the arrows above"; use the line in §8. `Show the first stage` only looks.
5. `Set by you` (§3) and everything in §3.8 are not drawn.
6. The state `Guide changed` / `Reload` is drawn but not built: it cannot happen (build plan §2).
