# poe-coach visual v4: Qt build plan

Design: final and approved. Do not redesign; build exactly what the sources below say.
Sources, in priority order:
1. Owner decisions in `.hermes-handoff/LATEST.md`.
2. `docs/design/visual-v4/spec-changes.md`, the delta on `.hermes-handoff/visual-v3/spec.md`.
3. v3 `spec.md`, for everything the delta leaves unchanged: strings, keys, accessible names and behaviour tables.
4. `mock.src.html`, for exact CSS sizes and the geometry functions (`frame`, `ring`, `dashed`, `place`, `layout`, `CUT`).

Repo copy of the design: `docs/design/visual-v4/` (untracked). It is identical to the scratch copy for `symbols/` and `spec-changes.md`. Copy assets into the repo **from there**.

> Visual simplicity is the owner's #1 UI rule; see simplicity.md (budgets, colour meanings, per-step edits).

Facts this plan rests on (checked 2026-12-21; the probes were read-only):
- `pyproject.toml:13` pins `pyside6>=6.12.1`. That version has:
  - `QFont.setFeature`
  - `QFont.Tag`
  - `QtSvg.QSvgRenderer`
  - `QWidget.nativeEvent`
  - `QWindow.startSystemMove/startSystemResize`
  - `Qt.WindowType.ExpandedClientAreaHint` / `NoTitleBarBackgroundHint` (since Qt 6.9; Windows behaviour not probed)
- `qt-fonts-report.txt`, from Qt 6.12.1 on Windows:
  - Vollkorn 400 and 600 resolve by family and weight.
  - `tnum`+`lnum` makes the figures tabular: `1111` and `0000` are both 35.19 px at 16 px.
  - The `smcp` feature applies: "Grim Halo" at 19 px measures 91.48 → 105.53.
  - The dedicated Vollkorn SC face has **no** tnum. This is why the SC face is not shipped.
- There is no `item_class` helper and no two-handed logic anywhere (`grep`). `SlotView` (`core/models.py:916`) has `base`, `rarity`, `item_text` and `source`. PoB items lose their "Item Class:" line (`ingest/pobitem.py:19`).
- `main_window.py`:
  - `self.tabs = QTabWidget()` at :573.
  - `OrnamentTabBar` at :574.
  - Geometry is saved as `saveGeometry()` base64 in `ui.main_geometry` (:569-571, :611-612).
  - Tests use `window.tabs.count()/tabText()/widget()` and `window.tabs.tabBar().accessibleTabName()` (`test_main_window.py:197`).
- `card.py:241` sets `QSS` on the card and measures fonts after `ensurePolished()` (:400, :470), so the card's fonts come from QSS today.
- The VerdictCard owns a 50 ms `QTimer` (`card.py:~245`), separate from the main window.
- `test_character.py:35` imports `ERROR_TEXT, MUTED, QSS, TEXT, TEXT2`. `conftest.py:295-299` asserts `load_fonts() == []`. Removed tokens (GEM, CHIP_*, ON_VERDICT, NEUTRAL, GILT_DIM) appear 14 times in `src/`.
- Baseline: `QT_QPA_PLATFORM=offscreen uv run pytest -q` gives 1297 passed.

---

## 1. Architecture

### 1.1 Where things live

| Concern | Place | Notes |
|---|---|---|
| Tokens, font roles, the one stylesheet | `ui/theme.py` (rewrite in place) | Same module and public names (`QSS`, `load_fonts`, `FONT_FILES`, `BAR_COLOURS`, `FIRE…ES`). New: `font(role)`, `apply_font(widget, role)`, `left_width(w)`. |
| Fonts | `ui/fonts/` (existing folder) | `Vollkorn-Regular.ttf`, `-Medium.ttf`, `-SemiBold.ttf` and `OFL-vollkorn.txt`. **Delete** the 5 Alegreya/Source Sans TTFs and their 2 OFL texts. |
| SVG and PNG assets | **new** `ui/assets/symbols/*.svg` and `ui/assets/grain.png` | The folder is `assets/`, not `art/`, so it can't be confused with the `ui/art.py` module. No qrc and no `__init__.py` (data only). |
| Asset loader and pixmap cache | **new** `ui/art.py` | `importlib.resources.files("poecoach.ui") / "assets" / …` then `.read_bytes()`. This is zip-safe and needs no path assumptions. |
| Flat painters | `ui/ornament.py` (rewrite) | Gouge, rarity frame paths, dashed frame, plate path (CUT), grain brush, focus ring. Lozenge, corners and `OrnamentTabBar` are deleted. |
| Title strip | **new** `ui/strip.py` | `TitleStrip`, `StripTabBar(QTabBar)`, `WindowButton`, `StatusPip`. Pure Qt, so it works under offscreen. |
| Windows chrome | **new** `ui/chrome.py` | ctypes only. `nativeEvent` handling, the pure `hit_test()`, and `set_native()`. A no-op off Windows and under offscreen. |
| Paper doll and tooltip | **new** `ui/paperdoll.py` | `PAPERDOLL` units table, `PaperDoll`, `SlotCell(QAbstractButton)`, `ItemTip(QFrame)`, `place_tip()` (pure). |
| One-shot motion | **new** `ui/motion.py` | `one_shot()`. Only the set swap uses it. |
| Item class / two-handed | `core/services.py` (backend) | `item_class(view) -> str \| None`, `is_two_handed(view) -> bool`. No `SlotView` field, so no schema bump (v3 §12 step 4). |

Layer rules stay as they are:
- `art.py`, `strip.py`, `chrome.py` and `paperdoll.py` live in `ui/` and import only `poecoach.core.services`, `ui.theme` and `ui.ornament`.
- `core/` gains no Qt import.

### 1.2 Fonts and OpenType features

- `load_fonts()` changes from `addApplicationFont(path)` to `QFontDatabase.addApplicationFontFromData(read_bytes())`. It still returns the list of files that failed, so `[]` means OK.
- `FONT_FILES = ("Vollkorn-Regular.ttf", "Vollkorn-Medium.ttf", "Vollkorn-SemiBold.ttf")`.
- `BODY_FAMILY = HEADING_FAMILY = DISPLAY_FAMILY = "Vollkorn"`. `DISPLAY_FAMILY` is kept as an alias until step 8.
- The font-role API:

  ```python
  # ui/theme.py
  class Role(StrEnum):
      NAME = "name"; TAB = "tab"; WORDMARK = "wordmark"; HEADING = "heading"; TIP_NAME = "tip_name"
      BIG = "big"; VALUE = "value"; LABEL = "label"; BODY = "body"; SMALL = "small"; STATUS = "status"; BUTTON = "button"

  ROLES: dict[Role, tuple[float, int, bool, float]]  # px size, weight, smcp, letter-spacing %
  def font(role: Role) -> QFont         # cached; sets features
  def apply_font(w: QWidget, role: Role) -> None   # w.setFont(font(role)); w.setProperty("role", role)
  ```

- The role table, from spec-changes §2 and mock.src.html. 12.5 px becomes `setPointSizeF(9.375)`, because `setPixelSize` takes an int and QSS rounds px.

  | Role | Size, weight | smcp | Letter-spacing | Figures | Used by |
  |---|---|---|---|---|---|
  | name | 28 px, 600 | no | – | lnum+tnum | plate name |
  | tab | 18 px, 500 (600 when selected) | yes | 106 % | – | strip tabs |
  | wordmark | 16 px, 500 | yes | 100 % | – | strip wordmark |
  | heading | 16 px, 600 | yes | 105 % | – | stone headings, "Your guide" |
  | tip_name | 18 px, 600 | yes | 105 % | – | ItemTip name |
  | big | 30 px, 600 | no | – | lnum+tnum | DPS / EHP |
  | value | 16 px, 600 | no | – | lnum+tnum | ledger, resists, Facts values |
  | label | 14 px, 400 | no | – | lnum+tnum | ledger labels, buttons |
  | body | 14 px, 400 | no | – | lnum+tnum | default app font |
  | small | 12.5 px (9.375 pt), 400 | no | – | lnum+tnum | asides, foot, meta |
  | status | 13 px, 400 | no | – | lnum+tnum | strip status |

  - Rule: `smcp` only when size ≥ 16 and the role is not numeric. Enforce it with an assert in `font()`.
  - `lnum`+`tnum` go on every non-smcp role. This is harmless for words and guarantees the rule "every number tabular".
- **QSS and fonts:** QSS has no `letter-spacing` and no font-feature syntax, and a QSS `font*` rule that matches a widget overrides `setFont`. So:
  - The final QSS contains **no** `font`, `font-size`, `font-weight` or `font-family` declarations.
  - `app.py:487-491` calls `QApplication.setFont(theme.font(Role.BODY))`.
  - Every other text role is applied in code with `apply_font`.
  - Step 1 removes the font declarations. The card, which measures QSS fonts today, moves to `apply_font` in step 6.
- **Fallback** if a feature doesn't apply (`QFont.setFeature` missing, or the measured width doesn't change). This can't happen with the 6.12.1 pin; the code exists for safety only, behind one `_features_ok()` check run once at `load_fonts()`:
  - smcp → `QFont.Capitalization.SmallCaps` (synthesised).
  - tnum → right-align numbers in fixed-width cells, which the layouts already do.
  - Log once.

### 1.3 Art loader and caches (`ui/art.py`)

```python
SYMBOLS: frozenset[str]            # the 25 item names + "mark-tick", "mark-warn"
STAR_FILES = {16: "star-16", 20: "star-16", 24: "star-24", 32: "star-32"}   # >=32 uses star-32
def svg_bytes(name: str) -> bytes                                  # lru_cache, assets/symbols/{name}.svg
def symbol_image(name: str, w: int, h: int, colour: QColor | str, dpr: float) -> QImage
    # QSvgRenderer(QByteArray(svg_bytes)) -> ARGB32_Premultiplied (w*dpr x h*dpr, transparent),
    # render with aspect kept (meet, centred), then CompositionMode_SourceIn fillRect(colour);
    # setDevicePixelRatio(dpr). lru_cache(maxsize=48) on (name, w, h, rgba, round(dpr*100)).
def clear_cache() -> None                                           # on screenChanged / DPR change
def star_pixmap(px: int, state: Literal["live", "paused"] = "live") -> QPixmap  # untinted, own colours
def app_icon(state: Literal["live", "paused"] = "live", problem: bool = False) -> QIcon
    # addPixmap at 16, 20, 24, 32, 48, 64, 256; problem adds the WARN badge (see Risk R9)
def grain_brush() -> QBrush                                          # texture from assets/grain.png, cached
SLOT_SYMBOL: dict[str, str]        # "Helmet"->"helmet", "Body Armour"->"body", "Flask 1"->"life-flask",
                                   # "Flask 2"->"mana-flask", "Charm 1/2"->"charm", "Weapon *"->"weapon", ...
CLASS_SYMBOL: dict[str, str]       # "Wands"->"wand", "Staves"->"staff", "Quarterstaves"->"quarterstaff",
                                   # "Bows"->"bow", "Crossbows"->"crossbow", "Sceptres"->"sceptre", "Foci"->"focus",
                                   # "Quivers"->"quiver", "Shields"/"Bucklers"->"shield", "Spears"->"spear",
                                   # "Daggers"->"dagger", "One/Two Hand Maces"/"Flails"->"mace",
                                   # "One/Two Hand Swords"->"sword"; anything else -> "weapon"
def symbol_for(slot: str, item_class: str | None) -> str
```

- Symbol SVGs are white paths with `opacity="0.5"` shade planes. SourceIn tinting keeps that alpha.
- Stars carry their own colours. The paused files are IRON / IRON_DIM.
- `star-core-*`, `-five-`, `-six-` and `-struck-` are **not** shipped; they were icon-sheet alternates only.
- Shipped files: 25 symbols, 2 marks, `star-{16,24,32}`, `star-paused-{16,24,32}`, `grain.png`. That is 33 files, about 160 KB.
- Cost (spec-changes §10): at most 18 symbol images live, 1.34 MB at 100 % and 5.37 MB at 200 %. The cache size of 48 covers rest, lit and Set 2 with headroom.

### 1.4 Painters (`ui/ornament.py`, rewritten, about 150 lines)

```python
def ring_path(r: QRectF, inset: float, cut: float, t: float) -> QPainterPath      # port of mock ring()
def frame_path(r: QRectF, rarity: str, t: int) -> QPainterPath                    # mock frame(): Normal/Magic/Rare/Unique
def dashed_path(r: QRectF, t: int, on: int = 4, period: int = 7) -> QPainterPath # mock dashed()
def paint_gouge(p: QPainter, r: QRectF, colour: QColor = IRON) -> None           # polygon (0,12.5%)(100%,50%)(0,87.5%)
def taper_rule(p: QPainter, r: QRectF, colour: QColor) -> None                   # tip rule: (0,50%)(38%,0)(100%,50%)(38%,100%)
CUT: tuple[tuple[float, float], ...]   # verbatim from mock.src.html:674-675
def plate_path(r: QRectF) -> QPainterPath                                        # bottom edge cut to CUT
def paint_focus_ring(p: QPainter, r: QRectF, inset: int = 2) -> None             # 2 px MOLTEN, square
def stone_edges(p: QPainter, r: QRect) -> None                                   # 1 px EDGE_LIGHT top + left
```

- All frames are **filled** `fill-rule evenodd` paths, never strokes, so 1 px and 2 px stay crisp at fractional DPR.
- Deleted from ornament.py: `CORNER_SIZE`, `CORNER_WIDTH`, `LOZENGE_SIZE`, `_diamond`, `paint_corners`, `paint_lozenge`, `Lozenge` and `OrnamentTabBar`. Before deleting, grep the call sites: main_window:33, card.py and character.py.
- The focus ring is painted only for keyboard focus reasons (Tab, Backtab, Shortcut, Other-from-keys). Keep the last `QFocusEvent.reason()` per widget. QSS `outline` is not supported.

### 1.5 Strip and chrome (summary; details in step 7)

- `MainWindow` keeps `self.tabs` (a `QTabWidget`) so every page and test keeps working.
- `self.tabs.tabBar()` is hidden. The strip's own `StripTabBar` is the visible, focusable tab list, synced both ways through `currentChanged`.
- `MainWindow.setMenuWidget(self.strip)` puts the strip above the central widget in both modes.
- `chrome.py` only changes how Windows treats the window frame. `strip.py` never imports ctypes.

### 1.6 What gets deleted

- **Fonts:** the Alegreya SC and Source Sans 3 TTFs, `OFL-AlegreyaSC.txt`, `OFL-SourceSans3.txt`, and NOTICE:41-47 (replaced by the Vollkorn entry).
- **Tokens:**
  - In step 1 they become aliases: `BG`, `RAISED`, `SUNK`, `RULE`, `BORDER`, `GILT`, `GILT_DIM`, `FOCUS`, `TEXT`, `TEXT2`, `MUTED`, `ERROR_TEXT`, `ON_VERDICT`, `NEUTRAL`, `CHIP_BG`, `CHIP_TEXT`, `GEM` and `SIZE_*`.
  - Step 8 deletes them.
- **ornament.py:** everything listed in 1.4.
- **character.py:**
  - `CELLS` (:59-70)
  - `SlotTile` (:220)
  - `Doll` (:271)
  - `SlotDetail` (:471), whose job moves to `ItemTip`
  - The `WIDE_WIDTH` two-layout switch (:79, :738, :1013). Columns are always side by side; `MIN_SIZE` stays 960×640.
- **tray.py:** the painted ▲ in `make_icon` (:16-40). The signature is kept.

---

## 2. Ordered steps

Every step:
- is one reviewable change of about 150–450 changed lines;
- leaves `uv run pytest -q` green;
- adds or updates its own tests.

Verify after **every** step (from `C:/Development/poe-coach`, in bash):

```bash
QT_QPA_PLATFORM=offscreen uv run pytest -q 2>&1 | tail -n 5
uv run ruff check . && uv run ruff format --check .
```

Evidence for the ux-reviewer (from step 1 on, see §3):

```bash
POECOACH_SHOTS="$TMPDIR/v4-shots/step-N" QT_QPA_PLATFORM=offscreen uv run pytest -q tests/ui/test_shots.py
```

Dependency graph, and what can run in parallel with no file overlap:

```
S1 tokens+fonts ──► S2 art loader ──► S3 painters+icons ──► S5a left column ─► S5b doll ─► S5c tip ─┐
S4 item_class (backend, core only) ───────────────────────────────────────────►┘ (needed by S5b)      ├─► S8 motion+idle+cleanup
                                              S3 ──► S6 card overlay (card.py only) ─────────────────┤
                                              S3 ──► S7a strip (native mode) ─► S7b frameless chrome ┘
```

- S4 can start at once, alongside S1–S3. It touches only `core/services.py` and `tests/core/`.
- After S3, three tracks run in parallel because they touch disjoint files:
  - S5 (`character.py`, `paperdoll.py`)
  - S6 (`card.py`)
  - S7 (`main_window.py`, `strip.py`, `chrome.py`, `tray.py` wiring, `app.py`)
- Shared files and their single owners:
  - `ui/theme.py`: S1 writes **all** v4 QSS selectors up front, including strip, tip, card, inputs, segment and scrollbars. Later steps may only append a selector block, and they rebase on conflict.
  - `core/services.py`: S4 adds `item_class`. S7a adds one defaults entry (`"ui.native_title_bar": False` next to `ui.main_geometry` at :125). These are different hunks, so merge them in order S4 then S7a.
  - `tests/ui/conftest.py`: only S1 touches it.
- The chrome (S7b) lands **alone and last** among the UI steps, so it can be reverted alone (v3 §12 rule).

---

### S1. Tokens, Vollkorn, packaging, NOTICE, evidence harness
**Profile:** frontend (theme), plus backend (packaging check, NOTICE, harness). **Size:** about 350 lines.

**Files:**
- `src/poecoach/ui/theme.py`
  - Tokens 9-39: v4 values from `direction.md` / `contrast_v4.py`.
    - PIT #060708, GROUND #0D0E10, BLOCK #15161A, BLOCK_HI #1D1F24, BLOCK_TOP #282A30, EDGE_LIGHT #2E3036.
    - IRON_DIM #3A3836, IRON #7F766D.
    - BONE #E4DBCB, BONE_2 #B9AE9E, BONE_3 #978D80.
    - OXBLOOD #4E1018, CRIMSON #C9353F, COOLED #5A2414, EMBER #E8742C, MOLTEN #FFB866.
    - GOOD #6CC489, WARN #EBBE4E, BAD #FF7B6E.
    - R_* / I_* as in the spec.
    - FIRE…ES from `contrast_v4.py`.
  - The v3 names become a marked alias block, e.g. `TEXT = BONE`, `TEXT2 = BONE_2`, `MUTED = BONE_3`, `FOCUS = MOLTEN`, `BG = GROUND`, `RAISED = BLOCK`, `SUNK = PIT`, `RULE = IRON_DIM`, `BORDER = IRON`, `GILT = EMBER`, `ERROR_TEXT = BAD`, `ON_VERDICT = PIT`, `NEUTRAL = IRON`. This keeps S1 small; S8 deletes the block.
  - Fonts 54-58: `FONT_FILES`, `load_fonts()` from data, `Role`, `font()`, `apply_font()`, `_features_ok()`.
  - `left_width(w: int) -> int`, which returns `max(356, min(440, round(0.375*w - 70.5)))`.
  - QSS 75-164: rewrite to v4.
    - Square corners everywhere, with no `border-radius`.
    - Buttons: BLOCK_HI with a 1 px IRON edge, EMBER on hover, PIT when pressed.
    - `[primary="true"]`: OXBLOOD with a CRIMSON edge.
    - Segment pressed: OXBLOOD and CRIMSON.
    - Inputs: PIT wells with a 1 px IRON edge, EMBER on hover; the focus ring is painted.
    - Chips: BLOCK_TOP with a 1 px IRON_DIM edge.
    - Scrollbars: PIT track, IRON handle.
    - QMenu: BLOCK with a 1 px IRON edge, BLOCK_HI on hover.
    - QToolTip: PIT with a 3 px dark border (owner), BONE text.
    - Card, tip and strip selectors, written now (see "Shared files").
    - **No font declarations.**
- `src/poecoach/ui/fonts/`
  - Add the three TTFs and `OFL-vollkorn.txt`, copied from `docs/design/visual-v4/fonts/`.
  - Delete the 5 old TTFs and 2 OFL texts.
- `src/poecoach/ui/app.py:487-491`: `load_fonts()`, then `app.setFont(font(Role.BODY))`, then `setStyleSheet(QSS)`.
- `NOTICE:41-47`. Replace with:
  > Vollkorn (Regular, Medium, SemiBold), SIL Open Font License 1.1, bundled in src/poecoach/ui/fonts/ with its licence text (OFL-vollkorn.txt). Copyright 2017 The Vollkorn Project Authors, https://github.com/FAlthausen/Vollkorn-Typeface. The three static files are instances of Vollkorn[wght].ttf made with fontTools (wght 400/500/600); no other change.
  - Say "instances", not "Unmodified": they are derived files (fonts-report.txt "made …").
- `tests/ui/conftest.py:295-299`: the assertion stays `load_fonts() == []`.
- `tests/ui/test_theme.py` (rewrite 10-28):
  - Port all 94 `contrast_v4.py` pairs as a `PAIRS` table with a `contrast()` function. Use the v4c split: the empty frame is IRON on PIT ≥ 3.0, and the empty symbol IRON_DIM on PIT is decor with no minimum.
  - `load_fonts()` returns `[]`, and the family "Vollkorn" resolves at 400, 500 and 600 (`QFontInfo`).
  - `font(Role.VALUE)`: `horizontalAdvance("1111") == horizontalAdvance("0000")`, to within 0.01.
  - `font(Role.HEADING)`: "Grim Halo" is wider than plain Vollkorn 600 at the same size.
  - **Feature survives QSS:** a QLabel with `apply_font(Role.HEADING)` under the app QSS keeps that width after `ensurePolished()`.
  - `"font" not in QSS.lower()`, excluding the word "font" in comments.
  - `font()` raises for smcp at under 16 px.
  - `left_width(1180) == 372`, `left_width(960) == 356`, `left_width(1600) == 440`.
- `tests/ui/test_character.py:35`: no edit needed while the aliases exist.
- **new** `tests/ui/test_shots.py` (harness, backend):
  - Skipped unless `POECOACH_SHOTS` is set.
  - Builds `MainWindow` with the sample build from conftest.
  - For each size in {1180×760, 960×640}, mode in {custom, native}, and state in {default, set2, hover, pinned, capture}:
    - saves `QWidget.grab()` to `{dir}/{state}-{w}x{h}-{mode}.png`;
    - writes `{dir}/geometry.json`: named widget rects, `left_scroll` maximum, tip rect, tab rects, slot rects, focus-ring rects.
  - States not built yet are skipped with a reason.
  - "Native" in offscreen runs means a 40 px strip and a client height of 728 (see R2).

**Packaging check** (backend, read-only; no `python -c`):

```bash
uv build --wheel --out-dir "$TMPDIR/v4-wheel" 2>&1 | tail -n 3
unzip -l "$TMPDIR"/v4-wheel/*.whl | grep -E "ui/(fonts|assets)/" ; unzip -l "$TMPDIR"/v4-wheel/*.whl | grep -c "\.ttf"
```

- If `unzip` is missing in git-bash, use `tar -tf`.
- Default expectation: `uv_build` ships every file under the module root, so you should see 3 `.ttf` and `OFL-vollkorn.txt`.
- If any are missing, add `[tool.uv.build-backend]` data includes to `pyproject.toml` and re-check. Record the result in the step report.

**Acceptance:**
- Tests are green, with ≥ 1297 + the new tests.
- `grep -rn "Alegreya\|Source Sans" src tests NOTICE` returns 0 hits.
- The wheel lists 3 Vollkorn TTFs.
- `grep -nE "font(-size|-family|-weight)?\s*:" src/poecoach/ui/theme.py` returns 0 hits.

---

### S2. Assets and the art loader
**Profile:** backend (loader and tests; Qt-aware). **Size:** about 250 lines, plus 33 asset files.

**Files:**
- **new** `src/poecoach/ui/assets/symbols/`: the 25 item SVGs, `mark-tick.svg`, `mark-warn.svg`, `star-16/24/32.svg` and `star-paused-16/24/32.svg`, copied from `docs/design/visual-v4/symbols/`.
- **new** `src/poecoach/ui/assets/grain.png`, from `docs/design/visual-v4/proof/grain.png`: 96×96, 5,664 B, generated by our `plate_qt_v4.py`.
- **new** `src/poecoach/ui/art.py`: the API in §1.3, except `app_icon`, which is S3.
- **new** `tests/ui/test_art.py`:
  - **Whitelist:** each SVG parses with `xml.etree`. There is no `<script>`, `<image>`, `<style>`, `<foreignObject>`, `href` or `xlink:href`. Allowed elements: `svg`, `title`, `path`, `g`, plus comments.
  - **Rendering:** `QSvgRenderer(...).isValid()`, and `symbol_image(name, 64, 64, "#FFFFFF", 1.0)` has more than 0 opaque pixels.
  - **Coverage:** the share of pixels with alpha ≥ 128, rendered at viewBox size, is within 15–55 % for 48- and 96-square symbols, and within **8–55 %** for 96×192 ones (owner floor; the wand is thin).
  - **Shade:** opacity-0.5 pixels are ≤ 25 % of covered pixels.
  - **Stars:**
    - `star-16` rendered at 16 px has a PIT centre pixel (8,8) ±1 and one connected coloured piece.
    - `star-24` at 24 px has a PIT centre.
    - Each star's path data equals the spec strings (spec-changes §8), parsed for `M8 0 L9 6 …` and `M12 0 L14 8 …`. This locks the 0.268 / 0.366 rims.
  - **Tint:** `symbol_image("ring", 48, 48, R_RARE, 1.0)`. Every opaque pixel's RGB equals R_RARE, give or take premultiplication.
  - **Cache:** the second call returns the same `cacheKey()`; `clear_cache()` empties it.
  - **Mapping:** every slot in `MAIN_SLOTS + SMALL_SLOTS` maps to an existing symbol, and `symbol_for("Weapon 1", None) == "weapon"`.
  - **Not ported** (they stay as design-time checks in `docs/design/visual-v4/check_symbols_v4b.py`): vertex grid, mirror and pair similarity. They check a fixed drawing, not code. Say so in the report.

**Acceptance:**
- 33 files under `ui/assets/`; `test_art.py` green.
- The S1 wheel check is re-run and lists `assets/symbols/*.svg` (33 files) and `grain.png`.

---

### S3. Painters, app/window/tray icon
**Profile:** frontend. **Size:** about 300 lines.

**Files:**
- `src/poecoach/ui/ornament.py`:
  - Rewrite per §1.4.
  - Keep a temporary `OrnamentTabBar` (restyled to v4: BONE_2/BONE text, IRON/EMBER 2 px underline) until S7a replaces it, so main_window stays untouched here.
- `src/poecoach/ui/art.py`: add `app_icon(state, problem)`.
- `src/poecoach/ui/tray.py:16-40`:
  - `make_icon(paused, problem)` returns `art.app_icon("paused" if paused else "live", problem)`.
  - `tooltip_for` is unchanged.
- `src/poecoach/ui/app.py`, near :487: `app.setWindowIcon(art.app_icon())`.
- `tests/ui/test_ornament.py` (**new**):
  - `frame_path` areas:
    - Normal 1 px on 66×66: area = 66² − 64².
    - Rare: two rings with a 2 px gap.
    - Magic and Unique: 5 px cut corners, so the four corner pixels are empty.
  - `dashed_path` on 66: runs of 4 on, 3 off.
  - `plate_path` bottom edge depth: 0 ≤ d ≤ 3 px at every CUT x.
  - `paint_gouge` covers no pixel right of its rect.
  - Painting into a QImage offscreen raises nothing.
- `tests/ui/test_tray.py`:
  - Icon sizes 16 to 256 are present.
  - The paused icon at 16 px has no EMBER-ish pixels (hue 20–30°, s > 0.6).
  - The problem icon has WARN pixels in the bottom-right quadrant.

**Acceptance:**
- All the tests above pass.
- `grep -rn "paint_lozenge\|paint_corners\|Lozenge" src` → 0 hits, except the temporary `OrnamentTabBar`.

---

### S4. Item class and two-handed helper (parallel with S1–S3)
**Profile:** backend. **Size:** about 150 lines plus fixtures.

**Files:**
- `src/poecoach/core/services.py`, near `character_slots` :429:

  ```python
  TWO_HANDED_CLASSES = frozenset({"Two Hand Maces", "Two Hand Swords", "Two Hand Axes",
                                  "Quarterstaves", "Staves", "Crossbows", "Bows"})
  def item_class(view: SlotView) -> str | None
      # 1) "Item Class: X" line of view.item_text (captured items)
      # 2) else keyword on view.base: last word table, e.g. "Wand"->"Wands", "Staff"->"Staves",
      #    "Quarterstaff"->"Quarterstaves", "Crossbow"->"Crossbows", "Bow"->"Bows", "Sceptre"->"Sceptres",
      #    "Focus"->"Foci", "Quiver"->"Quivers", "Buckler"->"Bucklers", "Shield"->"Shields",
      #    "Spear"->"Spears", "Dagger"->"Daggers", "Mace"/"Club"/"Hammer"->"One Hand Maces"
      # 3) else None
  def is_two_handed(view: SlotView) -> bool
  def ghost_off_hand(views: Sequence[SlotView], weapon_set: int) -> bool
      # main-hand two-handed (not Bows: a bow's off hand is the quiver) and off hand empty
  ```

  - Bows are in the class set for the label but excluded from `ghost_off_hand`. The table is our own list; nothing is copied from PoB data.
- `tests/fixtures/items/`: reuse `05_wand_rare_unidentified.txt` and add trimmed fixtures:
  - a captured staff with an "Item Class: Staves" line;
  - a PoB-sourced quarterstaff without an Item Class line;
  - an unknown base.
- **new** `tests/core/test_item_class.py`: the three paths, two-handed, the bow exception, None.

**Acceptance:**
- `grep -n "^from PySide6\|import PySide6" src/poecoach/core/services.py` → 0 hits.
- Tests green.
- `SlotView` and the schema are unchanged.

---

### S5a. Character page: masonry, plate, left column, capture hiding
> **Simplicity pass (owner priority #1):** simplicity.md §5 edits for this step override anything below that conflicts.
**Profile:** frontend. **Size:** about 400 lines.

**Files:** `src/poecoach/ui/character.py`

- `_build_header` :626 becomes a `NamePlate(QWidget)`:
  - OXBLOOD fill, `plate_path`, 1 px CRIMSON top and left edge, fixed 84 px tall.
  - The name uses `Role.NAME` and is elided with `QFontMetrics.elidedText(name, Qt.ElideRight, w)`.
  - When elided, the plate:
    - gets `setFocusPolicy(Qt.TabFocus)`, `setToolTip(full)` and `setAccessibleDescription(full)`;
    - shows the tooltip on `focusInEvent` through `QToolTip.showText(mapToGlobal(rect.bottomLeft()), full, self)`;
    - paints the MOLTEN ring on keyboard focus.
  - When not elided: no tooltip, `NoFocus`.
  - Sub line: `Role.BODY` BONE_2, plus a stage chip (BLOCK_TOP, 1 px IRON_DIM, 22 px).
- `StatsFrame` :280 / `StatsPanel` :314 restyle into stones:
  - BLOCK, `stone_edges`, padding 6/11/7/10.
  - Block heading row: `Role.HEADING`, then the gouge (stretch, min 6 px), then the aside `Role.SMALL` BONE_3. The aside wraps under the heading when it doesn't fit (`QBoxLayout` swap on resize).
  - Ledger rows are a fixed 21 px with a 1 px IRON_DIM rule; values use `Role.VALUE`, right-aligned.
  - Big numbers use `Role.BIG`.
  - `ResistBar` :287:
    - PIT 6 px track and element fill;
    - 1 px BONE_3 cap tick at 75 %, 10 px tall;
    - "14% under cap" in WARN, `Role.SMALL`, with no bullet.
- New `FactsStone`: Act, Zone, Deaths this session. Values use `Role.VALUE` and are elided with a tooltip.
- Foot stone:
  - the "Gear: …" line;
  - a button row ("Compare with game", "Quests");
  - `self.version_label` ("Path of Building … · Passive tree … · … ago").
- Remove the "✓ Exact numbers on" line (v3 carry-over table).
- Layout:
  - The left column is a `QScrollArea` (:607-612) of fixed width `left_width(self.window().width())`.
  - Joints are 4 px of PIT and the outer margin is 8 px. The page background is GROUND with `grain_brush()`, painted in `CharacterView.paintEvent`; skip the grain when `QStyleHints.colorScheme()` is not Dark or the palette is high contrast.
  - Delete the `WIDE_WIDTH` switch (:79, :738-760, :1013).
- `start_capture` :1021 / `end_capture` :1105:
  - `self.facts.setVisible(not capturing)` and `self.version_label.setVisible(not capturing)`;
  - set the foot row's bottom margin to 0 while capturing;
  - the banner sits directly under the plate (layout index 1).
  - Owner rule: hide in capture mode only, restore on end.
- Keep the attribute names `view.stats`, `view.banner`, `view.tiles` and `view.detail`, so the 20+19+32 test references hold. `tiles` stays until S5b.
- **new** `tests/ui/test_layout.py` (offscreen):
  - **Left column fits.** `view.left_scroll.verticalScrollBar().maximum() == 0` at:
    - client 1180×760 with a 44 px strip;
    - client 1180×728 with a 40 px strip (native: a 1180×760 window with a 32 px caption).
    - States: default, Set 2 and capture now; pinned and hover in S5c.
  - **Spare space.** Spare under the last stone ≥ 0. Log it so the reviewer sees the margin; the mock had 33 / 5 px.
  - **960×640.** Scrolling is allowed; assert only that the scroll range is > 0 and that every stone is reachable.
  - **Column width.** `left_column.width() == left_width(W)` at W ∈ {960, 1180, 1600}.
  - **Elided name.** With the name "Vesperine of the Drowned Choir" at 1180:
    - the label text ends with "…";
    - the plate's `toolTip()` is the full name, and so is its `accessibleDescription()`;
    - its `focusPolicy()` includes TabFocus;
    - focusing it shows the tooltip (`QToolTip.isVisible()`).
  - **Short name.** "Vesperine": no tooltip, NoFocus.
  - **Capture.** `facts.isVisible()` is False and `version_label.isVisible()` is False; after `end_capture` both are True.
  - **Text sizes.** No visible QLabel in the page has `QFontInfo.pixelSize() < 12`.
- Update `tests/ui/test_character.py` only where the removed "Selected slot"/wide-layout behaviour is asserted.

**Acceptance:** the numbers above, plus 0 failures. Shots are delivered for default, set2 and capture at both sizes and both modes.

---

### S5b. Paper doll and slot cells
> **Simplicity pass (owner priority #1):** simplicity.md §5 edits for this step override anything below that conflicts.
**Profile:** frontend. **Size:** about 450 lines (new module).

**Files:**
- **new** `src/poecoach/ui/paperdoll.py`:
  - `PAPERDOLL: dict[str, tuple[int, int, int, int]]`: slot → (x, y, cols, rows), in units:

    | Slot | x, y | Cols × rows |
    |---|---|---|
    | Weapon 1 | 0, 20 | 2×4 |
    | Weapon 2 | 612, 20 | 2×4 |
    | Helmet | 306, 0 | 2×2 |
    | Body Armour | 306, 176 | 2×3 |
    | Amulet | 498, 156 | 1×1 |
    | Ring 1 | 192, 253 | 1×1 |
    | Ring 2 | 498, 253 | 1×1 |
    | Gloves | 114, 350 | 2×2 |
    | Boots | 498, 350 | 2×2 |
    | Belt | 306, 428 | 2×1 |
    | Flask 1 | 151, 520 | 1×2 |
    | Flask 2 | 536, 520 | 1×2 |
    | Charm 1 | 296, 559 | 1×1 |
    | Charm 2 | 394, 559 | 1×1 |

    The footprint is 768×676 units.
  - `doll_scale(tray: QSize) -> float`, which returns `min((w-32)/768, (h-32)/676, 66/78)`.
  - `slot_rect(slot, scale, origin) -> QRect`, with mock `layout()` rounding: `x0=round(x*s)`, `w=round((x+c*78)*s)-x0`.
  - `PaperDoll(QWidget)`:
    - GROUND with grain;
    - roving tab stop: one Tab stop, the last focused cell or else Weapon 1;
    - arrow keys go to the nearest cell by centres; Home/End;
    - X swaps the set.
  - `SlotCell(QAbstractButton)`:
    - `paintEvent`: well (PIT at rest, BLOCK when lit), symbol image (`I_*` at rest, `R_*` when lit; empty/ghost use IRON_DIM / IRON), `frame_path` (1 px at rest, 2 px lit; empty frame **IRON**), dashed IRON for Unknown with the "?" symbol at 40 % of a cell bottom-right in BONE_3, dashed 2 px EMBER plus "Copy now" (12 px EMBER) while awaiting capture.
    - Guide pip: a 17 px BLOCK_TOP square bottom-left with `mark-tick`/`mark-warn` at 16 px in BONE.
    - Pinned: a 6 px BONE nail, top right, 5 px in.
    - Focus ring: 2 px MOLTEN at 2 px offset, keyboard reasons only (S5a's focus-visible helper; test that mouse focus draws no ring).
  - Accessible names as in v3 §11 and spec-changes §11. Examples:
    - "Boots: not known yet, Unknown, copy it now"
    - "Weapon 2 (Set 2): taken by Ashen Staff (two-handed)"
  - Lit = hover, focus-visible or pinned.
- `src/poecoach/ui/character.py`:
  - `_build_body` :660 replaces the `CELLS` grid and the `Doll` frame with `PaperDoll`.
  - The toolbar stone (44 px) has "Equipped", the tally, "Weapon set" with the Set 1/Set 2 segment, and "Copy your gear". The v3 §4 strings are unchanged.
  - `render_doll` :864 feeds `SlotCell`s; it uses `services.item_class` and `services.ghost_off_hand` (S4).
  - `view.tiles` now maps slot → `SlotCell`. Keep the name.
  - `SlotDetail` stays for now and is fed on click, as today.
  - Belt, Flask 2 and Charm 2 always render, empty when there is no data (owner).
- **new** `tests/ui/test_paperdoll.py`:
  - At client 1180×760 and 960×640, both modes:
    - no two slot rects intersect;
    - the minimum gap between slots is ≥ 8 px (mock: 12 / 10);
    - every slot is inside the tray;
    - Charm 1 to Charm 2 gap ≥ 14 px;
    - the cell is 66 px at 1180×760 (`doll_scale*78`, ±0.5).
  - Focus rings (slot rect grown by 4) never intersect a neighbour slot rect.
  - Accessible names for item, empty, unknown, ghost and capture.
  - Two-handed main hand turns Weapon 2 into a ghost.
  - Arrow keys: Belt → Right → Boots, as in v3 §13. Home/End.
  - **Pixel checks on `grab()`:**
    - The empty slot frame pixel is IRON (±2 per channel).
    - The pinned nail is at (right−11..right−5, top+5..top+11) and is BONE.
    - Unknown has dash runs of 4.

**Acceptance:** the above, plus the S5a layout tests still at overflow 0.

---

### S5c. ItemTip: replaces the "Selected slot" panel
> **Simplicity pass (owner priority #1):** simplicity.md §5 edits for this step override anything below that conflicts.
**Profile:** frontend. **Size:** about 350 lines.

**Files:**
- `src/poecoach/ui/paperdoll.py`:
  - `ItemTip(QFrame)` as v3 §7 + spec-changes §7.
    - It is a **child of the gear tray**, not the window, so it cannot cover the stats column.
    - Width 316, PIT body.
    - A 1 px rarity frame inset 3 px, using `frame_path`. That 3 px band is the owner's 3 px dark border.
    - Magic and Unique use `setMask(QRegion(octagon with 7 px cuts))`.
    - No shadow and no `QGraphicsDropShadowEffect`.
  - Content:
    - name in `Role.TIP_NAME`, in the rarity lit colour;
    - base 14 px;
    - meta `Role.SMALL` BONE_2;
    - `taper_rule` 2 px rarity rules;
    - mod lines 14 px R_MAGIC;
    - "Your guide" in `Role.HEADING`;
    - hit lines GOOD with a `mark-tick` image, missing lines WARN with `mark-warn`. This replaces the "✓ you have it" / "✕ not on this item" glyph prefixes at `character.py:557-558`; the words stay.
  - Close button 28×28 with a 1 px EMBER edge on hover, named "Close item details".
  - `QAccessible` role Dialog when pinned, with the name "{slot} details".
  - Pure placement function, a port of mock `place()` :546-573:

    ```python
    def place_tip(slot: QRect, tip: QSize, tray: QRect, nail: QRect | None,
                  m: int = 8, gap: int = 10) -> tuple[str, QPoint]
        # tries: left (top aligned, clampY), right, under (centred, clampX), over;
        # first that fits whole inside tray-m wins; else clamp each, sort by (covers nail, covered area of slot)
    ```

  - Behaviour as in the v3 §7 table:
    - 120 ms dwell, using a single-shot `QTimer` that only runs while hovering;
    - click pins;
    - outside click, Esc or ✕ unpins;
    - Esc and ✕ return focus **without** reopening the hover tip;
    - Enter/Space toggles;
    - Tab while pinned enters the tip.
- `src/poecoach/ui/character.py`:
  - Delete `SlotDetail` (:471-567) and its wiring.
  - Move the `copy_requested` and "Clear captured" buttons into `ItemTip` ("Copy this slot" · "Clear captured").
  - `marker_for` :122 is kept and renders as the guide line.
- Tests:
  - `tests/ui/test_paperdoll.py` gains:
    - hover shows after the dwell (use `qtbot.wait(150)` or call the timer slot directly);
    - leave hides;
    - click pins; a second click, Esc or an outside click unpins;
    - Esc returns focus with the tip hidden;
    - Enter pins.
  - `tests/ui/test_layout.py` gains these for every slot, both sets, hovered and pinned, at 1180×760 and 960×640, both modes:
    - the tip rect, mapped to the window, does **not** intersect the left column rect;
    - it lies inside the tray minus 8;
    - it never covers the pinned slot's nail;
    - at 1180 it covers 0 % of its own slot;
    - the pinned and hover states keep left scroll maximum 0 at 1180.
  - `place_tip` unit tests with synthetic rects (each branch).
  - `test_character.py`: retarget the `view.detail` assertions (5 references) to `view.tip`.

**Acceptance:**
- Over 0 tip rects intersect the stats column, in a run of 14 slots × 2 sets × 2 states × 2 sizes × 2 modes = 224 cases.
- Own-slot cover is 0 at 1180.

---

### S6. Overlay card (VerdictCard) — parallel with S5/S7
> **Simplicity pass (owner priority #1):** simplicity.md §5 edits for this step override anything below that conflicts.
**Profile:** frontend. **Size:** about 250 lines.

**Files:**
- `src/poecoach/ui/card.py`:
  - :200-245: one BLOCK stone, square, with a 2 px IRON edge painted in `paintEvent`. No grain. This replaces `QFrame#card` border-radius at `theme.py:114`.
  - `set_edge(state: Literal["normal", "waiting", "paused"])`: waiting gives a dashed 2 px EMBER (`dashed_path`), paused a solid IRON edge.
  - Wire it from `app.py`, where pause and capture are already known (the tray `paused` flag and capture start/end).
  - `taper`/`paint_gouge` rules between sections.
  - Fonts move from QSS to `apply_font`.
  - The `ensurePolished()` measurements at :400 and :470 still work, because `setFont` is applied before measuring. Keep a comment.
- `src/poecoach/ui/theme.py` card QSS (`#bar[tone=…]`):
  - Keep the verdict bar as it is, with v4 colours: upgrade/guide_pick GOOD, sidegrade/fix_resists/later WARN, skip BAD, neutral IRON, text PIT. See R8.
  - Remove the radii.
- `tests/ui/test_card.py` / `test_verdict_card.py`:
  - the grab corner pixel is IRON (no radius);
  - `set_edge("waiting")` gives dashes along the top edge;
  - `set_edge("paused")` gives a solid IRON edge;
  - the existing width and elide tests stay green.
- The card's 50 ms `_timer` stays as it is. It is not idle-tested; it belongs to the card. Check that it stops when the card hides, and log that in the report.

**Acceptance:** card tests green; no `border-radius` anywhere in QSS (`grep`).

---

### S7a. Title strip (native-frame mode first)
**Profile:** frontend. **Size:** about 450 lines.

**Files:**
- **new** `src/poecoach/ui/strip.py`:
  - **`TitleStrip(QWidget)`**:
    - Height 44 (custom) / 40 (native). GROUND with grain and a 2 px COOLED seam.
    - **Star button** (`QToolButton`) 50×44 with `star_pixmap(24)`; accessible name "poe-coach menu"; Alt+M opens its `QMenu`.
    - **Menu items** (v3 §3): "Show last card", "Pause card"/"Resume card", "Settings…" (Ctrl+,), "Hide to tray", "Quit poe-coach". They reuse the tray actions' slots.
    - **Wordmark** `QLabel("poe-coach")`, `Role.WORDMARK`, BONE_2.
    - **`StripTabBar(QTabBar)`**:
      - centred on the **window**, not on the free space;
      - integer geometry: tab width = `ceil(word) + 28`, left = `(W - sum)//2`;
      - paints its own seam segment: EMBER when selected, IRON on hover;
      - selected tab BONE `Role.TAB` at weight 600, others BONE_2 at 500;
      - focus ring inset 4, keyboard reasons only (S5a's focus-visible helper; test that mouse focus draws no ring);
      - keys: Left/Right wrap, **Home → first, End → last** (override `keyPressEvent`).
    - **`StatusPip`**: a 6 px square (GOOD / WARN / IRON) plus text in `Role.STATUS` BONE_2. Strings (v3 §3): "Reading Client.txt", "No Client.txt yet", "Checking with PoB…", "Card paused". `QAccessible.updateAccessibility(NameChanged)` fires only on change.
    - **`WindowButton` ×3** at 46×44 with 10 px 1 px line glyphs (paths from mock :202-204):
      - hover BLOCK_HI;
      - Close hover BAD with a PIT glyph;
      - names "Minimise", "Maximise"/"Restore", "Close to tray", with the tooltip "Close (poe-coach keeps running in the tray)".
    - **Narrow windows:** under 1040 px wide the wordmark hides; under 1000 px the status text hides and the pip keeps the text as tooltip and accessible name.
    - `set_native(on: bool)` hides the wordmark and window buttons and sets the height to 40.
- `src/poecoach/ui/main_window.py`:
  - :573-587: `self.tabs` stays; `self.tabs.tabBar().hide()`.
  - `self.strip = TitleStrip(self.tabs)` mirrors the tabs and syncs `currentChanged` both ways.
  - `self.setMenuWidget(self.strip)`.
  - `setAccessibleTabName` moves to `strip.tabs`.
  - Delete the `OrnamentTabBar` import at :33, and the temporary class in ornament.py.
  - The window buttons call `showMinimized` / `showMaximized`/`showNormal` / `close()`. `close()` already hides to the tray at :621.
- `src/poecoach/ui/main_window.py` `SettingsPanel` :133:
  - Add a "Window" section with the checkbox "Use the Windows title bar".
  - Help text: "Turn this on if the window won't drag, snap or resize as it should. poe-coach then uses the normal Windows frame." (v3 §3 strings).
  - Key `ui.native_title_bar`.
  - In S7a the checkbox only switches `strip.set_native` (the window is still native-framed).
- `src/poecoach/core/services.py:125`: add `"ui.native_title_bar": False` to the defaults.
- `src/poecoach/ui/app.py`: feed `strip.set_status(text, level)` from the same place that calls `tray.make_icon`/`tooltip_for`.
- Tests:
  - **new** `tests/ui/test_strip.py`:
    - every tab rect has integer x and width, and no two overlap;
    - the tab row is centred on the window to within 1 px;
    - the seam segment width equals the selected tab width ("Character": ceil(111.1) + 28 = 140, ±1);
    - Home/End/Left/Right wrap;
    - wordmark hidden at 1039 and shown at 1040; status text hidden at 999;
    - the star button's accessible name, Alt+M opens the menu, the menu item texts.
  - `test_main_window.py:197` uses `window.strip.tabs` for the accessible names.

**Acceptance:**
- Tests green.
- S5 layout tests pass in both strip heights.
- The window is still a native frame. This is a safe state to ship if S7b slips.

---

### S7b. Frameless chrome (default custom strip) — riskiest, lands alone
**Profile:** frontend, with the Windows ctypes work. **Size:** about 350 lines, plus a manual checklist.

**S7b-0 spike (½ day, scratch only, real desktop, not offscreen).**
- Write `$TMPDIR/chrome_spike.py` and run it with `uv run python "$TMPDIR/chrome_spike.py"`; no `-c`.
- Compare three routes on Windows 11 at 100 % and 150 %:

  | Route | How | Known risk |
  |---|---|---|
  | **A (v3 route)** | Keep the native styles. `nativeEvent`: `WM_NCCALCSIZE` (wParam TRUE → return 0, top inset 0, maximised inset `SM_CXSIZEFRAME+SM_CXPADDEDBORDER` via `GetSystemMetricsForDpi`), `WM_NCHITTEST` → `hit_test()`. | Qt still computes frame margins from the styles (caption ≈ 31 px), so `geometry()`/`saveGeometry` may drift by the caption height per restore. |
  | **B** | `Qt.FramelessWindowHint`, then re-add `WS_THICKFRAME \| WS_CAPTION \| WS_MINIMIZEBOX \| WS_MAXIMIZEBOX` with `SetWindowLongPtrW`, plus the same NCCALCSIZE/NCHITTEST. | Qt believes the margins are 0, so geometry is consistent. Styles must be re-applied after every native window re-creation (`winId` change, flag change). |
  | **C** | `Qt.ExpandedClientAreaHint \| NoTitleBarBackgroundHint` (Qt 6.9+). | Windows support is unknown in 6.12.1. If it works it needs no ctypes, but the caption buttons and hit-test may still be native. |

- Pick the first route that passes **all** of these:
  1. Client rect equals the window rect, with no caption strip visible.
  2. `saveGeometry` → close → `restoreGeometry` three times gives 0 px drift.
  3. Drag by the strip background, the wordmark and the flanks.
  4. Double-click maximises and restores.
  5. Aero Snap to left, right and top; Win+arrows.
  6. Resize from all 4 edges and 4 corners. The top edge is the top 5 px when not maximised.
  7. Maximised: nothing off-screen (the strip top and the Close button are fully visible), and the auto-hide taskbar can still be revealed.
  8. DWM shadow present, and Win11 rounded corners present.
  9. Minimise/restore animation.
  10. Alt+Space and right-click on the strip open the system menu.
  11. Moving the window between 100 % and 150 % monitors keeps the strip 44 logical px and the hit-test correct.
  12. Toggling native ↔ custom at runtime works with no restart.
- Default if A and B both pass: **B**, because its geometry is consistent. If only C passes: C.
- Record the results table in the step report, with a screenshot via `QScreen.grabWindow(0, x, y, w, h)` including the frame.

**Build (chosen route):**
- **new** `src/poecoach/ui/chrome.py`:

  ```python
  HT = IntEnum(...)  # HTCLIENT=1, HTCAPTION=2, HTTOP=12, HTLEFT=10, ... HTMAXBUTTON=9
  @dataclass(frozen=True)
  class Regions: drag: tuple[QRect, ...]; client: tuple[QRect, ...]; top_edge: int = 5
  def hit_test(pos: QPoint, size: QSize, regions: Regions, maximised: bool) -> int   # pure, logical px
  class WinChrome:                     # mixin for MainWindow
      def install_chrome(self, native: bool) -> bool    # False (and logs once) off Windows / offscreen / failure
      def set_native(self, on: bool) -> None            # SWP_FRAMECHANGED; route B: setWindowFlag + re-show
      def nativeEvent(self, event_type: QByteArray, message: int) -> tuple[bool, int]
          # MSG.from_address(int(message)); fast exit unless message in {NCCALCSIZE, NCHITTEST, DPICHANGED};
          # physical screen coords -> logical with self.devicePixelRatioF() before hit_test
  ```

  - Native mode sets DWM: `DWMWA_USE_IMMERSIVE_DARK_MODE=1`, `DWMWA_CAPTION_COLOR=GROUND`, `DWMWA_TEXT_COLOR=BONE`. These are ignored on Windows 10.
- `TitleStrip.regions()` → `Regions`:
  - drag: strip background, wordmark, flanks;
  - client: star, tabs, status, buttons.
- `MainWindow(WinChrome, QMainWindow)`:
  - `install_chrome(native=services.get_setting("ui.native_title_bar"))`. On failure, force native **without** changing the setting (v3 §3).
  - The Settings checkbox now calls `set_native` live.
- Window icon: `art.app_icon()`. In native mode the caption shows the 16 px star.
- Snap-layout flyout (`HTMAXBUTTON`): **not built** (stretch; see R4).
- Tests: **new** `tests/ui/test_chrome.py`:
  - `hit_test` table, at a 1180×760 size:
    - (5,2) → HTTOP when not maximised, HTCAPTION when maximised;
    - star → HTCLIENT;
    - wordmark → HTCAPTION;
    - a tab → HTCLIENT;
    - the gap between the tabs and the status → HTCAPTION;
    - Close → HTCLIENT.
  - Under offscreen, `install_chrome` returns False and the window is in native mode.
  - Toggling the setting flips `strip.height()` 44 ↔ 40 and calls `set_native`. Mock ctypes with `monkeypatch`.

**Acceptance:**
- The 12-point checklist passes on the owner's machine. The ux-reviewer gets the frame-included screenshots at 100 % and 150 %.
- Geometry drift is 0 px over 3 restores.
- Offscreen tests are green.
- Default `ui.native_title_bar=False` on first run.

---

### S8. Motion, idle test, cleanup
**Profile:** frontend (motion), plus backend (idle test, cleanup). **Size:** about 250 lines.

- **new** `src/poecoach/ui/motion.py`:
  - `one_shot(target, setter: Callable[[float], None], ms: int = 140) -> QVariantAnimation | None`, using `DeleteWhenStopped`.
  - It returns None when Windows `SPI_GETCLIENTAREAANIMATION` is off (ctypes; off Windows treat it as on). There is no new "Reduce motion" setting; see R10.
  - Only the weapon-set swap uses it: the two weapon symbols rise 4 px and fade in.
- **new** `tests/ui/test_idle.py`, per spec-changes §9:
  - Show `MainWindow` at 1180×760 with the sample build and wait 2 s. Then, for a 5 s window, check:
    - (a) 0 running `QAbstractAnimation`;
    - (b) 0 active `QTimer` under the main window tree except the listed pollers;
    - (c) 0 `QEvent.Paint` events through an event filter.
  - Repeat after one set swap, waiting 300 ms.
  - Mark it `slow` if the suite has the marker; otherwise accept the 14 s.
- **Cleanup:**
  - Delete the v3 alias block in theme.py and update the call sites in `ui/calibrate.py`, `ui/character.py`, `ui/tray.py`, `ui/card.py`, `tests/ui/test_card.py` and `tests/ui/test_character.py:35`. The grep also hits `storage/db.py` and `tests/core/test_capture.py`, but those are SQL `TEXT`, not tokens; leave them alone.
  - Drop the pictograph prefixes, as spec-changes §6 requires. Keep the words. Affected:
    - `ENGINE_OFF` (`character.py:99`, "◆ Exact numbers are off…")
    - the "✓ Exact numbers on" line (`character.py:830`, removed in S5a)
    - `marker_for` "✓ Matches your guide" (:142)
    
    Guide pips and tip lines use `mark-tick` / `mark-warn` images instead.
  - Delete `SIZE_*`, and `DISPLAY_FAMILY` if no longer used.
  - Final grep gates:
    - `grep -rnE "\b(GILT|GILT_DIM|NEUTRAL|SUNK|RULE|FOCUS|CHIP_BG|CHIP_TEXT|GEM|ON_VERDICT)\b" src tests` → 0
    - `grep -rn "border-radius" src` → 0
    - `grep -rnE "[✓✕◆▲]" src/poecoach/ui/character.py src/poecoach/ui/paperdoll.py` → 0 outside string constants that v3 keeps (the marker_for words). `card.py` "▲ UPGRADE" is a string and stays; see R8.

**Acceptance:** idle test green, grep gates at 0, full suite green.

---

## 3. Profiles and reviews

| Step | Builder | reviewer checks (code) | ux-reviewer checks (evidence) |
|---|---|---|---|
| S1 | frontend + backend | Layer rules; no font decls in QSS; the alias block is marked for deletion; NOTICE text; wheel listing | `step-1/` shots of every existing page at both sizes; Vollkorn visible; tabular figures in the stats (compare the column x of digit edges in `geometry.json`); contrast table output |
| S2 | backend | Zip-safe loading, cache keys include DPR, no `eval`/`exec`, whitelist test strict | Symbol sheet: a test-only grab of all 27 symbols at 48/66 px in I_* and R_* saved to shots; star 16/24 live and paused at 1× and 2× |
| S3 | frontend | Paths are fills not strokes; deleted API has no callers | Tray icon PNGs 16/20/24/32 live, paused and problem on dark and light backgrounds (two grabs) |
| S4 | backend | No Qt in core; fixtures trimmed (no personal data); no schema change | — |
| S5a | frontend | Fonts via `apply_font`; capture hide/restore in one slot; no fixed label heights except the specified 21/22/84 px | `geometry.json`: left scroll max = 0 for every 1180 state in both modes, spare px per state; shots default/set2/capture; elided-plate focus shot with tooltip |
| S5b | frontend | `SlotCell` paints with the shared painters; roving focus; accessible names | Min slot gap, cell size, focus-ring rects vs neighbours; pixel samples (empty frame IRON, nail BONE) |
| S5c | frontend | Tip is a tray child; event filter removed on unpin; Esc does not reopen hover | 224-case tip table (intersects-left = 0); pinned shots at 960 of Body Armour and Helmet with nail visible |
| S6 | frontend | Timer stops when hidden; no radius; fonts measured after `apply_font` | Card grabs: normal, waiting (dashed), paused; long reason text |
| S7a | frontend | Strip never imports ctypes; tab sync both ways; Home/End | Strip grabs at 1180, 1039, 999 px; tab rect table; seam width = tab width |
| S7b | frontend | ctypes signatures (`LRESULT`, pointer widths), fast-path in `nativeEvent`, failure falls back to native; no input sent to other windows | **Real-desktop** frame-included grabs at 100 % and 150 %, maximised and restored, plus the 12-point checklist result table |
| S8 | frontend + backend | No timers left; grep gates | Idle counters printed by the test |

**How the ux-reviewer gets evidence without a browser:**
1. **Offscreen grabs.**
   ```bash
   POECOACH_SHOTS="$TMPDIR/v4-shots/step-N" QT_QPA_PLATFORM=offscreen uv run pytest -q tests/ui/test_shots.py
   ```
   This writes PNGs and `geometry.json` to scratch, never to the repo. Fonts are the bundled Vollkorn, so the metrics match the app.
2. **Measured geometry.** `geometry.json` holds the widget rects, scroll maxima, tip rects, tab rects, focus-ring rects and pixel samples at named points. The reviewer checks numbers against spec-changes, not just looks.
3. **Real desktop, only for S7b.** A scratch script run with `uv run python <file>` under the normal `windows` QPA grabs the screen region including the DWM frame with `QScreen.grabWindow(0, …)`. The owner runs the 12-point checklist by hand. Dragging, snapping and DPI moves can't be automated without sending input, which is fine for our own window, but keep it manual for clarity.
4. The ux-reviewer compares the shots with `docs/design/visual-v4/shots/chromium-*` and `proof/plate.png` side by side. Expected differences are glyph rasterisation only; the v3/v4 Chromium vs Firefox diff was about 2.4 %.

---

## 4. Risks and open questions (each with the default we build)

| # | Risk / question | Default (build this) | How we'll know |
|---|---|---|---|
| R1 | Frameless chrome on Windows: geometry drift (Qt frame margins vs our NCCALCSIZE), maximised overhang, auto-hide taskbar, mixed-DPI hit-test, lost shadow/animations, styles lost on window re-creation | S7b-0 spike picks route B (else A, else C); maximised inset by frame metrics per DPI; 1 px bottom shrink when an auto-hide taskbar is on that edge (`SHAppBarMessage`); hit-test in logical px from `devicePixelRatioF()`; re-apply styles on `WinIdChange`; `install_chrome` failure → native, logged once | 12-point checklist; drift test; frame-included grabs |
| R2 | Left column at 1180×760 has only 5 px spare in **native** mode (mock). Qt line metrics differ from CSS line-height. | Fixed heights where the mock fixes them (ledger 21, res rows 22, plate 84, chip 22, buttons 28); labels elsewhere use `QFontMetrics.lineSpacing`. Measure "1180×760 native" as client 1180×728 (32 px Win11 caption + 40 px strip). If overflow > 0, **don't change the design**: report the px to the owner with the custom-mode spare. One option for the owner (not built): also hide the version line in native mode. | `test_layout.py` spare-px log |
| R3 | QSS `font*` rules override `setFont` and features may be dropped | No font declarations in QSS; `QApplication.setFont(body)`; test "feature survives QSS" | S1 test |
| R4 | Win11 snap-layout flyout needs `HTMAXBUTTON` plus NC mouse routing | Not built in v4 (stretch). Snap still works by drag, Win+Z (shows the flyout without the button) and Win+arrows | Checklist item 5 |
| R5 | 12.5 px text: `setPixelSize` is int-only | `setPointSizeF(9.375)` (12.5 px at 96 logical DPI; Qt 6 scales per monitor) | `QFontInfo.pixelSize()` ≥ 12 test |
| R6 | Wheel may miss the fonts/SVGs (`uv_build`, no package-data list) | Expect included; verify in S1/S2 with `uv build` + `unzip -l`; add `[tool.uv.build-backend]` includes only if missing | Wheel listing in the report |
| R7 | Item class for PoB items (no "Item Class" line) | Keyword table on the base name, our own list; fallback symbol "weapon"; `Bows` excluded from the ghost | S4 tests |
| R8 | The overlay card has no mock; v4 says "heat = lines, never red fills", and the card has a coloured verdict bar plus "▲ UPGRADE" strings | Keep the bar's structure and strings, recoloured to v4 GOOD/WARN/BAD/IRON with PIT text; only the stone, edge, gouge and waiting/paused edges change. **Ask the owner** whether the bar should become a text-on-stone with a coloured 2 px line. | S6 grabs to the owner |
| R9 | Tray "problem" badge: v3 used a WARN lozenge, v4 removed lozenges | A WARN square badge, bottom-right, 6 px at 16 px (scales with size), with a 1 px PIT rim, matching the status pip shape | Tray grab |
| R10 | Reduce-motion: v3 mentioned a Settings toggle; the key doesn't exist (services defaults) | Honour only Windows `SPI_GETCLIENTAREAANIMATION`; no new setting or string (placeholder copy stays placeholder) | Idle test plus a manual toggle |
| R11 | High contrast themes | Skip the grain when not dark or high contrast; keep the fills | One grab with a forced light palette |
| R12 | Font licence wording: the static TTFs are fontTools instances of the variable font | NOTICE says "instances … no other change"; ship `OFL-vollkorn.txt`; no Reserved Font Name in the header, so the file names are fine | Reviewer reads NOTICE |
| R13 | `ItemTip` as a tray child: at 960×640 a pinned tip may cover 11–18 % of its own slot (accepted in spec) | As spec: never the nail, never the stats | 224-case table |
| R14 | Parallel tracks conflict in `theme.py` | S1 writes all v4 selectors; later steps append only | Merge order S5 → S6 → S7 |
| R15 | `nativeEvent` runs Python per Win32 message | Fast exit on message id, before ctypes struct work; no logging in the hot path | Spike: CPU while moving the window < 5 % |

Open questions for the owner, none blocking:
1. R8: the card verdict bar.
2. R2: the fallback if native mode overflows.
3. R9: the badge shape.
4. Whether "Use the Windows title bar" should also be in the star menu (v3 open question 3). The default is not to add it; the Settings route only.

---

## 5. Out of scope

- The Tree, Guide and Items pages: placeholders stay. `direction.md` rules for them are for later pages.
- Settings page restyling beyond the shared QSS (inputs, segment, buttons) and the new "Window" section.
- Real copy: every placeholder string listed in spec-changes "Placeholder copy" stays as is. No new strings beyond v3 §3, §4 and §7 and the ones named here.
- Fontin, Vollkorn SC, Fira Sans, Junicode and the variable font: not bundled. No Latin subsetting in this pass (optional later; fontTools as a dev tool only).
- An `.ico` / packaged exe icon (v3 §8 note): later, rendered from the same SVGs by a build script.
- The snap-layout flyout (R4), a Settings "Reduce motion" toggle (R10) and the star alternates (core/five/six/struck).
- Any change to `core/models.py`, the `poecoach/2` schema, CLI, AI or the PoB worker.
- Anything that touches the game client. The chrome work only handles messages for our own window.
- Commits and pushes: the owner approves each one (LATEST.md). `.hermes-handoff/` goes in `.git/info/exclude`; stage files by name.
