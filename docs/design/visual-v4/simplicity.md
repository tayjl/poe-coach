# Visual v4: simplicity pass (Character page first, then the card)

Target path: `docs/design/visual-v4/simplicity.md`. It was written to scratch because the designer profile
can't write into the repo.

Status: proposal, 2026-12-21. This sits on top of `spec-changes.md` and `qt-plan.md`. Where it disagrees with
them, this file wins (it carries the owner's new #1 rule in `.hermes.md`: visual simplicity, numbers and
short labels over prose, detail on demand). It changes no style. Stones, Vollkorn, the gilt-and-soot tokens,
frames and symbols all stay as they are. It changes **what is written** and **when**.

Mock: `simplicity-mock.html`. Open it by double-clicking. It has a Before/After toggle ("v4 plan" and
"Simplified"), a live word counter and four states (at rest, hover, pinned, card). URL parameters
`?mode=before&state=hover|pin` open a given state directly. Gear and stats come from
`tests/fixtures/pob/titan_2h.xml`, run through the real `parse_item`; the guide marks are made up. The mock is
built from `simplicity-mock.src.html` by `build_simplicity_mock.py`, which inlines the fonts, tokens, grain
and symbols from the approved `mock.html`.

---

## 0. What the owner sees today (measured, not guessed)

Word counts come from a probe that counts every visible label and button in `window.character` (title strip
excluded). A **word** (W) is a whitespace token with at least one letter and no digit, so "+178", "75%" and
"3 min" count 0, 0 and 1. Glyphs (◆ ▲ ✓) count 0. Item names count. Probe: titan_2h gear in Set 1,
1180×760, current uncommitted build (S5a done, old slot tiles).

| Surface | Today | Where the words come from |
|---|---|---|
| Character page at rest | **182 W** | 10 slot tiles = 95 W (each one shows slot label, "From PoB", name, "base · Rare", "— No guide"); the left column ≈ 50 W; the source stone 11 W; the toolbar 9 W |
| Click a slot | **+49 W, +16 lines** of raw item text in the well, plus a 22-word guide sentence | `SlotDetail` |
| The approved v4 plan once S5b is built (symbol cells, measured in the mock's "v4 plan" view) | **65 W** at rest | the cells drop the 95 W of tiles, but the stats column, toolbar and foot stay as built |
| Approved v4 tooltip (S5c as planned), hovering the Body Armour (mock "v4 plan" view) | **66 W**, 490 px tall (name, base, meta line, 8 mod sentences, 4 guide lines, hint) | `mock.src.html` `tipHTML` |
| Verdict card at rest (Ring 2 upgrade, PoB-checked) | **26 W**, 211 px tall. DPS and EHP are written twice (headline and lines). "UPGRADE" is in all caps. | `card.py` |

Item density, from the titan fixture: rare armour pieces carry 7 to 10 mod lines, and weapons carry 9. Of
the 88 mod lines on the 11 titan gear slots, **64 (73%)** fall into the 9 number categories in §3.2. Seven
are conditional "Bonded:" rune lines, and 17 are "other".

---

## 1. Principles and budgets

Each rule is measurable. §5 turns them into acceptance checks.

1. **At rest you see numbers and symbols, not sentences.**
   - The Character page at rest: **≤ 40 W** in total (today 182).
   - The left column ≤ 30 W, the gear toolbar ≤ 8 W, the doll **0 W**.
   - The card at rest: **≤ 12 W** (today 26).
2. **No sentence at rest.**
   - No visible text run longer than **6 words**, and no label longer than **3 words**.
   - Longer text belongs only in a pinned tip, a pinned card, a tooltip or a conditional warning. A conditional
     warning is ≤ 8 words.
3. **One row, one fact, number first.**
   - Rows read `number label`: "+178 life", "−35" after a bar, "▲ +6% EHP".
   - Numbers are 16 px SemiBold (tnum); labels are 13–14 px `BONE_2`.
   - Never write the same number twice on one surface.
4. **Three levels of detail, and a hard cap on each.**

   | Level | Trigger | Shows | Budget |
   |---|---|---|---|
   | Rest | — | symbols, rarity frames, ≤ 1 pip per cell, stat numbers | as in 1 |
   | Glance | hover or keyboard focus, after 120 ms | item name, ≤ 6 number chips, "+N more", 1 guide row | **≤ 12 W, ≤ 6 rows, ≤ 190 px tall** |
   | Detail | click or Enter (pin) | glance + all chips + the other mods as one-line game text + guide missing + actions | **≤ 45 W, ≤ 14 rows**; the raw item text stays hidden until **Game text** is pressed |

5. **Colour means a category, and one colour has one meaning** (§2).
   - At rest, text uses **≤ 4 neutral or state colours**: `BONE`, `BONE_2`, `BONE_3` and `WARN`.
   - Category colours appear **only on numbers, squares and bars, never on words**.
6. **Nothing is said in colour alone.**
   - Every colour has a partner: a label word, a sign (+ −), a glyph (▲ ▼ ✓ !), a shape (rarity frame, pip
     fill) or a position (a bar against the cap tick).
7. **No all caps anywhere.** Small caps (`smcp`) are allowed only at ≥ 16 px, as v4 already says. Guide stage
   labels from guide files ("EARLY ENDGAME") are shown in sentence case ("Early endgame").

---

## 2. Colour and category system (existing tokens only)

No new tokens. The table assigns each token **one** job.

| Category | Tokens | Used on | Never used on |
|---|---|---|---|
| Neutral value | `BONE` | every number without a category (DPS, EHP, armour, attributes, mana, spirit, damage) | — |
| Label | `BONE_2` | the word after or under a number, stone headings | numbers |
| Meta | `BONE_3` | source, age, version, "+N more" (pinned detail, tip and foot only) | the doll |
| Element | `FIRE` `COLD` `LIGHTNING` `CHAOS` | **resistance** numbers, their 6 px squares and bars | damage numbers (a damage number is `BONE` with the label "fire dmg"), words |
| Pool | `LIFE` `ES` | life and energy shield numbers and squares | mana (`BONE`; there is no mana token and we don't add one) |
| Better / done | `GOOD` | ▲ on a gain, ✓ pip, filled guide pips, the bar fill of upgrade and guide pick | numbers (the number keeps its category colour; only the glyph turns green) |
| Needs attention | `WARN` | the resist gap number "−35", ! pip, the "Missing:" line, ◆ conditional warnings | — |
| Worse | `BAD` | ▼ on a loss, the skip bar | numbers |
| Rarity | `R_*` (lit), `I_*` (ink) | slot frames and symbols, the item name in the tip header, the tip frame | numbers, chips, labels |
| Interaction | `EMBER`, `MOLTEN` | hover edge, the "Copy now" cue, the focus ring | data |
| Identity | `OXBLOOD`, `CRIMSON` | the name plate, primary buttons | data |

**Delta rule (card and any future deltas).** The sign glyph carries better or worse (▲ `GOOD`, ▼ `BAD`); the
number keeps its category colour. For example, "▲ +12% fire": the ▲ is green and the 12% is `FIRE`. This is
how one value can be both "fire" and "better" without the two meanings fighting.

**Known near-collisions.** These are resolved by **where** each colour is allowed, not by changing hex values:
- `R_RARE` #F2E274 against `LIGHTNING` #ECD866 and `WARN` #EBBE4E;
- `R_UNIQUE` #D38E58 against `FIRE` #F08A5D;
- `R_MAGIC` #8E9CFF against `ES` #8FB8F0.

Rarity colours appear only on frames and the one item name; element and pool colours appear only on numbers
that carry a label; `WARN` appears only with a − sign or the ! or ◆ glyph. Contrast on `BLOCK` (measured) is
fine for every one of them: `FIRE` 7.3, `COLD` 9.3, `LIGHTNING` 12.6, `CHAOS` 7.4, `LIFE` 5.6, `ES` 8.9,
`GOOD` 8.5, `WARN` 10.3, `BAD` 7.2 and `BONE_3` 5.5, all ≥ 4.5:1. On `BLOCK_TOP`, `LIFE` is 4.46 and `BONE_3` is
4.40, so neither may sit on `BLOCK_TOP` (the `BONE_3` rule already exists; `LIFE` is new).

---

## 3. The Character page

### 3.1 Slot cells (S5b): no item name at rest

No. **The item name does not show at rest.** The approved v4 doll already uses symbol-only cells; this pass
keeps that and tightens it:
- **At rest, a cell shows** its symbol in the rarity ink, a rarity frame (shape-coded: single or double line,
  square or cut corners), "?" for unknown, the bone nail when pinned, and at most **one pip**.
- **Pip rule (new and stricter than the mock):**
  - ✓ pip (`GOOD`) only when `marker_for` tone is `good` (it matches the guide).
  - ! pip (`WARN`) only when the tone is `warn` (0 guide mods, or the guide wants a different unique now).
  - Partial ("2 of 3"), "later", "no guide" and "not in guide" get **no pip**. The glance shows those.
  - On titan-like gear this leaves 0–3 pips on the doll, not one per slot.
- **Gone from the tile compared with today:** the slot label, the source word, the name, "base · rarity" and the
  marker text. That removes 95 W. The cell's accessible name keeps all of it ("Body Armour: Dire Curtain, Rare
  Ornate Plate, From PoB").
- **Toolbar:**
  - "Equipped" stays.
  - The tally "9 of 10 slots known" becomes **"9/10 known"** (1 W), with the full sentence as its tooltip and
    accessible name.
  - The "Weapon set" label is visually hidden at **all** widths (it stays the group's accessible name).
  - "Set 1 | Set 2" and "Copy your gear" stay.
- **Build source stone** (above the doll until S5b, `character.py:991-1010`, 11 W: "Lich build · Level 45 ·
  from a PoB2 save", Sync now, Change build source):
  - It goes away at rest.
  - The source and age move to the foot line (§3.5).
  - When the save is behind, the foot shows the warning row (§3.5) with **Sync now**.
  - **Change build source** stays on the My build screen (`my_build.py` already has it). See Q3.

### 3.2 The item tip (S5c): grouped number chips instead of mod sentences

**Glance (hover or focus)**, 268 px wide (narrower than 316 because sentences no longer need the room), rarity
frame as in v4. From top to bottom:

1. **Name**: 16 px SemiBold, rarity colour, centred, one line, elided (the full name in the accessible text).
   There is no base line and no meta line here, because the symbol and the frame already say what kind of
   item it is.
2. Rarity rule (as v4).
3. **Chips**: a 2-column grid of up to 6 chips, each `number label`.
   - The number is 16 px SemiBold, in its category colour (§2).
   - The label is 13 px `BONE_2`, lowercase, ≤ 2 words.
4. **"+N more"**: 12.5 px `BONE_3`, centred. Shown only when N > 0. It reads "+2 more".
5. **Guide row**: only when the slot has guide data. "Guide" (`BONE_2`), then pips, then "2/3".
   - Pips: 8 px squares; hit = filled `GOOD`, missing = 1 px `IRON` outline (shape, not just colour); at most
     5 pips, beyond that only the count.
   - For a unique target, the row is the short marker instead:
     - ✓ "Guide item" (`GOOD`);
     - ⏳ "Guide item at 40";
     - ! "Guide item now" (`WARN`);
     - ↻ "Guide moved on".
   - The full `marker_for` text stays for the pinned tip.

No hint text (today "Click or press Enter to pin", 6 W). The cell's thick hover frame, the pointer cursor and
the cell's accessible description ("Press Enter for details") carry it.

**Flasks and charms** have no chip categories (their lines are all "other"). Their glance is the name plus
**one** elided line of game text, the first one, and then "+N more".

**Chip categories.** The rules below are applied to `ParsedItem` mods (implicits, enchants, runes, explicits).
Values in a category are summed. "Bonded:" rune lines are conditional and are never summed. Chips come in the
order of the table. For weapons other than shields, Damage, Speed and Skills come first.

| Order | Category | Matches (mod text) | Chip | Number colour |
|---|---|---|---|---|
| 1 | Life | "+N to maximum Life", "N% increased maximum Life" | "+178 life", "+10% life" | `LIFE` |
| 2 | Energy shield | "+N to maximum Energy Shield", "N% increased Energy Shield" | "+34 ES" | `ES` |
| 3 | Resistances | `heuristic.resist_totals()` per element, in the order fire, cold, lightning, chaos | "+28% fire" | element |
| 4 | Defence | "+N to Armour / Evasion Rating", "N% increased Armour / Evasion Rating" | "+268 armour", "+110% armour" | `BONE` |
| 5 | Attributes | "+N to Strength / Dexterity / Intelligence / all Attributes" | "+31 str" | `BONE` |
| 6 | Pools | "+N to maximum Mana", "+N to Spirit" | "+116 mana" | `BONE` |
| 7 | Speed | movement, attack and cast speed (signed; "reduced" is minus) | "+35% move", "−10% atk speed" | `BONE` |
| 8 | Damage | "N% increased {Type} Damage", "Adds X to Y {Type} Damage" | "+177% phys dmg", "+53–91 phys dmg" | `BONE` |
| 9 | Skills | "+N to Level of all {X} Skills" | "+5 attack skills" | `BONE` |
| — | Other | everything else | counted in "+N more" | — |

This was run on real data with only the existing parsers (scratch `probe_chips.py`):

| Item | Mod lines | Glance chips (≤ 6) | +more |
|---|---|---|---|
| Dire Curtain (Ornate Plate) | 8 | +178 life · +28% fire · +22% chaos · +268 armour · +110% armour · +31 str | 2 |
| Beast Coil (Prismatic Ring) | 7 | +139 life · +10% fire · +10% cold · +45% lightning · +181 evasion · +27 str | 2 |
| Oblivion Visor (Paragon Greathelm) | 10 (2 bonded) | +96 life · +40% cold · +18% lightning · +132 armour · +30% armour · +29 str | 2 |
| Horror Barrier (Royal Tower Shield) | 8 | +173 life · +42% cold · +38% chaos · +187 armour · +103% armour · +29 str | 1 |
| Grim Blunt (Massive Greathammer) | 9 (1 bonded) | +177% phys dmg · +53–91 phys dmg · +10% atk speed · +5 attack skills | 2 |
| Pandemonium Locket (Heavy Belt) | 8 | +124 life · +41% fire · +40% lightning · +121 armour · +66 mana | 3 |
| Fixture 18, Beast Cord (Heavy Belt) | 4 | +52 life · +34 ES · +23% lightning · +31 str | 0 |
| Fixture 07, The Unborn Lich (unique staff) | 5 | +104% chaos dmg · +43 spirit | 3 |

Measured in the mock for all 14 Set 1 slots: every glance is ≤ 6 chip rows, **≤ 12 W** and **≤ 177 px**
tall. The worst case is Grim Blunt with a guide row: name 2 W, chip labels 8 W, "more" 1 W, "Guide" 1 W,
12 W in all. Lavianga's Spirits counts 13 W in the mock, but the mock counts the full text behind the elided
line; the Qt check counts the elided text.

Classifier notes:
- `Mod` has no tag field, so the table is regex over `Mod.text`.
- The advanced-copy tag headers are not needed.
- Unmatched lines are never lost: they are "+N more" at a glance and game text in detail.

**Detail (pinned)**: the same frame, with a ✕ top right ("Close item details"). From top to bottom:
1. Name, then a meta line, 12.5 px `BONE_3`: "Ornate Plate · From PoB · 3 min ago" or
   "· Captured 2 h ago". The base is omitted when it equals the name.
2. **All chips**, not capped at 6.
3. **Other**: each leftover mod as **one line of game text**, 13 px `BONE_2`, with its numbers in `BONE`
   SemiBold. Elided to one line; the full line is in the row's tooltip.
   - Bonded lines go last in `BONE_3`.
   - At most 6 lines, then "+N more in game text".
   - The order is implicit, rune, explicit, as in game.
4. **Guide**:
   - the pips row;
   - "Missing: Spirit, movement speed" in `WARN` (the guide's own words from `mods_missing`, comma-joined,
     one line, elided);
   - the `marker_for` sentence only for a unique target or a guide change.
   - Hits are not listed. The pips already count them, and the matching chips are on show above.
5. Buttons:
   - **Copy this slot**;
   - **Game text** (a checkable toggle; it shows the raw `item_text` in a `PIT` well, max 180 px, scrolls);
   - **Clear captured** (captured items only).
   - "Esc or click away to close" goes: ✕ and Esc remain, and the hint is the pinned dialog's accessible
     description.

Special bodies, rewritten to fit the budgets:

| Kind | Glance | Detail |
|---|---|---|
| Unknown | "Not known yet" + "Hover it in game, Ctrl+C" | adds **Copy this slot**, and the guide's priorities as chips without numbers ("life · fire res · move speed") |
| Empty | "Nothing equipped" | same + **Copy this slot** |
| Ghost (two-handed) | "Hammer of Faith" + "Two-handed: fills both hands" | same |

Placement, behaviour, keyboard handling and accessibility follow v4 (`qt-plan` S5c) unchanged. The smaller
tip makes the "never covers the stats column" check easier to pass.

### 3.3 Name plate and facts stone (S5a fix)

- **Plate sub line**:
  - "Titan · Level 96" (2 W). The base class "(Warrior)" moves to the plate's tooltip.
  - The **stage chip** shows the guide stage in sentence case, and is **hidden when it repeats the act**: guide
    stage "Act 3" with Facts Act 3 means no chip.
- **Facts**: the labels become "Act", "Zone", "Deaths". "Deaths this session" goes to the tooltip and the
  accessible name. Values are unchanged.

### 3.4 Stats stones (S5a is built; concrete cuts)

| # | Today (built) | After | W saved |
|---|---|---|---|
| 1 | Heading "Defences and damage" + aside "Checked by Path of Building" | **No heading** on this stone. The stone and its numbers are the category. PoB as the source is stated once, in the foot. | 8 |
| 2 | Big labels "{Skill} DPS", "Effective HP" | **"DPS"**, **"EHP"**. The skill name and "Effective HP" go to the tooltip and the accessible name. | 2–3 |
| 3 | Ledger of 4 rows (Life, Energy shield, Mana, Spirit), with squares | **One 4-up row**: number above, label below. "Life" and "ES" numbers in `LIFE` and `ES`, mana and spirit in `BONE`. No squares, because the number carries the colour. 4 rows of 21 px become one 38 px row. | 1 |
| 4 | Resist rows: square · "Fire" · "75%" · bar, then a line "35% under cap" | Same row, but the **value is in the element colour**. Under the cap, the row ends with **"! −35"** in `WARN` after the bar and no extra line. Accessible name: "Lightning 40%, 35% under cap". | 3 per gap |
| 5 | Aside "Act 3 penalty −20%" / "Act 3: no penalty" | **"−20% penalty"** when there is one, and **nothing** when there is none | 1–3 |
| 6 | Attributes stone: heading + 3 ledger rows | **No heading**, one 3-up row "Str / Dex / Int" (the PoE abbreviations, with the full words as accessible names) | 1 |
| 7 | Foot: "Gear: 0 captured · 10 from pob · 0 unknown" | **Gone.** The source of each item is in its pinned tip, unknowns show "?" on the doll, and the tally is in the toolbar. | 5 |
| 8 | Foot: "Path of Building 0.12.2 · Passive tree 0.3 · 3 min ago" | **"PoB · 3 min ago"** (12.5 `BONE_3`). The full versions go to the tooltip. "Old 0.5 tree" chip unchanged (only when it applies). | 4 |
| 9 | `ENGINE_OFF` "◆ Exact numbers are off. Go to Settings → Engine to download." (11 W) | **"◆ No PoB numbers · Settings → Engine"** (5 W, `WARN`). The long sentence goes to the tooltip. | 6 |
| 10 | `NUDGE` "Numbers look off? Compare with your character panel (1 min)" | It becomes the **tooltip of "Compare with game"**. | 8 |
| 11 | `CHECKING` "Checking with PoB…" | The big numbers show "…" in `BONE_3`, and the foot line reads "PoB · checking". | 2 |

Height falls by about 130 px (ledger −46, attribute heading and rows −48, gap lines −19 each, the foot line
−16). **The left column then fits at 960×640 without scrolling** at rest (estimate: 522 px of 596). Today it
scrolls there.

### 3.5 Foot stone

- **Row**: **Compare with game** · **Quests**.
- **Line**: "PoB · 3 min ago" plus the "Old 0.5 tree" chip when it applies.
- **Behind (conditional)**: replaces the line with "◆ PoB save 6 levels behind" (`WARN`, 5 W) and **Sync now**
  (primary) on the row. Today's "sync in PoB2 for current gear" goes to the tooltip.

Left column at rest after the pass, with the titan data:
- plate 3 W;
- facts 4–5 W;
- defence 6 W;
- resistances 5 W;
- attributes 3 W;
- foot 7 W.

That is **28–29 W** (budget 30). With the toolbar's 6–7 W, the page holds about 36 W (budget 40). The mock's
counter measures **37 W** at rest. Hover adds a 10 W glance (177 px tall), and pinning shows 32 W (299 px).
Compare the "v4 plan" view: 65 W at rest, and a 66 W, 490 px tooltip.

---

## 4. The verdict card (S6 fix)

Today, with a Ring 2 upgrade (26 W, 211 px):
- the bar "▲ UPGRADE · Ring 2";
- the headline "+4% DPS · EHP +6%";
- 4 lines: "vs your Ring 2: Eagle Loop (Rare)", "DPS +4% · EHP +6% · Life +22", "Closes your 12% fire gap",
  "Guide: not listed for rings";
- a "Corrupted" chip;
- the footer "PoB-checked · ACT …" with Pinned and ✕.

After (≤ 12 W, ≤ 5 rows, ≤ 170 px; the mock measures 11 W and 161 px):

1. **Bar**: verdict word in **sentence case with small caps**: "▲ Upgrade", "★ Guide pick", "⏳ Keep for later",
   "◆ Sidegrade", "◆ Fix resists", "▼ Skip", "? No verdict". Plain states: "? Can't read item", "⋯ Checking",
   "? No item". Then the slot. The colour fill is unchanged (R8).
2. **Delta chips**, one row (wrapping to two at most), from existing `Verdict` fields:
   - `dps_pct` → "▲ +4% DPS";
   - `ehp_pct` → "▲ +6% EHP";
   - `life` → "▲ +22 life" (number in `LIFE`);
   - `es` → "+N ES" (number in `ES`).
   - Zero or None is hidden. The glyph is ▲ `GOOD` or ▼ `BAD`, and the number takes its category colour (§2).
     There is no separate "headline" and no numbers line: each number appears once.
3. **Resist gap chip** (only when `res_gaps` changes):
   - "◆ 12 → 0 fire gap": the ◆ is `GOOD` when it closes or narrows and `WARN` when it opens; the 12 and 0 are
     in `FIRE`.
   - At most 2 elements, the largest first.
4. **Chips**: at most **2** ("Corrupted", "Needs level 70", "Build-enabler"), each ≤ 3 W. No chip may repeat
   a row (e.g. no "Needs level" chip together with the "Needs level" line).
5. **Reason**: **one line**, only when there are **no** delta chips (rough method, skip by rarity, a skill PoB
   can't value). Elided to one line, with the full text in the tooltip.
6. **Footer**:
   - "PoB" or "Rough" (ROUGH_TIP as tooltip, as today);
   - the stage in sentence case;
   - Pin and ✕.
   - Gone: the gear mix ("gear 1h") and the "Guide pick" repeat.
7. **Pinned = details.** Pinning (already there for "keep it open") also unfolds `view.lines` under the chips,
   at 13 px `BONE_2`, ≤ 4 lines. That is the "vs your Ring 2: Eagle Loop (Rare)" line, the guide line and the
   level line. "Replace" and "I'm wearing this" stay where they are today.
8. **NO_GUIDE_INFO** (2 sentences) is removed from the body. The footer stage slot reads "No guide", with that
   sentence as its tooltip.

The rest budget for this example comes to 11 W:
- Upgrade, Ring (2);
- DPS, EHP, life (3);
- fire gap (2);
- Corrupted (1);
- PoB (1);
- Act (1);
- Pin (1).

---

## 5. Edits to `qt-plan.md`

Add a shared test helper first. It is used by every step below:
- `tests/ui/words.py`: `visible_words(widget) -> list[str]`. It uses the W definition in §0 and collects
  visible `QLabel` and `QAbstractButton` text in the widget tree, ignoring accessible-only text.
- A fixture loader in `tests/ui/conftest.py` builds `SlotView`s from `titan_2h.xml` with `parse_item` and
  `normalise_pob_item`. The scratch probe `probe_words.py` shows the pattern.

### S5a-fix (`ui/character.py`, built code)

Edits:
- 3.3 plate and facts;
- 3.4 rows 1–11;
- 3.5 foot.
- Drop the build source stone from the right column (`character.py:991-1010`). Its `build`, `sync_button` and
  `behind` move to the foot's behind state.
- Keep the existing names that tests use (`view.sync_button`, `view.behind`) and re-point them.

Acceptance:
- `visible_words(view.left_scroll)` **≤ 30** at 1180×760 with titan gear, guide loaded, up to date and engine on.
- Left scroll maximum **== 0 at 960×640** (native title bar) at rest. The capture banner is exempt.
- Every visible `QLabel` whose colour is one of `FIRE COLD LIGHTNING CHAOS LIFE ES` has text matching
  `^[−+]?[\d,.]+%?$` (the category colour sits only on numbers).
- No visible label has > 6 words. No label text is all-caps (`text == text.upper()` with ≥ 2 letters fails),
  apart from "DPS", "EHP", "ES" and "PoB".
- The "Defences and damage" and "Attributes" headings are absent. "Resistances" is present.
- Gap row: with lightning 40%, a label "−35" exists in `WARN`, there is no "under cap" label, and the
  accessible name contains "35% under cap".

### S5b (`ui/paperdoll.py`, new)

Edits:
- The cells as v4.
- The pip rule from 3.1: ✓ only for tone `good`, ! only for tone `warn`.
- Tally "9/10 known".
- "Weapon set" visually hidden at all widths.

Acceptance:
- `visible_words(view.doll_area)` **== 0** at rest.
- Pips equal the number of good or warn markers exactly (test it with one of each plus one partial, which must
  get no pip).
- `visible_words(toolbar)` **≤ 8**.
- The page total `visible_words(view)` **≤ 40** at 1180×760.

### S5c (`ui/itemtip.py`, new, and `core/glance.py`, new)

Edits:
- New pure `core/glance.py` (no Qt). It provides:
  - `Chip(value: str, label: str, category: str)`;
  - `Glance(chips, other, bonded)`;
  - `item_glance(item_text, slot) -> Glance`, using the table in 3.2. It builds on `parse_item`,
    `resist_totals` and a regex table.
- `Services.item_glance(view)`, cached by `item_text`, is the UI's only entry point (layer rule).
- No change to `models.py` or the schema.
- `ItemTip` follows 3.2: glance, detail and the special bodies.

Acceptance:
- **`core` tests**: `item_glance` on titan Body Armour, Ring 1, Helmet, Weapon 1 and Weapon 2, plus item
  fixtures 01, 11, 14, 15, 18 and 07, returns exactly the chips in the 3.2 table. "Bonded:" lines are never
  summed. The "reduced" sign gives "−10% atk speed" on The Hammer of Faith.
- **Glance**:
  - `visible_words(tip)` **≤ 12**;
  - **≤ 6** chips;
  - height **≤ 190 px**;
  - no mod sentence (no visible label contains "to maximum", "increased" or "Resistance").
  - Checked for every titan slot.
- **Detail**:
  - `visible_words(tip)` **≤ 45**;
  - **≤ 14** rows;
  - the raw-text well is hidden until **Game text** is checked;
  - "Missing:" is one line.
- The v4 S5c placement checks still apply: 0 tip rectangles intersect the stats column, and the own-slot cover
  is 0 at 1180.

### S6-fix (`ui/card.py`, built code)

Edits:
- 4.1–4.8.
- WORDS and PLAIN_STATES in sentence case (smcp in QSS for the bar label).
- `headline` becomes the chip row.
- `lines_label` is shown only when pinned.
- `reason_label` is shown only without delta chips, one line.
- `info_label` is removed.
- MAX_CHIPS = 2.

Acceptance:
- With the Ring 2 example (lines from `decide.py`, PoB, +4% DPS, +6% EHP, +22 life, fire gap 12 → 0,
  Corrupted), unpinned:
  - `visible_words(card)` **≤ 12**;
  - height **≤ 170 px** (today 211);
  - each number shows once (no value string appears in two labels).
- When pinned: ≤ 35 W, and the "vs your Ring 2" line is visible.
- No all-caps label.
- The fallback (rough, no deltas) shows exactly one reason line.
- The existing `test_card.py` text asserts on "UPGRADE" and similar must be updated in the same step.

S7a/S7b (the strip) are untouched by this pass.

---

## 6. Data: what exists and what would be new

| Need | Source | Status |
|---|---|---|
| Name, base, rarity, source, age | `SlotView` | exists |
| Mod lines, rune/implicit/explicit split, Bonded | `parse_item(SlotView.item_text)` | exists |
| Per-element resist sums | `calc.heuristic.resist_totals` | exists |
| Chip categories | regex table (3.2) in a new `core/glance.py` | **new code, no new data** |
| Guide pips | `len(mods_hit)`, `len(mods_missing)` | exists |
| Unique target marker | `SlotView.guide` + `marker_for` | exists |
| Card deltas | `Verdict.dps_pct`, `ehp_pct`, `life`, `es`, `res_gaps`, `res_deltas` | exists |
| "What this slot is worth" (DPS or EHP lost if you took it off) | a PoB calc per slot with the item removed | **does not exist**. It would be the single best number for a cell, but it costs one PoB call per slot. Not in this pass (Q5). |
| Mod tags from advanced copy ("Elemental, Fire, Resistance") | `ParsedItem` drops them | not needed; the regex table covers 73% of lines, and the rest are "more" |

---

## 7. Leave alone

- Tokens, fonts, painters and symbols (S1–S3).
- Stone geometry, frame shapes and tip placement.
- The capture banner flow.
- Card edges, timing and dismissal.
- Pin behaviour, apart from unfolding details.
- The title strip (S7a is in progress elsewhere).

---

## 8. Open questions for the owner (with the default I'd build)

**Owner decision (2026-12-21): all five defaults accepted.**

1. **Item names on the doll at rest?** Default: **none**. Names appear on hover. An optional "Show names" setting
   could come later if you miss them.
2. **Glance chip cap: 6, or 4?** Default **6**. Four hides a resist on most rings (Ring 2 has 4 resists plus
   life). Six keeps each glance ≤ 190 px.
3. **"Change build source" on the Character page?** Default: **only in the behind warning**. Otherwise it lives
   on My build. Sync now appears only when you're behind.
4. **Abbreviations "EHP", "ES", "str/dex/int", "atk speed", "phys dmg"?** Default: **yes**. These are the game's
   own terms, the full words are in tooltips and screen-reader names, and they save about 10 W.
5. **Should a per-slot PoB value ("this ring is worth 9% of your EHP") come next?** Default: **not now**. It
   needs one PoB calc per slot. Ship the simple chips first and revisit it if the glance still feels like
   reading.
