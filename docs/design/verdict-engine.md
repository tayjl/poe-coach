Status: approved 2026-12-20. Replaces roadmap 2.3/2.4.

# Plan: verdict engine (replaces roadmap 2.3 and 2.4)

Author: designer profile, 2026-12-20. User decisions in §9 override any conflicting text below.
Binding rules: `AGENTS.md`. Sources: architecture.md §1, §3, §6; STATUS.md; research 01–05 and
`06-unique-verdict-data.md` (cited as R06 §n). Engine facts below were checked in the installed
pinned copy `%LOCALAPPDATA%/poe-coach/engine/v0.26.0/` (from `engine/manager.py:123`
`default_engine_root()` + `active.json`).

## 0. What changes and why

Today: `verdict/score.py` gives `upgrade | sidegrade | fix_resists | skip | unknown`, always
`method: rough`, from guide priority-line coverage only. It never looks at worn gear, never at the
guide's named unique (STATUS "Known limits"), and `calc/engine.py:239 rough_fallback` is unused.

After this plan, one pure decision function combines:

| Input | Source (exists / new) | Decides? |
|---|---|---|
| Parsed item | `ingest/itemtext.py` `ParsedItem` (exists) | — |
| Level, act | `ingest/clientlog.py` via `LiveState` (exists) | level gate |
| Guide stage + slot entry (`unique_name`, `level_interval`, priorities) | `.build` (`ingest/buildfile.py`, exists) **or** a pasted guide PoB code (new) | **yes** (guide pick / later) |
| "My build": worn item per slot, gems, tree version | PoB2 save folder watcher, pasted PoB code, Ctrl+C slot overrides (new) | baseline for the swap |
| PoB2 swap delta vs worn item: DPS, EHP, Life, ES, resists | `EngineClient.eval_item` (exists, 9–13 ms warm) + resist keys (new) | **yes** (numbers) |
| Unique facts: grants skill / keystone (enabler), level requirement | generated from pinned `Data/Uniques/*.lua` (new `data/uniques.json`) | softens SKIP; level gate |
| poe2scout price + listing count | Phase 3.1 `prices` table (`volume` column) | **never** (context line only) |
| "A rare you could buy" | PoB swap of a synthetic rare (new, optional last step) | **never** (labelled estimate) |

Smallest change: keep `score_item` as the rough path untouched; add `verdict/decide.py` on top.
Leave alone: `heuristic.py`, `stages.pick_stage`, `engine/manager.py`, the card's placement/Esc/pin
code, the `pricing/` plan.

## 1. Verdict labels
**Replaced (2026-12-23)** by [decision-engine-plan.md](decision-engine-plan.md) §1. The old kinds stay only in stored JSON.

`VerdictKind` gains two values; the card bar always pairs icon + word (never colour alone; styling
comes in the later visual pass).

| Kind (JSON) | Bar | Meaning |
|---|---|---|
| `guide_pick` (new) | `★ GUIDE PICK` | Your guide uses this unique in this slot now, and you can wear it. |
| `later` (new) | `⏳ KEEP FOR LATER` | Your guide uses it at a later stage, or it's good but needs a higher level. |
| `upgrade` | `▲ UPGRADE` | Beats what you wear (PoB) / matches the guide's priorities (Rough). |
| `sidegrade` | `◆ SIDEGRADE` | About even, or better but breaks a resistance cap. |
| `fix_resists` | `◆ FIX RESISTS` | Closes a resistance gap at little cost. |
| `skip` | `▼ SKIP` | What you wear is better / doesn't fit the guide. |
| `unknown` | `? NO VERDICT` | Unidentified, unknown base, or nothing to compare with. |

New card state (not a verdict kind): `✓ YOU'RE WEARING THIS` (`CardStatus.WORN`), for a copy that
matches an equipped item. Badges (chips, max 3, in this priority): `Build-enabler`,
`Needs level N`, `Old 0.5 tree`, `Gear from level N`, `Corrupted`, `Rough`.

## 2. Decision table (first matching row wins)
**Replaced (2026-12-23)** by [decision-engine-plan.md](decision-engine-plan.md) §1.3 and §7. Without PoB numbers the answer is "Can't tell", never Rough.

Notation: `G` = guide status of this unique for the matching slot (§4.3): `now | later | earlier |
not_listed`. `D` = best PoB delta over candidate slots (rings: both; weapons: Weapon 1 / Weapon 2 of
the active set). `lvl_ok` = item level requirement ≤ character level (unknown level → true).
`E` = enabler flag (§4.4) *and* the granted skill/keystone is in the guide's skills or the
snapshot's gems. Thresholds are architecture §1's starting rule (±3 %), kept as constants in
`decide.py`.

| # | Condition | Kind | Method | Reason (template) |
|---|---|---|---|---|
| 1 | Unidentified | `unknown` | rough | "Identify it first; its mods are hidden." (exists) |
| 2 | Copy matches a worn item (§5.3) | card `WORN` | — | "You're wearing this in {slot}." |
| 3 | Unique, `G = now`, `lvl_ok` | `guide_pick` | pob if `D` else rough | "Your guide uses {name} in {slot} at {stage}." |
| 4 | Unique, `G = now`, not `lvl_ok` | `later` | same | "Your guide uses it now, but it needs level {n}; you're {lvl}." |
| 5 | Unique, `G = later`, and not (`D` upgrade and `lvl_ok`) | `later` | same | "Your guide uses it from {stage} (level {from}+). Keep it." |
| 6 | No snapshot, engine off, PoB error, unknown base, or legacy tree not installed | rough path: `score_item` + `rough_fallback(reason)`; rows 3–5 still apply first | rough | existing reasons + "PoB check unavailable: {why}" |
| 7 | `D` is Better (see below), no element pushed under cap, `lvl_ok` | `upgrade` | pob | "{+x}% DPS over your {slot}." (larger of the two) |
| 8 | as 7 but not `lvl_ok` and needs ≤ 15 levels more (else `skip`, "Needs level {n}") (§9.3) | `later` | pob | "Upgrade at level {n}; you're {lvl}." |
| 9 | `D`: an upgrade that pushes an element under cap | `sidegrade` | pob | "Better, but opens a {g}% {element} gap." |
| 9a | `D` is Trade-off | `sidegrade` (`trade_off`) | pob | "{±x}% DPS, {±x}% EHP." |
| 10 | `D`: an uncapped element gains ≥ 10 points toward cap, DPS and EHP ≥ −3 % | `fix_resists` | pob | "Closes your {g}% {element} gap." |
| 11 | `D`: DPS and EHP both within ±3 % | `sidegrade` | pob | "About even with your {slot}." |
| 12 | `D` is Worse, and `E` (enabler used by the build/guide) | `sidegrade` | pob | "PoB can't value what it grants ({skill}). Check your guide." |
| 13 | `D` is Worse | `skip` | pob | "Your {slot} {rarity} beats it." |

**Better, Trade-off, Worse** (`calc/compare.py` `weigh`): each of DPS% and EHP% that moves by 3 % or
more scores `ln(1 + pct/100)`, equal weights. Better: gains ≥ 3 × losses. Worse: losses ≥ 3 × gains.
Neither side moving is rows 10–11; anything else is Trade-off. The best slot is the best of these
answers, then the largest gains minus losses.

**Replaces a guide pick:** the compared worn item is a unique the guide wants now, `D` is not Worse,
`lvl_ok`, and no `later` row applies → `sidegrade` (`replaces_guide_pick`) with the warning
"Replaces your guide pick {name}."

Always-on modifiers (never change the kind): `legacy_tree` → chip `Old 0.5 tree`; snapshot taken
more than 5 levels below the current level → chip `Gear from level {n}`; `G = earlier` → line
"Your guide replaced this after {stage}."; a `guide_pick` whose `D` is Worse → warning "PoB scores
your {slot} higher (DPS {±x}% · EHP {±x}%); your guide still picks this.", and one whose `D` is
Trade-off → "Trade-off against your {slot} (…); your guide still picks this." (§9.1).

**When it says Rough:** engine not installed/ready, no "my build" yet, the worker failed or timed
out, PoB doesn't know the base, or the save is on the 0.5 tree without the add-on. The reason
always shows (row 6). Guide rows 3–5 are definitive without the engine; only the numbers are rough.

## 3. Card content (lines, order, wording)
**Replaced (2026-12-23)** by [decision-engine-plan.md](decision-engine-plan.md) §1; the card is `ui/answerview.py`.

Order, top to bottom (each line omitted when empty):

1. Bar: icon + word + target slot (`Ring 2`).
2. Headline: the guide fact (rows 3–5) or the largest delta.
3. Compare line: `vs your {slot}: {name} ({rarity})`.
4. Numbers: `DPS {±x}% · EHP {±x}% · Life {±n} · ES {±n}` (zeros shown as `±0`).
5. Resist line (gaps beat totals, P7): `Closes your 28% cold gap` / `Opens a 12% fire gap` / `Resists unchanged`.
6. Guide line (if not already the headline): `Guide: {name} from {stage}` / `Guide: not listed for {slot}`.
7. Unique line: `Grants {skill} (used by your build)` / `Needs level {n}; you're {lvl}`.
8. Estimate line, only from step 2.11: `Estimate: a level-{n} rare with your guide's top mods would give DPS {±x}%`.
9. Worth line (context, needs Phase 3.1): `Worth ~{x} ex · {count} listed · {age} ago`.
10. Chips (max 3, §1 order).
11. Action: `I'm wearing this` (rings: `Wearing it in Ring 1` · `Wearing it in Ring 2`, the compared slot first).
12. Footer: `{PoB-checked | Rough} · {stage} · gear {age}` (+ `· Guide pick` for kind `guide_pick`).

Line text is composed in the backend (`verdict/explain.py` → `Verdict.lines`) so the card, CLI and
agents show the same words. The card only maps `kind` → bar word and renders lines in order.

### Examples (content only)

**A. Guide unique on time** (level 33, ACT 3 stage lists Fake Crown in Helm1):
```
★ GUIDE PICK                 Helmet
Your guide uses Fake Crown in Helmet at ACT 3.
vs your Helmet: Grim Visor (rare)
DPS +4% · EHP −1% · Life −12 · ES +40
Resists unchanged
PoB-checked · ACT 3 · gear 2h
```
**B. Guide unique too early** (level 22; guide uses it from EARLY ENDGAME, Requires Level 52):
```
⏳ KEEP FOR LATER            Ring 1
Your guide uses it from EARLY ENDGAME (level 52+). Keep it.
Needs level 52; you're 22
[Needs level 52]
PoB-checked · ACT 2 · gear 10m
```
**C. Off-guide unique beaten by the worn rare** (Death Rush vs worn rare ring):
```
▼ SKIP                       Ring 2
Your Ring 2 rare beats it.
vs your Ring 2: Doom Loop (rare)
DPS −9% · EHP −4% · Life −35 · ES ±0
Opens a 14% cold gap
Guide: not listed for Ring
Worth ~2 ex · 41 listed · 1h ago
PoB-checked · ACT 4 · gear 1h
```
**D. Build-enabler** (grants a skill the guide's gem list uses; not in this slot's guide entry):
```
◆ SIDEGRADE                  Amulet
PoB can't value what it grants (Lightning Bolt). Check your guide.
vs your Amulet: Storm Charm (rare)
DPS −2% · EHP −6% · Life −40 · ES ±0
Grants Lightning Bolt (used by your build)
[Build-enabler]
PoB-checked · ACT 5 · gear 3h
```
(If the guide names it for this slot, row 3 wins: `★ GUIDE PICK` with the same unique line and chip.)

**E. Rare upgrade**:
```
▲ UPGRADE                    Gloves
+12% DPS over your Gloves.
vs your Gloves: Rune Grip (rare)
DPS +12% · EHP +4% · Life +30 · ES ±0
Closes your 9% lightning gap
PoB-checked · ACT 3 · gear 20m
[I'm wearing this]
```
**F. No build synced** (guide present, no save/code yet):
```
◆ SIDEGRADE                  Ring 1
Matches 10% increased Cast Speed from your guide.
[Rough]
PoB check unavailable: no gear synced yet. Import your character in Path of Building 2, or paste a PoB code (Settings → My build).
Rough · ACT 3 · no gear
```
(If the engine is missing instead: `PoB check unavailable: Path of Building isn't installed (Settings → Engine).`)

## 4. Data and contracts

### 4.1 `core/models.py` (schema `poecoach/2`)

New `VerdictKind` values make old readers fail (`VerdictKind("guide_pick")` raises), so this is a
contract change: bump `SCHEMA = "poecoach/2"`; `_check_schema` accepts `poecoach/1` and
`poecoach/2` on read (old stored rows, old CLI output), writes only `/2`. New fields all have
defaults, so `/1` dicts load unchanged.

```
Verdict  (+ fields; existing ones kept, dps_pct/ehp_pct/spirit/res_deltas now filled by PoB)
  life: int|None, es: int|None
  res_after: {fire,cold,lightning,chaos: float}      # final resist after the swap
  res_gaps:  {element: float}                        # points under cap after the swap (>0 only)
  compared_to: WornRef|None   {slot, name, rarity}
  guide: GuideRef|None        {status: now|later|earlier|not_listed, slot, unique_name,
                               stage_label, from_stage, from_level}
  unique: UniqueFacts|None    {name, req_level, enabler: bool, grants: [str], keystones: [str],
                               used_by_build: bool}
  estimate: Estimate|None     {dps_pct, ehp_pct, basis: str, label: "estimate"}
  snapshot: SnapshotRef|None  {source: save|code|clipboard, name, taken_at, level_at}
  legacy_tree: bool = False
  reason_code: str = ""       # row id from §2, e.g. "guide_now", "worn_beats"
  lines: [str] = []           # §3 lines 3–9, final wording
VerdictKind += GUIDE_PICK="guide_pick", LATER="later"
```
`CardStatus` (services) += `WORN`; `CardResult` += `worn_slot`, `candidate_slots`.
`LiveState` += `gear: SnapshotRef|None` (Now panel "gear 2h old").

### 4.2 Migration `storage/migrations/0002_verdict_engine.sql`
Additive only (no table rebuilds; `snapshots.source` CHECK stays `code|import|planner`: a save =
`import`, a paste = `code`).
```
ALTER TABLE snapshots ADD COLUMN role TEXT NOT NULL DEFAULT 'mine';   -- mine | guide
ALTER TABLE snapshots ADD COLUMN origin_path TEXT;                     -- save file path, NULL for a paste
ALTER TABLE snapshots ADD COLUMN origin_mtime_ns INTEGER;
ALTER TABLE snapshots ADD COLUMN sha256 TEXT;                          -- of the XML; dedupe
ALTER TABLE snapshots ADD COLUMN build_name TEXT;
ALTER TABLE snapshots ADD COLUMN level INTEGER;
ALTER TABLE snapshots ADD COLUMN tree_version TEXT;
CREATE TABLE gear_overrides (                                          -- Ctrl+C updates between syncs
  id INTEGER PRIMARY KEY,
  snapshot_id INTEGER NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
  slot TEXT NOT NULL, raw TEXT NOT NULL, item_hash TEXT NOT NULL, ts TEXT NOT NULL,
  UNIQUE (snapshot_id, slot));
ALTER TABLE evaluations ADD COLUMN verdict_json TEXT;                  -- full Verdict, schema poecoach/2
ALTER TABLE evaluations ADD COLUMN guide_status TEXT;
```
Settings keys (no schema change): `mybuild.mode` (`newest|file|code`), `mybuild.file`,
`mybuild.folder` (user override), `guide.pob_snapshot_id`.
Tests: v1 DB → v2 keeps rows; v2 re-run no-op; `Verdict.from_dict` reads a stored `/1` JSON.

### 4.3 Guide lookup (`guide/lookup.py`)
`guide_status(family, stage, guide_slot_prefix, unique_name, level) -> GuideRef`:
`now` if the current stage has a slot of that prefix whose `unique_name` matches (case-folded) and
whose `level_interval` contains the level (no interval = whole stage); `later` if a later stage or
later interval names it (`from_stage`, `from_level` = interval start or stage `lvl_min`);
`earlier` if only earlier stages do; else `not_listed`. Ring/weapon slots match any number.
Slot names: `calc/slots.py` maps `.build` ids ↔ PoB names (`Helm1`→`Helmet`, `BodyArmour1`→`Body
Armour`, `Ring1`/`Ring2`→`Ring 1`/`Ring 2`, `Weapon1`→`Weapon 1`, …; verify the real ids against
the 7 Lich files: the test fixtures only show `Helm1 Ring1 Weapon1 Charm1 Flask1`).

### 4.4 Unique data from the pinned engine
- Files: `<engine>/v0.26.0/Data/Uniques/*.lua` (31 type files) + `Data/Uniques/Special/{race,Generated,New}.lua`,
  loaded by `Modules/Data.lua:1299-1306`. Blocks are `[[ … ]]` strings: name, base, `League:`,
  `Requires Level N` (49 of 435), `Implicits: N`, mod lines with `{tags:…}`/`{variant:N}` (R06 §2).
- Keystone names: `TreeData/1_0/tree.lua` nodes with `isKeystone=true`.
- `scripts/gen_uniques.py` (same pattern as `gen_mods.py`) → committed
  `src/poecoach/data/uniques.json`, stamped `{"pob": "v0.26.0"}`:
  `{name: {base, slot, req_level, grants:[skill], keystones:[…], mechanics:[…], league}}`.
  Use the **last variant** only (R06 §2 poe2brain gotcha). `req_level` = explicit line, else the
  base's level from `Data/Bases`.
- `enabler = bool(grants or keystones)`, plus `src/poecoach/data/enablers.toml` (hand list:
  `add`/`remove` with a one-line reason each) for "instead/replaces/converts" cases (R06 §3).
- Works without the engine (the rough path gets the level gate and the enabler chip too).

### 4.5 Engine worker changes (`calc/worker/headless.lua`)
- `STAT_KEYS` += `FireResist, ColdResist, LightningResist, ChaosResist` and their `…OverCap`
  (`Modules/CalcDefence.lua:966-967` writes `output[elem.."Resist"]`, `…"ResistOverCap"`).
- Campaign penalty: set PoB's own config `resistancePenalty` (`Modules/ConfigOptions.lua:113`:
  Act 1 0 … Act 6 −50, Endgame −60) from the live act by rewriting `<Config><Input
  name="resistancePenalty" number="…"/>` in the XML before `load`. This replaces the old 2.4
  `guide/resist.py` + penalty TOML idea (PoB already models it; note A5/A6 values are PoB's).
- No new op for the core path: `eval_item(slot, text)` per candidate slot (2 calls for rings ≈ 25 ms).

## 5. "My build" (gear source)

### 5.1 Finding the PoB2 Builds folder (`platform/paths.py: pob2_builds_dir()`)
Checked on this machine: the installer puts PoB2 in `%APPDATA%/Path of Building Community (PoE2)`
(program files, **not** builds; R06 §6 guessed that path for Builds, which is wrong here). PoB2's
`Modules/Main.lua:87-91,884` sets `userPath = GetUserPath() .. "/Path of Building (PoE2)/"` and
`defaultBuildPath = userPath .. "Builds/"`; `Settings.xml` `<Misc buildPath="…">` overrides it
(`Main.lua:609`). Order:
1. Settings → My build folder override (`mybuild.folder`).
2. `<Documents known-folder>/Path of Building (PoE2)/Settings.xml` → `buildPath` attribute if set
   and the folder exists (reuse `documents_dir()`, OneDrive-safe).
3. `<Documents>/Path of Building (PoE2)/Builds/` (exists here, currently empty).
4. Portable PoB: `<install>/Builds` where install = `%APPDATA%/Path of Building Community (PoE2)`.
5. None → Settings shows "Choose folder…".

### 5.2 Watcher and sync (`ingest/pobsaves.py`, polled from `Services.tick()`)
No `watchdog`: reuse the existing tick + `(mtime_ns, size)` signature pattern
(`services.py:94 _sig`, `_refresh_guides`). Each tick lists `*.xml` up to 2 folder levels (PoB
allows subfolders), picks per `mybuild.mode`: newest mtime (default) or the chosen file. A changed
file is read only after its signature is the same on two ticks (PoB may still be writing). Parse,
dedupe by `sha256`, store a `snapshots` row (`source='import'`, `role='mine'`), clear
`gear_overrides` older than the new file, and `EngineClient.load()` off the UI thread.
**Sync** button = force re-read now. The user's PoB2 is never run (only its XML is read).
Adapter seam: `ingest/gearsource.py` `class GearSource(Protocol): name; available() -> bool;
fetch() -> GearXml | None` with `PobSavesSource` and `PobCodeSource`; roadmap 6's `oauth_ggg`
becomes a third source later, nothing else changes.

### 5.3 Ctrl+C on an equipped item (`verdict/worn.py: match_worn(item, snapshot) -> WornMatch`)
PoE2 item text doesn't say "equipped", so identity decides, and one click confirms the rest:
1. **Exact**: normalised text hash equals a worn item (after overrides) → card `WORN`, no verdict.
2. **Same item, changed** (same rarity + name + base as the item in a candidate slot: uniques by
   name, rares by their random two-word name) → treat as the worn item: save a `gear_overrides` row
   for that slot, reload, card `WORN` with line "Updated your {slot} from this copy." (§9.4).
3. **Otherwise** a new item → normal verdict, plus the action `I'm wearing this`. Slot target =
   the slot the verdict compared against; rings show both `Wearing it in Ring 1` and
   `Wearing it in Ring 2` (compared slot first); weapons offer `Weapon 1` / `Weapon 2` only when the
   item fits either. Click → override row → reload → toast "Ring 2 updated. Sync in PoB2 to keep it."
Overrides are applied to the snapshot XML in Python (`ingest/pobxml.apply_overrides`: replace the
`<Item>` text the `<Slot name=…>` points at; PoB parses game clipboard text, as `eval_item` already
relies on), so `EngineClient`'s replay-after-restart keeps working unchanged.

### 5.4 PoB code import (`ingest/pobcode.py`)
- Accept: a raw code (PoB's own format, `Classes/ImportTab.lua:136,263`: URL-safe base64 of
  zlib-deflated XML; `-`→`+`, `_`→`/`, pad, `zlib.decompress`), surrounding whitespace, or raw XML
  starting `<?xml`/`<PathOfBuilding2`.
- Size caps: 1 MB input, 8 MB inflated (`zlib.decompressobj().decompress(data, max_length)`).
- Links are **never fetched** (pobb.in/poe.ninja/Maxroll robots and terms: R06 §1). Any `http(s)://`
  input → message: "poe-coach doesn't open links. Open the page, copy its PoB code, and paste the
  code here."
- Must parse as XML with root `PathOfBuilding2` (a PoE1 `PathOfBuilding` root → "This is a Path of
  Exile 1 build.").
- Two roles from one paste box each: **My build** (Settings → My build → "Paste PoB code") and
  **Guide** (Guide tab → "Paste a guide's PoB code").

### 5.5 Guide from a PoB code (`guide/pobguide.py`)
Each `<ItemSet title=…>` becomes a synthetic `BuildFile` (path `pob:<sha8>/<n>`, name = set title,
slots from its items: unique → `unique_name`; rare → `priorities` from its explicit mods in order;
skills from `<Skills>`), so `group_families` / `pick_stage` / `_classify` work unchanged (titles like
"Act 1-3", "Endgame" classify; unknown titles keep file order). One item set → one stage.
No `level_interval` from PoB; the stage's `lvl_min` comes from `_classify` order only. A pasted guide
is used when the active character has no `.build` in `active_builds`, or when pinned in the Guide tab.

## 6. Steps

Owner profiles: database, backend, frontend. "∥" = can run in parallel with the other ∥ steps
whose needs are met. All verify commands run from the repo root.

| Step | Owner | Files | Acceptance checks | Verify | Fixtures | ∥ |
|---|---|---|---|---|---|---|
| **2.3** Contract v2 + migration 0002 | database | `core/models.py`, `storage/migrations/0002_verdict_engine.sql`, `tests/core/test_models.py`, `tests/storage/test_migrations.py`, `cli/main.py` (emit `/2`) | New kinds + nested models round-trip; `/1` JSON still loads; v1 DB → v2 keeps rows; re-run no-op; CLI `--json` says `poecoach/2` | `uv run pytest -q tests/core tests/storage tests/cli` | a stored v1 Verdict JSON (from today's CLI) | ∥ 2.4, 2.5 |
| **2.4** PoB code + save reader + folder discovery | backend | `ingest/pobcode.py`, `ingest/pobxml.py` (slots→items, gems, tree version, level, class, `apply_overrides`, `set_resistance_penalty`), `ingest/gearsource.py`, `platform/paths.py` (`pob2_builds_dir`), `calc/slots.py` | Code ↔ XML for jane_lich; URL rejected with the exact message; PoE1 root rejected; size caps; Settings.xml `buildPath` honoured; slot map covers all `baseSlots` used by gear | `uv run pytest -q tests/ingest/test_pobcode.py tests/ingest/test_pobxml.py tests/platform` | `pob/jane_lich.xml`, `titan_2h.xml` (exist); **new, from the user**: `pob/codes/jane_lich.txt` (PoB2 Export code), `pob2_user/Settings.xml` (trimmed, with and without `buildPath`) | ∥ 2.3, 2.5 |
| **2.5** Unique data | backend | `scripts/gen_uniques.py`, `src/poecoach/data/uniques.json`, `src/poecoach/data/enablers.toml`, `verdict/uniques.py` (loader), NOTICE line | 435 uniques (±generated); last variant only; Grants Skill count matches R06 (98); stamped `v0.26.0`; loader < 20 ms | `uv run pytest -q tests/verdict/test_uniques.py` | `uniques/sample.lua` (3 trimmed blocks: grants skill, keystone, plain) | ∥ 2.3, 2.4 |
| **2.6** My build: watcher, sync, worn match | backend | `ingest/pobsaves.py`, `verdict/worn.py`, `core/services.py` (`sync_my_build()`, `paste_pob_code(text, role)`, `mark_equipped(slot)`, tick watcher, `LiveState.gear`) | Newest-save pick; two-tick settle; dedupe by sha; overrides cleared by a newer save; exact/changed/new match cases incl. both rings; never runs PoB | `uv run pytest -q tests/ingest/test_pobsaves.py tests/verdict/test_worn.py tests/core/test_services.py` | temp Builds folder built from `jane_lich.xml`; ring copies `01_ring_rare_advanced.txt`, `20_ring_unique_advanced.txt` (exist) | ∥ 2.7, 2.8 (needs 2.3, 2.4) |
| **2.7** Guide lookup + guide from PoB code | backend | `guide/lookup.py`, `guide/pobguide.py`, `core/services.py` (guide paste) | `now/later/earlier/not_listed` incl. `level_interval` inside a stage; PoB item sets → ordered stages; `.build` wins over a pasted guide unless pinned | `uv run pytest -q tests/guide` | `build/*.build` (exist; add a later-stage `unique_name` to a copy); **new, from the user**: `pob/guide_itemsets.xml` (a real guide code with ≥ 2 item sets, trimmed) | ∥ 2.6, 2.8 (needs 2.3, 2.4) |
| **2.8** PoB compare: resists, penalty, candidate slots | backend | `calc/worker/headless.lua` (`STAT_KEYS`), `calc/compare.py` (`compare(client, item_text, slots) -> SlotDelta[]`, best pick), `ingest/pobxml.py` (penalty from act) | Resist keys present and equal to PoB GUI on jane_lich; ring checked in both slots, better one returned; Act 3 penalty changes resists by −20; unknown base → `EngineError` (no zero delta) | `uv run pytest -q -m pob tests/calc` | existing pob fixtures + item fixtures | ∥ 2.6, 2.7 (needs 2.4) |
| **2.9** Decision engine + wording | backend | `verdict/decide.py` (§2 table, pure), `verdict/explain.py` (§3 lines), `core/services.py` (`evaluate_item_text` stays rough & fast; new `check_item(result) -> CardResult` blocking PoB call; `rough_fallback` wired; evaluations store `verdict_json`) | One table-driven test per §2 row and per §3 example A–F (exact strings); rough path unchanged for old tests; `-m pob` end-to-end: copy → rough → PoB-checked; legacy-tree build flagged; price never changes the kind (test flips price, kind equal) | `uv run pytest -q tests/verdict && uv run pytest -q -m pob tests/verdict` | uses all above; **new, from the user**: one real copy of an enabler unique (Grants Skill) and of the guide's named unique | no (needs 2.3–2.8) |
| **2.10** Card content + My build UI | frontend | `ui/card.py` (kind → bar word, `lines`, chips, `WORN` state, `I'm wearing this` / ring choice, loading → PoB-checked), `ui/main_window.py` (Settings → My build: folder, save picker, Sync, paste code; Guide tab paste box; Now "gear 2h old"), `ui/app.py` (call `check_item` after the rough card) | pytest-qt per example A–F + WORN + error states; buttons keyboard-reachable with visible focus; card < 200 ms rough, updates in place; strings match `explain.py` | `uv run pytest -q tests/ui` + manual in-game copy | fake facade | starts ∥ after 2.3 on a fake facade; finishes after 2.9 |
| **2.11** Rare estimate (optional) | backend | `calc/worker/headless.lua` (`bench_rare` op: worn base, guide's top 3 priority mods at the highest tier with level ≤ character level), `verdict/estimate.py` | Line always starts `Estimate:`; never changes the kind (asserted); absent when the slot has no mappable priorities | `uv run pytest -q -m pob tests/verdict/test_estimate.py` | — | ∥ 2.10 (needs 2.8, 2.9) |

Price context needs no step here: 2.9 reads `prices` (with `volume` = listing count) when Phase 3.1
has filled it and omits the Worth line otherwise.

## 7. Replacement roadmap rows (architecture.md §6)

Replace rows 2.3 and 2.4 with:
```
| 2.3 Contract v2 (`guide_pick`, `later`, guide/unique/worn refs) + migration 0002 | database | `core/models.py`, `storage/migrations/0002_verdict_engine.sql` | `/1` JSON still loads; v1 → v2 DB keeps rows; CLI emits `poecoach/2` | `uv run pytest -q tests/core tests/storage tests/cli` | yes, with 2.4, 2.5 |
| 2.4 PoB code paste + PoB2 save reader + Builds folder discovery (no fetch) | backend | `ingest/pobcode.py`, `ingest/pobxml.py`, `ingest/gearsource.py`, `platform/paths.py`, `calc/slots.py` | Code ↔ XML; links refused with a message; `Settings.xml` buildPath honoured | `uv run pytest -q tests/ingest/test_pobcode.py tests/ingest/test_pobxml.py tests/platform` | yes, with 2.3, 2.5 |
| 2.5 Unique data from the pinned PoB2 (enabler flag, level) | backend | `scripts/gen_uniques.py`, `data/uniques.json`, `data/enablers.toml`, `verdict/uniques.py` | Last variant only; 98 Grants Skill; version-stamped | `uv run pytest -q tests/verdict/test_uniques.py` | yes, with 2.3, 2.4 |
| 2.6 My build: saves watcher, Sync, Ctrl+C slot updates | backend | `ingest/pobsaves.py`, `verdict/worn.py`, `core/services.py` | Newest save loads; worn copy recognised; both rings | `uv run pytest -q tests/ingest/test_pobsaves.py tests/verdict/test_worn.py` | yes, with 2.7, 2.8 (needs 2.3, 2.4) |
| 2.7 Guide lookup + guide from a pasted PoB code | backend | `guide/lookup.py`, `guide/pobguide.py` | now/later/earlier/not listed; item sets → stages | `uv run pytest -q tests/guide` | yes, with 2.6, 2.8 |
| 2.8 PoB compare: resists, act penalty, both ring slots | backend | `calc/worker/headless.lua`, `calc/compare.py` | Resists match the PoB GUI; better ring slot chosen | `uv run pytest -q -m pob tests/calc` | yes, with 2.6, 2.7 (needs 2.4) |
| 2.9 Verdict decision table + card wording (Rough fallback wired) | backend | `verdict/decide.py`, `verdict/explain.py`, `core/services.py` | Every table row and example A–F; price never decides | `uv run pytest -q tests/verdict && uv run pytest -q -m pob tests/verdict` | no (needs 2.3–2.8) |
| 2.10 Card content, My build settings, guide paste | frontend | `ui/card.py`, `ui/main_window.py`, `ui/app.py` | Rough → PoB-checked in place; I'm wearing this; keyboard focus | `uv run pytest -q tests/ui` + manual | yes (fake facade after 2.3) |
| 2.11 Labelled rare estimate (optional) | backend | `calc/worker/headless.lua`, `verdict/estimate.py` | "Estimate:" label; never changes the kind | `uv run pytest -q -m pob tests/verdict/test_estimate.py` | yes, with 2.10 |
```
Also: row 4.1 "needs 2.3" → "needs 2.6"; drop `guide/resist.py` and `campaign_penalties.toml` from
the module map (PoB's `resistancePenalty` config does it); §3 contract line → `poecoach/2` fields;
module map `ingest/` += `pobsaves.py, pobxml.py, gearsource.py`, `verdict/` += `decide.py,
explain.py, worn.py, uniques.py, estimate.py`; §5 "Auto-detected" line about the PoB2 Builds
folder → "watched as My build"; correct R06 §6's Builds path note (§5.1 above).

## 8. Risks
- Guide `.build` slot ids beyond the fake fixtures (Ring2? Weapon2 vs Offhand?) are unverified → 2.4 tests against the 7 real Lich files before mapping.
- PoB import may name builds differently from the character → newest-save default + picker (§9.2).
- Rare-name identity (§5.3 case 2) can collide on two rares with the same random name in one slot class; harm is limited (wrong slot updated until next sync) and shown in the toast.
- PoB's Act 5/6 penalties (−40/−50) are PoB's assumption, like ours (STATUS "Not verified").
- `uniques.json` drifts when the pin moves → regenerate in the same PR as a `pin.toml` bump (test compares the stamp with `pin.toml`).

## 9. Decisions (user, 2026-12-20)

1. (Refined on 2026-12-22, decision-engine-plan.md §7 and §14.) **Guide pick vs a clearly better worn item:** GUIDE PICK, with a warning line showing PoB's numbers (whenever §2 says Worse or Trade-off).
2. **My build when there are several PoB2 saves:** the newest save, with a picker to pin one.
3. **KEEP FOR LATER reach:** no level limit for the guide's uniques; 15 levels for other items (beyond 15, SKIP "Needs level N").
4. **Copied item with the same name as a worn one but different mods:** update the slot automatically, and the card shows a visible "Updated your <slot>" line.
5. **Rare-beats-this estimate (2.11):** built after 2.10 ships.
6. **Guide sources:** BuildPlanner `.build` files (Mobalytics exports them) and pasted PoB codes (from Maxroll and others) only. Guide websites are never fetched (their terms forbid it).
7. **Gear sync:** the PoB2 saves folder plus Ctrl+C on worn items. No public-profile import. OAuth is a later adapter.
