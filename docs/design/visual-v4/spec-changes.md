# poe-coach visual v4 "Cold stone, hot iron, knife-cut marks": changes to v3 `spec.md` for the Qt build

Stage B item 8 (BRIEF.md §8). Section by section, what changes in `visual-v3/spec.md`. Anything not listed
here stays as v3 says (strings in §4 and §7, keys, accessible names, layer rules, the step tests).
Owner decisions from the Stage A review override the brief where they differ and are marked **[owner]**.

## §0 What changes and why
Replace the "Cinder Keep" direction with v4: a relief-print armoury inventory in a dungeon. Cold stone
masonry (BLOCK stones, PIT joints), hot iron accents (EMBER, MOLTEN), one oxblood mass (the name plate),
knife-cut symbols. No glows, gradients, rounded corners, lozenges, corner ticks, niche, masonry wallpaper.

## §1 Tokens
Replace every value with `contrast_v4.py` (94 pairs, 0 fail; see `contrast-report.txt`). New names:
PIT, GROUND, BLOCK, BLOCK_HI, BLOCK_TOP, EDGE_LIGHT, IRON_DIM, IRON, BONE, BONE_2, BONE_3, OXBLOOD,
CRIMSON, COOLED, EMBER, MOLTEN, GOOD, WARN, BAD, rarity lit `R_*` and resting ink `I_*`, FIRE…ES.
Drop `GILT*`, `NEUTRAL`, `SUNK`, `RULE`, `FOCUS` (focus is MOLTEN). Test: port `contrast_v4.py` pairs.
**v4c:** when porting, the pair "decor IRON_DIM empty-slot frame + ghost on PIT" splits in two: the empty and
ghost **frame** is IRON on PIT, 4.53:1, minimum 3.0 (non-text UI, the slot is a focusable button); the
empty **symbol** stays IRON_DIM on PIT, 1.73:1, decor. IRON on BLOCK (lit well) is 4.06:1.

## §2 Typography **[owner: setting A]**
One family: Vollkorn (OFL 1.1, `fonts/OFL-vollkorn.txt`). Ship `Vollkorn-Regular.ttf`, `-Medium.ttf`,
`-SemiBold.ttf` (1.09 MB; Latin subset optional at build time). Drop Grenze, Grenze Gotisch, Ysabeau.
Small caps via `QFont.setFeature(QFont.Tag("smcp"), 1)` (PySide6 6.12.1 in the repo env has it), for
words only. Every number uses Regular or SemiBold with `lnum` + `tnum` set and no `smcp` (the SC face has
no tnum). Sizes: name 28/32 SemiBold; tabs 18 smcp Medium +0.06em; headings 16–19 smcp SemiBold +0.05em;
big numbers 30/32 SemiBold; ledger value 16 SemiBold; label 14 Regular BONE_2; body 14/20; small 12.5/16
BONE_3. Nothing under 12 px; no smcp under 16 px. Fontin stays unbundled.

## §3 Window and title strip
Strip 44 px GROUND with the grain tile; seam 2 px COOLED along the bottom; the selected tab's seam
segment is EMBER (tab width = word + 14 px each side). Star button 50×44 with the 24 px star (§8),
wordmark "poe-coach" 16 px smcp Medium BONE_2. Tabs centred on the window, 18 px smcp; selected BONE
SemiBold, others BONE_2 Medium; hover BONE + IRON seam segment; focus a 2 px MOLTEN ring inset 4 px.
Status text 13 px BONE_2 with a 6 px square pip (GOOD reading, WARN problem, IRON paused); window buttons
46×44 with 1 px line glyphs, hover BLOCK_HI, Close hover BAD with PIT glyph. Below 1040 px hide the
wordmark, below 1000 px hide the status text (the pip keeps the name). Native mode: unchanged rules, strip
40 px. Strings: v3 §3 unchanged.
**v4c:** tab widths and the tab row's left edge are whole pixels (round each tab width up, then centre the
row with a rounded left edge), so no two tab boxes share a fraction of a pixel; Qt does this by itself
with integer geometry, do not centre with a fractional offset. Keys on the tablist: Left / Right move and
select (wrapping), **Home** selects the first tab (Character), **End** the last (Settings).

## §4 The Character page
Masonry: 8 px outer margin, 4 px PIT joints, stones BLOCK with a 1 px EDGE_LIGHT top and left edge,
square corners. Left column `clamp(356, 37.5%·W − 70.5, 440)` px (372 at 1180), scrolls when it must.
Left stones pad 6/11/7/10 px (top/right/bottom/left; tightened from 7/14/8/13 so "Defences and damage"
+ gouge + "Checked by Path of Building"). Qt measurement: that heading + aside needs 377 px vs 350 px available (Qt letter-spacing differs from CSS), so the aside wraps under the heading when it doesn't fit. Ledger rows 21 px with a 1 px IRON_DIM rule.
**Name plate [owner]**: OXBLOOD, 84 px, 1 px CRIMSON top and left edge everywhere the plate appears,
bottom edge cut to the fixed `CUT` points (0–3 px, static); name 28 px BONE, one line (**v4c long-name
rule:** a name wider than the plate ends in "…" (`QFontMetrics.elidedText(..., Qt.ElideRight, width)`)
and the plate's tooltip and accessible description give the full name; when elided the plate takes
keyboard focus (`Qt.TabFocus`) and shows the same tooltip on focus, not only on hover (ux-review-2 I1);
a name that fits has no tooltip;
the plate stays 84 px; try it in the mock with `?name=Vesperine%20of%20the%20Drowned%20Choir`);
sub line 14 px BONE_2 plus
the stage chip (BLOCK_TOP, 1 px IRON_DIM edge). Block heading: smcp heading, then a gouge rule (2 px IRON,
tapering to a point, `QPainterPath` fill), then the aside 12.5 px BONE_3; the aside wraps under the
heading when the column is too narrow (960 px). Buttons BLOCK_HI + 1 px IRON edge, hover EMBER edge,
pressed PIT; primary OXBLOOD + CRIMSON edge; segment pressed = primary colours. Resistance bars: PIT
track 6 px, element fill, 1 px BONE_3 cap tick at 75%; the "14% under cap" line in WARN text (no shape
bullet). Right: toolbar stone 44 px, then the GROUND tray with grain, doll directly on it (no niche).
Strings: v3 §4 unchanged.

**v4c, capture mode [owner-approved]:** the left column must not scroll at 1180×760 in any
state, and the capture banner (76 px) did not fit (43 px over with the custom strip, 71 px with the
native caption). While a capture is running the column **hides two things**, and they come back as soon
as the capture ends:
1. the **Facts stone** (Act, Zone, Deaths this session; 52 px + 4 px joint). The banner takes its place
   directly under the name plate. Why: during a capture the user is in the game copying items, the
   facts do not change, and the Act is still in the plate's stage chip.
2. the **foot's version line** ("Path of Building … · Passive tree … · … ago", ~22 px with its margin),
   and the button row above it drops its bottom margin. Why: it is reference text, not a control.
Measured result (`check-mock-v4c.txt` §1): 0 overflow in all five states with both title bar modes in
Chromium and Firefox; capture keeps 35 px spare (custom) and 7 px (native) under the foot, the foot
buttons keep 14 px for their focus ring. Other states are unchanged (spare 33 / 5 px). At 960×640 the
column still scrolls (103 / 131 px, capture 101 / 129 px), as allowed. Qt: `FactsStone.setVisible(not
capturing)` and `foot.version.setVisible(not capturing)` in the same slot that shows the banner.

## §5 Paper doll
Unit table unchanged. Scale `s = min((trayW−32)/768, (trayH−32)/676, 66/78)`: cell 66 px at 1180×760,
56.06 at 960×640 (54.46 with the native caption). Slot well PIT at rest, BLOCK when lit. Frames are
filled rings, never strokes: Normal single square, Magic single with 5 px cut corners, Rare double
(line, 2 px gap, line) square, Unique double cut; 1 px at rest, 2 px lit, in the rarity's lit colour.
Empty: **IRON frame (v4c, was IRON_DIM, 1.73:1 → 4.53:1)** and IRON_DIM ghost ink at rest, so the
empty slot stays quiet (dim symbol, 1 px frame, PIT well); hover and focus light it as before (BLOCK well,
2 px IRON frame). **v4c Charm positions** in the unit table: Charm 1 x 296, Charm 2 x 394 (were 304 and
382, touching); the 20-unit gap is the Helmet–Body gap (17 px at cell 66, 14 px at 960), so 2 px focus
rings at 2 px offset never meet. Smallest gap between any two slots now 12 px (10 at 960; Gloves–Flask 1). Unknown: dashed IRON frame (4 on, 3 off) and the cut
question-mark symbol at 40% of a cell, bottom right, BONE_3. Capture target: dashed 2 px EMBER frame and
"Copy now" in EMBER. Pinned: a 6 px BONE square nail top right (shape, not only colour). Guide pip: 17 px
BLOCK_TOP square bottom left with the 16 px `mark-tick` / `mark-warn` in BONE. Legend: none.

## §6 Item symbols
Replace the 25 + 5 v3 glyphs with the 25 hand-written v4 symbols in `visual-v4/symbols/` (path only,
white fills, `fill-opacity="0.5"` shade planes) plus `mark-tick.svg` and `mark-warn.svg`. The ✓/✕/• and
"◆" pictographs are dropped. Tint: render with `QSvgRenderer` into ARGB, then `CompositionMode_SourceIn`
fill with `I_*` (rest) or `R_*` (lit); empty and ghost use IRON_DIM / IRON. Checks to port into
`tests/ui/test_art.py`: `check_symbols_v4b.py` (whitelist, 0.5 grid, vertices, pieces, cuts 2–6 at
1.75–3.5 units, coverage 15–55%, 8–55% on 96×192 **[owner]**, shade ≤ 25%, mirror ≥ 0.15, pairs ≤ 0.6).

## §7 Tooltip
`ItemTip(QFrame)` as v3. Width 316, PIT body, 1 px rarity frame inset 3 px (same frame code as the
slot; Magic and Unique have 7 px cut corners via a polygon mask), no shadow. Name 18 px smcp in the
rarity lit colour, base 14 px, meta 12.5 px BONE_2, rules are 2 px tapered bars in the rarity colour,
mod lines 14 px in R_MAGIC, "Your guide" heading 16 px smcp; "you have it" lines GOOD with `mark-tick`,
"not on this item" lines WARN with `mark-warn`. Close button 28×28, 1 px EMBER edge on hover.
Dwell 120 ms, keys and strings: v3 §7 unchanged. Esc and the close button return focus to the
cell **without** reopening its hover tip.
**v4c placement (replaces v3 §7 placement):** the tip never covers the stats column; it is kept inside
the gear tray with an 8 px margin. Try in order, 10 px from the slot: left of the slot (top edges
aligned, clamped into the tray), right of it, under it (centred), over it (centred). Take the first
that fits the tray whole. If none fits (small windows), clamp each try into the tray and take the one
that covers the least of the slot, never covering a pinned slot's nail. Measured (`check-mock-v4c.txt`
§2, every slot hovered and pinned, both sets): 0 tips over the stats column at 1180×760 and 960×640;
none covers its own slot at 1180; at 960 pinned Body Armour covers 11% (18% native) and pinned Helmet
12% (native) of its own slot, the nail always visible. Accepted: the slot stays identified by its frame
and nail, and Esc closes the tip.

## §8 Star (app, taskbar, tray) **[owner]**
Rowel of six, uniform: six identical points at 60°, one straight up, PIT rim, two facets per point (lit
EMBER on the upper three, CRIMSON on the lower three; shade OXBLOOD), pierced PIT centre. Hand-fitted
drawings `star-16/24/32.svg`, 16 px drawing used for 16 and 20, 24 for 24, 32 for 32 and up.
**v4c whole-pixel rims** (every vertex an integer, so the 16 and 24 px stars render crisp; same for the
`-paused` and `-core` files):
- 16 **[owner: thin points]**: `M8 0 L9 6 L15 4 L10 8 L15 12 L9 10 L8 16 L7 10 L1 12 L6 8 L1 4 L7 6 Z`
  in `star-16`, `star-paused-16` and `star-core-16`; facets and pierce unchanged (already whole pixels;
  their inner corners now sit on the rim valleys). Tips r 8.00–8.06 at 0/60.3/119.7°, valleys r 2.00
  (sides) / 2.24 (diagonals), inner/outer ratio **0.268** in all three variants (the 0.465 interim snap
  is dropped). Measured at real size (`star16-check-v4c.txt`, QSvgRenderer): one piece of colour, no
  point breaks off; pierce shows at 16 and 20 px (4 PIT centre pixels, 12/12 lit ring, 5.29:1 at 16 px,
  3.82:1 at 20 px). **But the outer tips fade at 16 px:** pixels at ≥ 50% alpha reach r 5.1 of 8 (64%;
  the 0.465 rim reached 7.4, 92%), the outer tip pixels peak at alpha 65 (top and bottom points) and 122
  (the four side points), and the PIT rim is gone except the pierce (4 PIT pixels, was 44). The top
  and bottom points read about 0.6 px shorter than the side four. At 20 px: 74% reach, tip alpha 112 / 200.
- 24: `M12 0 L14 8 L22 6 L16 12 L22 18 L14 16 L12 24 L10 16 L2 18 L8 12 L2 6 L10 8 Z` (now spans 0–24,
  was 1–23); facets and the pierced hexagon `M13 10 L14 12 L13 14 L11 14 L10 12 L11 10 Z` snapped too.
  Tips r 11.66–12.00 at 0/59/121°, valleys 4.00–4.47, ratio 0.366.
- 32 unchanged (0.392). Containment and whitelist checks pass (`star_inside_v4b.py`, `sheets-qt-report.txt`). Paused: IRON / IRON_DIM. Problem: the live star
plus the WARN badge (v3 §8 rule). The EMBER-core alternate (`star-core-*`) is kept on the icon sheet only.

## §9 Motion
Unchanged: weapon-set swap 140 ms once (`QVariantAnimation`, `DeleteWhenStopped`), everything else
instant, off with reduce motion. Measured in the mock: 0 running animations at rest and 400 ms after a
swap, in Chromium and Firefox.

**Idle test** (`tests/ui/test_idle.py`, offscreen): show `MainWindow` at 1180×760 with the sample
build, wait 2 s, then for 5 s count (a) `QAbstractAnimation` objects in state Running under `ui/`
(must be 0), (b) active `QTimer` children of `ui/` widgets other than the existing pollers (must be 0),
(c) `QEvent.Paint` events on the main window tree via an event filter (must be 0). Repeat after one
set swap (wait 300 ms, then the same 5 s window).

## §10 Resource cost (replaces v3 §10)
- Symbol pixmaps, ARGB32, one per slot at rest plus at most two lit (hover and focus or pin) plus the
  two Set 2 weapons when shown: 14 + 2 + 2 = **18 pixmaps** at most. 45 doll cells at 66 px:
  rest 0.78 MB, lit 0.28 MB, Set 2 0.28 MB = **1.34 MB at 100%**, **5.37 MB at 200%** (rest 3.14,
  lit 1.12, Set 2 1.12). Keyed by (symbol, size, colour, dpr); drop on DPI change and on resize.
- Grain: one 96×96 tile, 36 KB, made once (seeded, deterministic).
- Star: rendered per requested icon size by `QSvgRenderer`; seven sizes × three states ≈ 0.9 MB if all
  are prebuilt, most of it the 256 px images, so build them on request.
- Fonts: 3 static TTFs, 1.09 MB on disk.
- No niche pixmap, no masonry tile (v3's 2.2 MB tile is gone), no shaders, no timers while idle.

## §11 Accessibility
Shapes for every colour cue: rarity frame code (single/double, square/cut), pinned nail, dashed Unknown
frame plus "?" symbol, EMBER seam under the selected tab plus SemiBold weight, guide marks plus words,
"14% under cap" as text. Focus ring 2 px MOLTEN, square, painted on keyboard focus reasons only.
Accessible names as v3 (mock: "Boots: not known yet, Unknown, copy it now" while capturing;
"Weapon 2 (Set 2): taken by Ashen Staff (two-handed)"). High contrast: skip the grain, keep fills.
**v4c:** empty and ghost slot frames reach 4.53:1 (§5); tablist Home / End (§3); slot focus rings never
overlap a neighbour (§5); tips never hide the stats (§7); a cut name keeps its full text as tooltip (§4).

## §12 Implementation steps (changes only)
1. Tokens and fonts: v4 tokens; `BODY_FAMILY = HEADING_FAMILY = "Vollkorn"`, smcp via feature; three
   TTFs + `OFL-vollkorn.txt`; NOTICE updated.
2. Ornament: remove lozenge, corners, masonry, niche; **new** `paint_gouge(painter, rect)`,
   `paint_frame(painter, rect, rarity, lit)`, `grain_tile(seed)`, `plate_path(rect)` (CUT points).
3. Art: the 25 v4 symbols + 2 marks + 9 stars in `ui/art/`; `glyph_pixmap` tints with SourceIn.
4. Item class helper: unchanged.
5. Chrome and strip: as v3 with the §3 changes.
6. Paper doll: as v3 without the niche and legend; `SlotCell` paints frames from `paint_frame`.
7. Motion: unchanged, plus the idle test above.
8. **v4c tests:** port `check_mock_v4c.py` §1–§5 as `tests/ui/test_layout.py`: left column
   `verticalScrollBar().maximum() == 0` at 1180×760 for default, Set 2, pinned, hover and capture, custom
   and native frame; every tip rect outside the left column and inside the tray; slot gap ≥ 8 px; tab
   geometry integer and non-overlapping; Home / End on the tab bar; elided name has a tooltip.

## Placeholder copy (not final, do not ship as written)
Everything below is sample text in the mock and stays placeholder until the owner supplies the words or
the app fills real data: the stage chip "Act 3"; the tooltip mod lines; the sample item names (including
"Ashen Staff" and the long test name "Vesperine of the Drowned Choir"); the guide filler lines; the
character name and sub line; the Facts values (Act, "The Drowned City", deaths); the versions "Path of
Building 0.12.2" and "Passive tree 0.3"; "3 min ago"; the tally counts and the capture count "9 of 12".

## v4c fix round (from `ux-review-1.md`)
1. Capture overflow at 1180×760 → Facts stone and version line hidden while capturing (§4, **owner-approved**).
2. Tips over the stats → tray-only placement rule (§7).
3. Empty frame 1.73:1 → IRON frame 4.53:1 (§1, §5).
4. Tablist End key → Home / End (§3).
5. Charms touching → x 296 / 394, 17 px gap (§5).
6. Firefox tab overlap 0.017 px → whole-pixel tabs (§3).
7. Half-pixel star valleys → integer rims at 16 (owner: thin points, 0.268) and 24 (0.366) (§8).
8. `.plate .name` overflow → ellipsis + full-name tooltip (§4).
Measurements: `check-mock-v4c.txt` (`check_mock_v4c.py`), screenshots `shots/chromium-*` and
`shots/firefox-*-default.png`, star sheets `sheets-qt-report.txt` and the icon PNGs.
