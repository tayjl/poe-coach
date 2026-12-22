# poe-coach: tracked pairs (saved character + build), build plan

Designed against the files on disk on 2026-12-21 (uncommitted v4 tree, HEAD 847d355). Line numbers are from
that tree. "S:" means `src/poecoach/core/services.py`.

**Status (2026-12-22):** Steps 1 to 4 (§8) are built, not committed or pushed. Step 5 is not recorded as started.

## 0. Result and main rules

1. A **pair** = one game character + one build source + an optional guide. One pair at most is active.
2. **Only two things ever make a pair active:** the user (`activate_pair`, or `create_pair(activate=True)`), and
   the one-time migration when there is nothing to choose (§3). Log lines, saves, start-up and deletes never do.
3. `LiveState.character` is the **chosen** character. Who the game shows is a separate fact (`PairState.playing`).
4. **No active pair, or another character in game: no game-derived write** (capture, "I'm wearing this", Replace,
   calibration).
5. **An import hides captured gear instead of deleting it.** Today it deletes (S:2137-2142), which would let one
   pair's import destroy gear that another pair of the same character shows.
6. A chosen save file is read when it is chosen and on Sync. A later change to it is only reported.

Leave alone: `log_events`, `items_seen`, `evaluations` and `recent_cards` (item history, global by design),
`tree_revisions`, `gear_overrides`, `snapshots.character_id` (always NULL today, and still not used),
`tree/replay.py`, the engine worker, `compose_xml`, `choose_guide`, `pick_stage`.

## 1. Every implicit pick today, and its replacement

| Where | What it picks now | Replacement |
|---|---|---|
| S:109-110 `mybuild.mode` / `.file` | newest save by default | Removed from `DEFAULT_SETTINGS`. The pair holds the source |
| S:112-113, 127 `guide.pinned`, `guide.pob_snapshot_id`, `guide.stage_pin` | one global guide | Columns on the pair |
| S:181, 1771-1783 `_MY_CHARACTER`, `_character_id` | logged character if in the roster, else a placeholder | Active pair's `character_id`, or None. Nothing new is written to the placeholder |
| S:454, 1472-1487 `_char`, `_apply` | the newest level line becomes the character | `core/playing.py`: one track per character (§5.2) |
| S:458, 2150-2156 `_mine`, `_load_mine` | highest-id `mine` snapshot, whoever it was for | `WHERE id = pair.build_snapshot_id` |
| S:477, 491-492, 1380-1381, 1390-1398 `_rekey_once` | first roster character to level takes the placeholder gear | `_claim_placeholder`, run when a pair is active (§3.3) |
| S:487, 1341-1346, 1446 `_signal_char` | last signal, may be a stranger's | Kept for chat dedupe only; names that aren't the user's own don't move it |
| S:1186-1193 `_own_names` | empty without a roster, so any level line counts | roster + `characters.own = 1`, always. `create_pair` sets `own = 1` |
| S:1293-1302 `_current_family_stage` | guide of the logged character | Guide of the active pair (§4.4) |
| S:1489-1503 `_compute_live` | logged character's level, act, zone | Active pair's character's track |
| S:1691 `_log_tree` | replay of the logged character | Replay of the active pair's character |
| S:2067-2075 `_quest_character` | snapshot's character, else the logged one | `_character_id()` |
| S:2077-2099 `_refresh_my_build` | newest or pinned save, imported on every tick | Tick only stats the active pair's save; import happens in `sync_my_build` |
| S:2136-2142 | import deletes captures of the logged character | No delete; `seq` decides (§2.2) |
| `ingest/pobsaves.py:13, 33-38, 41-74` | `NEWEST`, `pick_save`, `SaveWatcher` | `read_save(path)`, `save_mtime(path)`; the rest goes in step 5 |
| `ingest/gearsource.py:35` `list_saves` | newest first | Kept: it is only a list order now |
| `ingest/gearsource.py:57` `PobSavesSource` | newest readable save when none is chosen | Services always passes `chosen`; the fallback goes in step 5 |
| `ingest/clientlog.py:231, 237, 241` | filter depends on the roster being non-empty | New `any_level` flag (§5.1) |
| `ui/my_build.py:200-217, 239-241` | Follow-newest combo, pin checkbox | Pair editor (UI spec) |
| `ui/app.py:268-272` | verdict cache keyed by character and gear time | Add the pair id (two pairs can share both) |
| `ui/app.py:328` | "Your next PoB2 save replaces this." | No longer true: remove that sentence |
| `cli/main.py:72-73` | "No character found yet" | Also covers "none chosen" (§7) |

`_match` by newest calibration (S:2022-2035) stays: it is the newest result *of one character*.

## 2. Storage contract

### 2.1 Migration `src/poecoach/storage/migrations/0007_tracked_pairs.sql`

```sql
-- 0007: saved character + build pairs. The user picks the active one; nothing is picked by recency.
-- Additive: no row is deleted or moved. The old mybuild.mode/file and guide.* settings rows stay unread.

-- One order for "which is newer" across captures and imports, independent of the clock. Until now an
-- import deleted the captures it replaced; from here a newer import only hides them.
ALTER TABLE captured_gear ADD COLUMN seq INTEGER NOT NULL DEFAULT 0;
ALTER TABLE snapshots ADD COLUMN seq INTEGER NOT NULL DEFAULT 0;

WITH ranked AS (
    SELECT kind, id, ROW_NUMBER() OVER (ORDER BY at, kind, id) AS n FROM (
        SELECT 0 AS kind, id, taken_at AS at FROM snapshots
        UNION ALL SELECT 1, id, ts FROM captured_gear))
UPDATE snapshots SET seq = ranked.n FROM ranked WHERE ranked.kind = 0 AND ranked.id = snapshots.id;

-- Same ranking again: seq is not part of the ORDER BY, so both statements number alike.
WITH ranked AS (
    SELECT kind, id, ROW_NUMBER() OVER (ORDER BY at, kind, id) AS n FROM (
        SELECT 0 AS kind, id, taken_at AS at FROM snapshots
        UNION ALL SELECT 1, id, ts FROM captured_gear))
UPDATE captured_gear SET seq = ranked.n FROM ranked
WHERE ranked.kind = 1 AND ranked.id = captured_gear.id;

CREATE TABLE tracked_pairs (
    id                INTEGER PRIMARY KEY,
    name              TEXT NOT NULL COLLATE NOCASE UNIQUE,
    character_id      INTEGER NOT NULL REFERENCES characters(id) ON DELETE RESTRICT,
    build_kind        TEXT CHECK (build_kind IN ('save', 'code', 'planner')),  -- NULL = captured gear only
    build_path        TEXT,                                                    -- save | planner
    build_snapshot_id INTEGER REFERENCES snapshots(id) ON DELETE RESTRICT,     -- last import (save | code)
    build_mtime_ns    INTEGER,                                                 -- the save's mtime at that import
    guide_kind        TEXT CHECK (guide_kind IN ('code', 'planner')),          -- NULL = the game's own .build
    guide_path        TEXT,                                                    -- planner
    guide_snapshot_id INTEGER REFERENCES snapshots(id) ON DELETE RESTRICT,     -- code; with NULL kind: fallback
    stage_pin         TEXT,                                                    -- JSON: a stage's ordinal or label
    active            INTEGER NOT NULL DEFAULT 0 CHECK (active IN (0, 1)),
    created_at        TEXT NOT NULL,
    CHECK (build_kind IS NOT 'code' OR (build_snapshot_id IS NOT NULL AND build_path IS NULL)),
    CHECK (build_kind IS NULL OR build_kind = 'code' OR build_path IS NOT NULL),
    CHECK (guide_kind IS NOT 'code' OR guide_snapshot_id IS NOT NULL),
    CHECK (guide_kind IS NOT 'planner' OR guide_path IS NOT NULL)
);
CREATE UNIQUE INDEX idx_tracked_pairs_one_active ON tracked_pairs(active) WHERE active = 1;
CREATE INDEX idx_tracked_pairs_character ON tracked_pairs(character_id);

-- A pair is made here only when there is nothing to choose: the app has seen exactly one character
-- and knows it is the user's own. Everyone else picks (own = 0 does not mean "not mine", see 0006).
INSERT INTO tracked_pairs (name, character_id, build_kind, build_path, build_snapshot_id,
                           build_mtime_ns, guide_kind, guide_snapshot_id, stage_pin, active, created_at)
SELECT c.name, c.id,
       CASE WHEN m.id IS NULL THEN CASE WHEN f.path IS NOT NULL THEN 'save' END
            WHEN m.origin_path IS NULL THEN 'code' ELSE 'save' END,
       CASE WHEN m.id IS NULL THEN f.path ELSE m.origin_path END,
       m.id, m.origin_mtime_ns,
       CASE WHEN g.id IS NOT NULL AND EXISTS (
                SELECT 1 FROM settings WHERE key = 'guide.pinned' AND json = 'true') THEN 'code' END,
       g.id,
       (SELECT json FROM settings WHERE key = 'guide.stage_pin' AND json_type(json) IN ('integer', 'text')),
       1, strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')
FROM characters c
LEFT JOIN snapshots m ON m.id = (SELECT MAX(id) FROM snapshots WHERE role = 'mine')
LEFT JOIN (SELECT json_extract(json, '$') AS path FROM settings WHERE key = 'mybuild.file'
             AND json_type(json) = 'text'
             AND (SELECT json FROM settings WHERE key = 'mybuild.mode') = '"file"') f
LEFT JOIN snapshots g ON g.role = 'guide'
     AND g.id = (SELECT json_extract(json, '$') FROM settings WHERE key = 'guide.pob_snapshot_id')
WHERE c.own = 1 AND c.name <> 'My character'
  AND (SELECT COUNT(*) FROM characters WHERE name <> 'My character') = 1;
```

I ran this exact SQL on an in-memory copy of the owner's DB and on eight synthetic version-6 DBs. Every old
row was unchanged, `foreign_key_check` was clean, and a second active pair was refused.

### 2.2 `seq`: which item a slot shows

- `next_seq = 1 + max(MAX(seq) of captured_gear, MAX(seq) of snapshots)`, computed inside the write statement or
  its transaction (the app and the CLI share the DB). A capture's upsert also sets a new `seq`.
- A captured row is **hidden** only if the active pair's snapshot supplies that slot *and* its `seq` is higher.
  Otherwise the capture wins. Empty slots and `Jewel:*` rows are never hidden.
- One helper applies this, inside `_captured()` and `_captured_rows()` (S:1785-1803). Every reader goes through
  those two (`character_slots`, `_plan`, `_worn_items`, `current_build_xml`).
- Choosing an already stored code keeps that snapshot's own `seq` (its real import time). Pasting text or
  importing a save is a new import with a new `seq`.

### 2.3 Settings

| Key | After 0007 |
|---|---|
| `mybuild.folder` | Kept, global: where to list saves |
| `mybuild.mode`, `mybuild.file` | Not read. Copied to the pair only in the one-character case |
| `guide.pinned` | True becomes `guide_kind = 'code'`. False leaves the kind NULL with the pasted guide as fallback, which is what the app does today |
| `guide.pob_snapshot_id`, `guide.stage_pin` | `guide_snapshot_id`, `stage_pin` on the pair |
| `pairs.claimed` (new) | true once the old placeholder data has been claimed (§3.3) |

If the migration makes no pair, the old guide code is still offered by `list_guide_sources`.

## 3. Existing user, end to end

### 3.1 Steps

1. `Services.__init__` calls `db.migrate` (S:440). 0007 runs in one transaction with its version row.
2. `_load_pair()` reads `tracked_pairs WHERE active = 1`, joined **`tracked_pairs.character_id = characters.id`**.
3. Reads that follow, and the column each relies on:

| Read | Join / filter |
|---|---|
| Build | `snapshots.id = tracked_pairs.build_snapshot_id` |
| Pasted guide | `snapshots.id = tracked_pairs.guide_snapshot_id` |
| Captured gear | `captured_gear.character_id = tracked_pairs.character_id` |
| Quests | `quest_choices.character_id = tracked_pairs.character_id` |
| Calibration | `calibrations.character_id = tracked_pairs.character_id` |
| Level, act, zone, tree replay | `log_events.payload.character` = `characters.name` (exact text; zone and passive lines have no name, §5.2) |
| Level and class with no stored level line | `characters.level`, `.class`, `.ascendancy` |
| Game's own guide | `Config.ini active_builds[].character` = `characters.name` |

`snapshots.character_id` is **not** used: it is NULL in every row the app has written.

### 3.2 Which pair is active after the upgrade

| Old DB | Result |
|---|---|
| Exactly one character, `own = 1` | One pair, active: that character + the newest `mine` snapshot (or the pinned file, or gear only). Same build and guide as before |
| Two or more characters | **No pair; the user chooses.** Snapshots have no character, so any match would be a guess |
| One character, `own = 0` | No pair; the user chooses (it may be a party member) |
| Empty | No pair |

**The owner's DB:** 5 characters (3 own), 3 pasted codes, no save, no guide. Result: no pair, status
`none_saved`. All five are offered by `detected_characters()` and the codes (levels 50, 45, 75) by
`list_build_sources()`, so nothing needs pasting again. The new level 9 character cannot become active by itself.
The one captured item (Gloves, `Jane_Lich`) stays with that character: it wins over the codes imported before it
(snapshots 1 and 2) and is hidden behind the later one (3), without being deleted.

### 3.3 Old 'My character' rows

- `_claim_placeholder(character_id)` replaces `_rekey_once` + `_rekey_captured_gear` (S:1390-1444). It runs right
  after a pair is loaded at start or activated, only if the placeholder row exists and `pairs.claimed` is unset.
- It moves captured gear, quest answers and calibrations in one transaction and sets `pairs.claimed` in it. The
  clash rules are today's: the character's own slot wins; a user's quest answer beats an automatic one.
- **Change:** rows that lose a clash stay under the placeholder instead of being deleted (drop S:1414 and
  S:1427). They are never shown or claimed again. The placeholder never appears in `detected_characters()`.
- With several characters, the first pair the user activates gets these rows. The old app did not record whose
  they were.

## 4. Services API

All methods are on `Services`. New types live in `core/pairs.py` and are re-exported in `services.__all__`; the
UI, CLI and AI import them from there. They are plain frozen dataclasses, not schema models.

### 4.1 Types

```python
class SourceChoice:            # what the user picked; exactly one of path/code/snapshot_id
    kind: str                  # "save" (path) | "code" (code or snapshot_id) | "planner" (path of a .build)
    path: Path | None = None
    code: str | None = None
    snapshot_id: int | None = None

class SourceInfo:              # one selectable row
    kind: str
    label: str                 # file stem, "Pasted code", or the guide's family and stage
    path: Path | None
    snapshot_id: int | None
    level: int | None          # codes only; a save is not opened to list it
    at: str | None             # ISO: file time for files, import time for codes

class PairSource(SourceInfo):  # a pair's own source
    state: str                 # "ok" | "changed" (file differs from the last import, or never read) | "missing"

class Pair:
    id: int
    name: str
    character: str
    class_: str | None         # ascendancy once ascended, like LiveState
    level: int | None
    active: bool
    build: PairSource | None   # None = captured gear only
    guide: PairSource | None   # None = no guide chosen (§4.4)

class DetectedCharacter:
    name: str
    class_: str | None
    level: int | None
    last_seen: str | None
    own: bool                  # False = seen in the log, may be a party member
    playing: bool

class PairState:
    status: str                # "none_saved" | "none_active" | "ok" | "other_character"
    pair: Pair | None          # the active one
    playing: str | None        # character the log last showed; None = unknown
    playing_pair_ids: tuple[int, ...]   # saved pairs of that character

class PairError(ValueError):   # str(e) is for the user
    code: str                  # unknown_pair | bad_name | name_taken | bad_character | bad_source |
                               # unreadable_save | no_pair | other_character
```

### 4.2 Methods

| Method | Returns | Notes |
|---|---|---|
| `list_pairs()` | `list[Pair]` | By name. Stats files outside `_lock` |
| `pair_state()` | `PairState` | Cached by `tick()`; no file IO. Safe on the UI thread |
| `create_pair(character, build=None, guide=None, name=None, activate=False)` | `Pair` | `character` may be typed. Default name: the character, then "<character> 2", ... |
| `rename_pair(pair_id, name)` | `Pair` | Trimmed, 1-60 characters, unique ignoring case |
| `set_pair_build(pair_id, build: SourceChoice \| None)` | `Pair` | None = captured gear only. The same source again is a no-op |
| `set_pair_guide(pair_id, guide: SourceChoice \| None)` | `Pair` | `kind` is `code` or `planner`. Clears `stage_pin` |
| `set_stage_pin(pin: int \| str \| None)` | `None` | Active pair. Replaces `set_setting("guide.stage_pin")` |
| `activate_pair(pair_id)` | `PairState` | §5.3. Already active: no-op |
| `confirm_playing()` | `PairState` | "I'm on the chosen character": clears `other_character` until the log says otherwise |
| `delete_pair(pair_id)` | `PairState` | §6 |
| `detected_characters()` | `list[DetectedCharacter]` | Known characters + roster names without a pair, last seen first. Preselect nothing |
| `list_build_sources()` | `list[SourceInfo]` | Saves (as `list_saves`), stored pasted codes (newest per `sha256`), `.build` files |
| `list_guide_sources()` | `list[SourceInfo]` | Stored guide codes, `.build` files |
| `sync_my_build()` | `str` | Imports the active pair's save. Same words: `updated`, `unchanged`, `none` |
| `my_build_folder()` | `Path \| None` | Unchanged |

- Call `create_pair`, `set_pair_build`, `set_pair_guide`, `sync_my_build` and the `list_*` methods **off the UI
  thread**: they read files or parse XML. Files are read and parsed before `_lock` is taken.
- A bad code raises `PobCodeError` as today. A failed call changes nothing in the DB.
- A pair's character is fixed. To change it, delete the pair and add another.
- `paste_pob_code` and `list_my_build_saves` stay as thin wrappers over the active pair until step 5, so the
  current UI keeps running between steps.

### 4.3 The three build kinds

| Kind | Worn gear | PoB numbers |
|---|---|---|
| `save`, `code` | Snapshot + captured gear (§2.2) | Yes |
| `planner` (.build) | Captured gear only: the file lists wanted items, not worn ones | No. Rough verdicts, composer code `incomplete`, as with gear alone today |
| None | Captured gear only | No, same |

### 4.4 Which guide applies

1. `guide_kind = 'code'`: the pasted guide.
2. `guide_kind = 'planner'`: the family containing `guide_path`. File gone: `state = "missing"` and **no** guide;
   do not fall back silently.
3. NULL: the build's own file when `build_kind = 'planner'`; else the `.build` the game lists for this character
   in `active_builds`; else the fallback snapshot. This is `choose_guide(files, pasted, pinned)` unchanged, with
   `pinned = guide_kind == 'code'`.

Match a `.build` by full path first, then by file name (`_same_file`, S:388).

### 4.5 Refused writes

| Call | No active pair | Other character in game |
|---|---|---|
| `capture_item` | `ok=False`, `reason_code="no_pair"` | `ok=False`, `reason_code="other_character"` |
| `mark_equipped`, `confirm_worn_replacement` | raise `PairError` (a `ValueError`, already caught at `ui/app.py:323, 334`) | same |
| `calibrate` | raises `EngineError` | raises `EngineError` |
| `set_quest` | raises `PairError` | allowed: the user is answering for the chosen character |
| `capture_begin` | returns None and stays off | same |

Checking an item during a mismatch still works, against the active pair, and writes nothing per character.

## 5. Who is playing, and switching

### 5.1 Tailer (`ingest/clientlog.py:138, 231`)

- `Tailer(..., any_level: bool = True)`. A level line passes if the name is own, or if `any_level`. Deaths and
  chat still need an own name.
- Services sets `any_level = not roster`. With a roster, strangers stay filtered, as today. Without one they are
  stored in `characters` with `own = 0`, so they can be offered, but they never count as "playing".

### 5.2 `core/playing.py` (new, pure, no DB)

`Playing.feed(kind, payload)`, `.current`, `.track(name)`, `.assume(name)`. A track has class, ascendancy, level,
act, zone and `confirmed_act`. Services feeds it own names only, from `_poll` and the start-up fold.

- **Signals** (level, death, own chat) name the current character.
- **Zone lines carry no name.** While a character is current they update its track at once.
- **When a signal names someone else**, the previous character's act and zone go back to their values at its own
  last signal, and the zones since then go to the new one.
- **After `log_opened`** nobody is current. Zones are held and given to whoever signals first.
- `confirmed_act` is the act at the character's last signal. `_autofill_quests` (S:1876) uses it instead of
  `_live.act`, because that path **writes** `quest_choices` rows.
- `status = "other_character"` when `current` is known and is not the pair's character.
- If `create_pair` makes a character newly own, rebuild `Playing` and `Replay` from the stored events once.
- The session death count becomes one per character.

### 5.3 `activate_pair`

Under `_lock`, with no file IO and no engine lock:

1. `BEGIN IMMEDIATE`; clear the old `active`, set the new one; `COMMIT`.
2. `_pair_gen += 1`. Load the pair row, build snapshot row and pasted guide. Run `_claim_placeholder` if due.
3. Reset `_stats`, `_stats_error`, `_last_card`, `_last_card_at`, `_worn_cache`, `_capture_skipped`; set
   `capture.active` to false.
4. Recompute `LiveState` and `PairState`; the next `tick()` returns True.

`set_pair_build`, `set_pair_guide` and `sync_my_build` on the **active** pair do steps 2 to 4, except that they
keep capture mode. Parsing the owner's three builds took 0.8 ms each, and 0.9 to 1.8 ms as a guide.

| Thing | On a switch |
|---|---|
| In-flight `check_item` | `CardResult` gains `pair_gen: int = 0`, set by `evaluate_item_text`. `check_item` compares it under `_lock` at the start and again before storing. If it differs: return the input card, store nothing, leave `_last_card` |
| In-flight stats | `_store_stats(xml, stats, gen)` and the error writes at S:927 and S:939 drop the result if `gen` is old. Same for `eval_nodes` (S:972) |
| `calibrate` | Takes `gen` first; if it changed after the refresh: `EngineError("You switched characters. Try again.")` |
| Loaded engine build | Untouched. It is keyed by the XML hash (S:857), so the next check loads the new build |
| Tree replay | Kept for all characters; only the name passed to `resolve` changes |
| Quests, gear, calibration | Read by the new `character_id` |
| `overlay_digest` | Unchanged: `_lock` only. It reads the pin and guide from memory, so one SELECT fewer |
| UI card cache | Frontend adds the pair id to the key, and on a switch cancels pending work and closes the card |

`tick()` replaces `_refresh_my_build` with one `stat` of the active save, compared with `build_mtime_ns`. It
returns True when `LiveState` **or** `PairState` changed.

## 6. Delete and edge cases

| Case | Behaviour |
|---|---|
| Delete a pair | Deletes the `tracked_pairs` row only. Character, captured gear, quests, calibrations, log and snapshots stay. Adding the character again brings them back; a pasted code is still selectable |
| Delete the active pair | Nothing is active. No other pair is chosen |
| Same character, two builds | Two rows, one `character_id`. Gear, quests, tree replay and calibrations are shared, because the character wears one set. Build, guide and stage pin are separate. §2.2 is applied per pair |
| Same name in another league | Neither Client.txt nor the DB says which league (`characters.league` is NULL in all rows), so one name is one character. Live level follows the last level line; old gear and quests remain until replaced |
| Two pairs share a save file | Each has its own snapshot and mtime. Syncing one doesn't change the other, which shows `changed` |
| Save renamed or deleted | `state = "missing"`. The last import keeps working. The user picks the file again; it is never searched for by name or date |
| Save changed | `state = "changed"`; Sync imports it |
| Save unreadable on Sync | `none`; the last import stays |
| Client.txt or Config.ini missing | Pairs still work. `playing` is None, so there is no mismatch |

## 7. Shared JSON

**No version bump.** `poecoach/2` keeps every key and type. `PairState` is not put into `LiveState` or the CLI
JSON, and nothing stored as JSON changes. The *meaning* of `status --json` `character` changes from "last in the
log" to "chosen", and it is null until one is chosen. Put that in the README.

CLI text when `character` is null: `No character chosen yet. Pick one in the poe-coach app.` Exit code stays 1.
There is no CLI switch command in this change. Fix the stale `poecoach/1` docstring at `tools.py:3`.

## 8. Steps

Order: 1 and 2 in parallel, then 3, 4, 5. No file belongs to two profiles. Don't open the owner's real DB with
the app between 1 and 3: imports made then would get `seq = 0`. Every step also runs
`uv run ruff check src tests` and `uv run ruff format --check src tests`.

### Step 1 · database · migration 0007 — built, not committed
Files: `storage/migrations/0007_tracked_pairs.sql`, `tests/storage/test_db.py`, `tests/storage/test_migrations.py`.
- Version assertions 6 to 7 (`test_db.py:25, 38, 39`; `test_migrations.py:39-273`).
- New tests: each row of §3.2; guide pinned and unpinned; `mybuild.mode = "file"` never read; JSON `null`
  settings; an old main (`own = 0`) + a newer own alt makes **no** pair; every old row unchanged; `seq` order,
  with a capture winning a tie; a second active pair refused.
- Verify: `uv run pytest -q tests/storage`

### Step 2 · backend · building blocks (additive only) — built, not committed
Files: `core/pairs.py` (types + SQL functions taking a connection), `core/playing.py`, `ingest/clientlog.py`,
`ingest/pobsaves.py` (add `read_save`, `save_mtime`), `tests/core/test_pairs.py`, `tests/core/test_playing.py`,
`tests/ingest/test_clientlog.py`, `tests/ingest/test_pobsaves.py`.
- Playing tests: zones roll back when another character signals; zones are held after `log_opened`; hideouts keep
  the act; `confirmed_act` moves only on a signal.
- Tailer tests: with own names and `any_level`, a stranger's level passes but not their death or chat.
- Verify: `uv run pytest -q tests/core/test_pairs.py tests/core/test_playing.py tests/ingest`. The pairs tests
  need step 1's file.

### Step 3 · backend · Services, tools and CLI — built, not committed
Files: `core/services.py`, `tools.py`, `cli/main.py`, `tests/core/*` (existing files), `tests/guide/test_quests.py`,
the CLI tests, README "Command line".
- Everything in §1 marked S:, and §4 to §7. Give the test fixtures an active `TestLich` pair.
- Tests that encode the old rule must change, not be deleted: placeholder capture and re-key
  (`test_capture.py:180-410`), newest-save modes (`test_services.py:477-513`), guide pin (`:617-642`), pins in one
  SELECT (`test_surfaces_services.py:317-326`).
- New tests:
  - **Owner's bug:** pair A active, then a level line for a new own character B. The active pair, `LiveState`,
    gear and quests don't change; status is `other_character`. Same after a restart.
  - A newer save elsewhere, or a change to the pair's own save, imports nothing.
  - Two pairs, one character: importing in one never deletes a capture or changes the other's slots.
  - An import hides only the slots it supplies; a later capture wins; removing the build shows captures again.
  - A pair with no PoB build: capture, slots, guide and digest work.
  - A switch during `check_item`, `refresh_build_stats` and `calibrate` stores nothing for either pair.
  - `activate_pair` and `overlay_digest` return while another thread holds `_engine_lock`.
  - Delete the active pair, re-add the character: gear and quests are back.
  - Placeholder claim: once only, clash losers kept.
  - Every refusal in §4.5, and `confirm_playing()`.
- Verify: `uv run pytest -q --ignore=tests/ui`, then `uv run pytest -q -m pob`, then `uv run pytest -q tests/ui`
  (the old UI must still start). Then open a **copy** of the owner's DB: expect `none_saved`, 5 detected
  characters and 3 codes.

### Step 4 · frontend · pair page, picker and mismatch line (needs the UI spec) — built, not committed
Files: `ui/my_build.py`, `ui/character.py`, `ui/app.py`, `ui/tray.py`, `ui/main_window.py`, `tests/ui/*`.
- Data: `pair_state()` on refresh; `list_pairs()`, `detected_characters()` and `list_*_sources()` when the page
  opens; all writes through the page's existing worker task.
- Must handle: the four statuses; `playing_pair_ids` empty or not; source `missing` and `changed`; busy; error.
- Also the owner's reported control heights and overlaps on this page, with geometry tests like
  `tests/ui/test_itemtip.py`.
- Tests: a switch drops a late card; two pairs of one character don't share cached verdicts; no `mybuild.mode`,
  `mybuild.file` or `guide.pinned` left in `ui/`.
- Verify: `uv run pytest -q tests/ui`, then ux-reviewer.

### Step 5 · backend · remove the old paths, update docs
Files: `core/services.py` (the two wrappers), `ingest/pobsaves.py` (`NEWEST`, `FILE`, `pick_save`, `SaveWatcher`),
`ingest/gearsource.py` (the no-`chosen` fallback), their tests, `docs/design/architecture.md:112, 192, 224`,
`docs/design/verdict-engine.md:217-218, 254-272, 366`, `docs/STATUS.md`.
- Verify: `uv run pytest -q`, and no match in `src` for `SaveWatcher|pick_save|mybuild\.mode|guide\.pinned`.

### Notes for the UI spec
The mock of 2026-12-21 23:24 fits this contract, with four points:
- Guide "None" means "use the guide the game lists for this character" (decision 2).
- The character can't be edited on a saved pair.
- `.build` as the build gives no PoB numbers.
- The mismatch line needs an action for `confirm_playing()` (decision 3).

## 9. Risks

- **A character switch shows late.** The log names a character only on a level-up, a death or the user's own chat.
  Until then its zones show under the active pair, then roll back. The rollback can also undo a real act change
  made since the pair's last signal; the next zone line corrects it.
- **Passive points in that same window** are credited to the previous character. The replay already does this
  today, and this plan doesn't change it.
- **No roster:** an unlisted alt can't be told from a party member, so there is no mismatch line until it is saved
  as a pair. The owner's three recent characters are already marked own.
- An older app version opening a version 7 DB still deletes captures on import. Don't downgrade.

## 10. Decisions for the owner

**All four accepted by the owner on 2026-12-21, using the recommended answers.**

1. **When you re-save the PoB file a pair uses, should the app load it by itself?** Recommended: no. It shows that
   the file changed and you press Sync, so a test build in PoB never replaces your real gear.
2. **If you don't choose a guide for a pair, should the app use the build guide that character has selected in
   the game?** Recommended: yes. It is your own choice in the game, and it is how guides work now.
3. **While the game shows a different character, should the app refuse to record worn gear?** Recommended: yes,
   with one button to say "I'm on the chosen character", because the log can be slow to notice a switch back.
4. **When you delete a pair, should the app keep that character's captured gear and quest answers?** Recommended:
   yes. Adding the character again brings them back.
