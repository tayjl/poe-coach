# poe-coach visual v4: direction (Stage A)

**Cold stone, hot iron, knife-cut marks.** This is set by BRIEF.md §1 and is executed here, not reinvented.

## 1. The reference and what is taken from it

The reference is a relief print (woodcut or linocut) of an armoury inventory kept in a dungeon: black shapes cut with a
knife, stamped on cold slate. The only colour comes from blood and from heat.

| From the reference | In the app |
|---|---|
| Solid relief silhouettes, detail made by cutting away | Item symbols: white masses, at most two half-opacity shade planes, gouge cuts as real holes |
| The gouge: a sliver thick at one end that comes to a point | The only decorative mark: block heading rules, tooltip section rules, cuts in symbols, the struck star |
| Ashlar masonry: big dressed blocks with thin dark joints | The layout. Panels are `BLOCK` stones with 4 px `PIT` joints, an 8 px margin, and a 1 px `EDGE_LIGHT` top and left edge. No brick is drawn |
| PoE's conventions (structure only) | Slot layout, rarity colours, tooltip order, small caps for names |

Each of the three materials has one job:

- **Stone** is surfaces: flat fills.
- **Iron** is edges: 1 or 2 px, square.
- **Blood** is a fill that means *committed*: the name plate, the pressed segment, the primary button.
- **Heat** is a line of 2 px or less that means *live*: the seam under the selected tab, hover edges, capture mode. `MOLTEN` is the focus ring.

## 2. Tokens (final = brief values; no lightness changes were needed)

`contrast_v4.py` checks 94 pairs and 0 fail; the full list is in `contrast-report.txt`. The lowest pairs that must pass:

| Pair | Ratio | Need |
|---|---|---|
| `IRON` on `BLOCK_TOP` | 3.22 | 3.0 |
| `CRIMSON` edge on `BLOCK` | 3.50 | 3.0 |
| `IRON` on `BLOCK_HI` / `BLOCK` / `PIT` | 3.70 / 4.06 / 4.53 | 3.0 |
| Resting Magic / Unique ink on `PIT` | 4.03 / 4.36 | 3.0 |
| `BONE_3` on `BLOCK_HI` | 5.05 | 4.5 |
| `BONE_2` on `OXBLOOD` (plate sub line) | 6.81 | 4.5 |
| `BONE` on `OXBLOOD` (name) | 10.84 | 4.5 |

These pairs are information only, not floors:

- `PIT` against `BLOCK`: 1.12. The joints are quiet by design.
- `OXBLOOD` against `BLOCK`: 1.21. The plate is told apart by its hue and its `CRIMSON` edge, at 2.88 against `OXBLOOD`.
- Resting against lit Rare symbol: 2.23. This is the hover "flash".
- `MOLTEN` against `EMBER`: 1.77. The focus ring sits 2 px outside the 2 px frame, so it does not rely on colour alone.

**Grain:** `proof/grain.png`, 96×96. It is white at alpha 0 to 6/255, with noise at two scales and a fixed seed. Its measured HSV-value swing is 2.35% on both `GROUND` and `PIT` (the limit is 2.5%). It is tiled on `GROUND` and `PIT` only and never under text.

## 3. Fonts (all SIL OFL 1.1, none has a Reserved Font Name, licences kept in `fonts/`)

| Face | Files | Licence | Measured |
|---|---|---|---|
| **Vollkorn (A, recommended by the brief)** | `Vollkorn-Regular/Medium/SemiBold.ttf`, instanced from `Vollkorn[wght].ttf` by `fonts_v4.py` | `fonts/OFL-vollkorn.txt`, © 2017 The Vollkorn Project Authors | smcp and c2sc 26/26; lnum, tnum, onum, pnum present |
| Vollkorn SC (B, headings) | `VollkornSC-SemiBold.ttf`, `VollkornSC-Bold.ttf` | same | A dedicated small-caps face with **no** smcp and **no** tnum. Use it for words only |
| Fira Sans (B, body and numbers) | `FiraSans-Regular/Medium/SemiBold.ttf` | `fonts/OFL-firasans.txt`, © 2012–2015 Mozilla Foundation and Telefonica S.A. | smcp 26/26; tnum present |
| Junicode 2 (C) | `Junicode-Regular/Medium/SemiBold.ttf` (release 2.226) | `fonts/junicode-licence/OFL.txt`, © 2025 Peter S. Baker | smcp 26/26; tnum present |

**Qt probe.** PySide6 6.12.1 on `QT_QPA_PLATFORM=windows`, using `QFont.setFeature`, at 16 px. Widths of "1111" and "0000" in px:

| Face | Default | With lnum and tnum | Result |
|---|---|---|---|
| Vollkorn 400 / 600 | 24.00 / 40.00 | 35.19 / 35.19 | tabular |
| Fira Sans 400 / 600 | 28.00 / 36.00 | 35.81 / 35.81 | tabular |
| Junicode 400 | 20.00 / 32.00 | 29.88 / 29.88 | tabular |
| Junicode 600 | 20.00 / 32.00 | 29.81 / 29.81 | tabular |
| Vollkorn SC 600 | 28.00 / 36.00 | 27.69 / 35.00 | not tabular |

- The smcp feature is applied in Qt. "Grim Halo" at 19 px widens from 91.48 to 105.53 px in Vollkorn 600, and from 81.38 to 89.08 px in Junicode 600.
- Firefox and Chromium measure the same to within 0.05 px (`check-pages-v4.json`).
- **Fallback:** if `setFeature` were ignored on a platform, set numbers in Fira Sans, whose default figures are already lining. Its default "1111" is 28.00 px against 36.00 px for "0000", though, so its default figures are not tabular either. The right-aligned ledger hides most of that difference.

**Type rules** (brief §4, unchanged):

- Character name: 28/32 SemiBold.
- Tabs: 18 px small caps, Medium, tracking 0.06em.
- Headings and tooltip names: 16–19 px small caps, SemiBold, tracking 0.05em.
- Big numbers: 30/32 SemiBold. Ledger: values 16 SemiBold, labels 14 Regular.
- Body: 14/20. Small: 12.5/16.
- Small caps are never used below 16 px, and nothing is set below 12 px.

## 4. Ornament rules

- **The gouge is the only mark:**
  - A block heading rule is 1.5 px beside the title and tapers to a point at the right.
  - A tooltip section rule tapers at both ends, with its thickest point at 38% of its length, in the rarity colour.
  - Symbols carry 2 to 6 cuts, each 1.75 to 3.5 units at the thick end.
- **The star appears once, at the top left of the window.** It is never used as a bullet or a divider.
  - The candidates are in `proof/star.png`. Recommended: the rowel of five, as the brief says.
  - Each candidate has hand-fitted drawings at 16, 24 and 32 px. The 16 px drawings sit on whole pixels and have no shade facets.
  - Paused: ember and crimson become `IRON`, oxblood becomes `IRON_DIM`.
- **The seam** is a 2 px `COOLED` line under the title strip. It turns `EMBER` under the selected tab, spanning the word plus 14 px on each side (measured: 139.1 px under "Character").
- **Rarity is a frame code:**
  - Normal: single line, square corners.
  - Magic: single line, cut corners.
  - Rare: double line, square corners.
  - Unique: double line, cut corners.
  - Cut corners are 5 px at 45°. A double line is 1 px, a 2 px gap, then 1 px.
  - Frames are always drawn in the lit rarity colour. Symbols rest in the resting ink and switch to the lit colour on hover, focus or pin.
- **Name plate:**
  - It is the one `OXBLOOD` mass, with a 1 px `CRIMSON` top and left edge.
  - Its bottom edge is a fixed hand-cut polygon of 15 points that wavers 0 to 3 px.
- **Everything is square.** No radius, blur, glow, gradient, shape bullet, legend or pictograph. Nothing moves while idle.
- **Pictographs to replace in Stage B** (proposed, for the owner):

| v3 string | Replacement |
|---|---|
| "✓ you have it: …" | "You have it: …" |
| "✕ not on this item: …" | "Not on this item: …" |
| "✓ Matches your guide" | "Matches your guide" plus our knife-cut tick SVG |
| "— Not in your guide" | "Not in your guide" |
| "⏳ {name} at {lvl}" | "Later: {name} at {lvl}" |
| "! Guide: {name} now" | "Guide: {name} now" plus our warning-mark SVG |
| "↻ Guide changed this at {stage}" | "Guide changed this at {stage}" |
| "• movement speed" | plain lines |
| "◆ 14% under cap" and "◆ {n} levels behind…" | the same words without the ◆ |
| the ✕ close button | a 1 px line glyph, as on the window buttons |

## 5. How the materials carry to the other surfaces (rules only)

- **Tree:** The canvas is `PIT` with grain. Allocated nodes are filled masses in `BONE_2`; unallocated nodes are `IRON_DIM` frames. The path you are about to take is a 2 px `EMBER` line, because it is *live*. Nodes the build commits to are `OXBLOOD` fills with a `CRIMSON` edge. The node search field is a `BLOCK_HI` stone with an `IRON` edge. Tree art, if any, follows the knife-cut symbol rules.
- **Guide:** The stages are a column of `BLOCK` stones. The current stage gets the ember seam treatment: a 2 px `EMBER` line along its top edge, and nowhere else. Completed stages drop to `BONE_3` text. No red fill appears here, because the name plate stays the only oxblood mass on screen.
- **Items:** The list is a ledger: `BLOCK` stones, 1 px `IRON_DIM` rules, item names in their lit rarity colour, and symbols in the resting ink that light up on hover. The selected row is `BLOCK_HI` with an `EMBER` left line of 2 px. Price numbers are lining and tabular, and right-aligned.
- **Settings:** These are plain stones of labelled controls. Inputs are `PIT` wells with a 1 px `IRON` edge, an `EMBER` edge on hover and a `MOLTEN` ring on focus. A pressed segment is an `OXBLOOD` fill, a small permitted repeat. Destructive actions are words in `BAD`, never red fills.
- **Overlay card (always on top):**
  - One `BLOCK` stone with a 2 px `IRON` edge, square, with no grain because text covers it.
  - A gouge rule separates its sections.
  - While a capture is waiting, the card edge becomes a dashed `EMBER` line. Paused, the star and edge go to `IRON`.
  - It never animates while idle.

## 6. Stage A status

All six symbols pass the §5 checks except the wand's coverage (10.6% against a 15–55% expectation). This conflicts with §5 "a wand is small in its 2×4 cell (about 60% of the height)". The wand measures 67% of the height, with a grip 15 units wide. Reaching 15% would need an average width of about 22 units over that height, which is a club. The numbers are in `symbols-check.txt`.

Nobody has looked at any PNG or page by eye.
