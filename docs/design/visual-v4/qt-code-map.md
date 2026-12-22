# poe-coach Qt map for the visual v4 re-theme (read-only, current code)

Facts only. Line numbers are from the working tree on 2026-12-21. No repo files were edited.

## Line counts
- `src/poecoach/ui/theme.py`: 164
- `src/poecoach/ui/ornament.py`: 81
- `src/poecoach/ui/character.py`: 1119

## Test baseline
- `QT_QPA_PLATFORM=offscreen uv run pytest -q`: **1297 passed, 0 failed** (146 s). The `-m pob` tests were not run.

## 1. Theme: `src/poecoach/ui/theme.py`

**Colour tokens** (lines 9-39, all hex strings):
- Surfaces: `BG #15120F` (9), `RAISED #1F1B17` (10), `SUNK #0F0D0B` (11), `RULE #3B332A` (12, decorative only), `BORDER #857762` (13)
- Gilt: `GILT #D2AE62` (14), `GILT_DIM #8A7240` (15, ornament lines only), `FOCUS #FFD780` (16)
- Text: `TEXT #EEE6D3` (17), `TEXT2 #C4B9A4` (18), `MUTED #A39883` (19), `ERROR_TEXT #FF8F82` (20), `ON_VERDICT #14100C` (21)
- Status: `GOOD #6CC489` (22), `WARN #E5A645` (23), `BAD #F27D72` (24), `NEUTRAL #A69D8E` (25)
- Chip: `CHIP_BG #3A2B12` (26), `CHIP_TEXT #F5D795` (27)
- Item rarity: `R_NORMAL` (29), `R_MAGIC` (30), `R_RARE` (31), `R_UNIQUE` (32)
- Game damage: `GEM #4FC2B5` (33), `FIRE` (34), `COLD` (35), `LIGHTNING` (36), `CHAOS` (37), `LIFE` (38), `ES` (39)

**Font families and stacks**
- `DISPLAY_FAMILY = "Alegreya SC"` (41), `BODY_FAMILY = "Source Sans 3"` (42)
- `_DISPLAY_STACK` / `_BODY_STACK` (43-44) add Georgia and Segoe UI fallbacks.
- `FONT_FILES` tuple (45-51): `AlegreyaSC-Medium.ttf`, `AlegreyaSC-Bold.ttf`, `SourceSans3-Regular.ttf`, `SourceSans3-Semibold.ttf`, `SourceSans3-Bold.ttf`.

**Font loading**
- `load_fonts() -> list[str]` (54-58) looks in `Path(__file__).parent / "fonts"` (57). It calls `QFontDatabase.addApplicationFont` for each name and returns the failures.
- Files live in `src/poecoach/ui/fonts/`: the 5 TTFs above, plus `OFL-AlegreyaSC.txt` and `OFL-SourceSans3.txt`. There is no Vollkorn file in `src/`.
- The Vollkorn files exist only in `.hermes-handoff/visual-v4/fonts/` (TTF, including the variable `Vollkorn[wght].ttf`).
- Packaging: `pyproject.toml` has no `include` or package-data list. It uses the default `uv_build` backend (`pyproject.toml:25-27`). Whether the `.ttf` files reach the wheel was not verified.

**Sizes** (61-62): `SIZE_XL 26, SIZE_VERDICT 17, SIZE_TAB 16, SIZE_LG 14, SIZE_MD 14, SIZE_SM 13, SIZE_XS 12`, `SIZE_CHIP 13`.

**Other data:** `BAR_COLOURS` dict (65-73) maps verdict states to colour tokens. Card code uses it.

**QSS:** a single f-string `QSS` (75-164). It is the only stylesheet builder; there are no other builder functions. Key selectors by object name or property:
- `QToolTip` (112)
- `QFrame#card` (114), `QFrame#bar` (115-121)
- `QLabel#verdict` (122), `QFrame#engine` (91), `QGroupBox` (92-95)
- `QFrame#panel` (134), `QFrame#banner` (135)
- `QToolButton#tile` and its states (154-161), `QToolButton[seg]` (162-163)
- `QLabel[role=...]` (85-153), including `h3`, `xs`, `slot`, `cue`, `tilename`, and `rarity`
- Tab bar (79-84), with a focus rule at 83-84

**Public names other modules use:** `QSS`, `load_fonts`, `FONT_FILES`, `DISPLAY_FAMILY`, `BODY_FAMILY`, `BAR_COLOURS`, and the colour tokens. The full import list is in section 7.

## 2. Ornament: `src/poecoach/ui/ornament.py`

- Constants: `CORNER_SIZE = 10` (11), `CORNER_WIDTH = 1.5` (12), `LOZENGE_SIZE = 6` (13)
- `_diamond(cx, cy, side) -> QPainterPath` (16-22): builds the rotated square path.
- `paint_corners(painter, rect, colour=GILT, size=CORNER_SIZE)` (25-45): four L-shaped gilt brackets, aliasing off. Used for frames only, per the docstring.
- `paint_lozenge(painter, centre, colour=GILT)` (48-54): filled rotated square, antialiased. This is the one decorative glyph.
- `class Lozenge(QWidget)` (57-69): fixed-size widget (`side = int(6*sqrt2)+2`), transparent to mouse, no focus.
- `class OrnamentTabBar(QTabBar)` (72-81): draws a lozenge at the centre bottom of the selected tab (`r.bottom() - 1`, line 81). QSS draws the underline.
- **The title strip:** there is no separate title-strip painter. The title is the native window title (see §5).
- **The current star or icon:** there is no star in `ornament.py`. The only glyph is the lozenge. The tray icon is `tray.py:16` (`make_icon`), which draws a ▲ in a rounded square. Spec §8 star work starts from there.
- **Frames:** `paint_corners` is called from `character.py` `Doll.paintEvent` (271-277) and `StatsFrame.paintEvent` (280-284). It is not used by `card.py`.

## 3. Character page: `src/poecoach/ui/character.py`

- **Imports** (lines 25-41): `paint_corners` (39), `theme` tokens `CHAOS, COLD, FIRE, LIGHTNING, RULE, SUNK, TEXT2` (41).
- **Constants:**
  - `MAIN_SLOTS` (45-55), `SMALL_SLOTS` (57)
  - `CELLS` (59-70): grid placement `(row, col, rowspan, colspan)`, **this is where the slot layout coordinates live**. The small slots go to row 4 (`_build_body`).
  - `WEAPON_SETS` (71), `SOURCE_WORDS` (76), `ELEMENTS` (77-78), `WIDE_WIDTH = 1180` (79). Below this width, the detail panel moves under the stats.
- **Scroll area:** `QScrollArea` at 607-612 (`setWidgetResizable`, `NoFrame`, `NoFocus`). It wraps a page `QWidget` with `self._page` (613-615, margins 24/16). The page holds the banner (`CaptureBanner`, 619), the header (`_build_header`, 626), and the body (`_build_body`, 660).
- **Header:** `_build_header` 626-658. It holds the name and sub labels, facts (Act, Zone, Deaths), the stage chip, the engine text, the build row (Sync now, Change build source, Quests), the behind warning, and the sync note.
- **Body:** `_build_body` 660-736.
  - Doll frame: `self.doll` is a `Doll` (271), objectName `panel`, with the "Equipped" heading, "Copy your gear", the weapon-set segment buttons (`seg`, 690-700), the no-gear block (`no_gear`), and the cells grid (`tiles`).
  - Stats: `self.stats = StatsPanel()` (line 314 class).
  - Detail: `self.detail = SlotDetail()` (471).
- **Layout switch:** `_layout_columns` (738-753), 3 columns when wide, 2 when narrow. `resizeEvent` (1011) calls it.
- **Gear slots (`SlotTile`, 220-268):** a text-only `QToolButton` (objectName `tile`), checkable, exclusive. It has labels for slot, source, name, base, marker and cue. `show_slot` (251-268) sets properties (`empty`, `rarity`, `tone`).
- **Paper doll:** `render_doll` (864-882) fills the tiles. The doll is a text grid. There is no drawn figure and no item art.
- **Item symbol drawing:** none exists in `character.py`. Items render as text (the comment at 221 says "text only (no GGG art)"). `ResistBar` (287-312) is the only custom-painted bar: a rect with a cap tick, `RULE`, `SUNK` and `TEXT2`.
- **Tooltips:** the tile tooltip is set in `SlotTile.show_slot` (line 268). It holds the full label, name and base, because the labels are elided. The stylesheet's `QToolTip` rule is in `theme.py:112`.
- **Pinning:** none in this file. Pinning is the card's Pin button, `card.py:321-337`.
- **Capture mode:** `start_capture` (1021), `_show_capture_slot` (1033), `_paint_capture` (1056), `on_clipboard_text` (1069), `end_capture` (1105). The banner is `ui/capture.py` (`CaptureBanner`, imported at line 37). Esc is handled at 775.
- **Compare with game:** `SlotTile` is not involved. The `Compare with game` button is `compare_button` (406, 414, 420). It emits `compare`, wired at 761 to `open_calibration` (975). That opens `CalibrateDialog` from `ui/calibrate.py`.
- **Quest checklist:** `open_quests` (983) opens `QuestsDialog` (`ui/quests.py`, imported at 40). Button `quests_button` (648).
- **Details panel:** `SlotDetail` (471-566). Its `Clear captured` button is at 493, and it emits `copy_requested`.

## 4. Overlay (the verdict card)

- **Module:** `src/poecoach/ui/card.py`. `class VerdictCard(QWidget)` at line 200. The docstring says "Frameless always-on-top card".
- **Window flags:** `Qt.Tool | FramelessWindowHint | WindowStaysOnTopHint`, plus `WindowDoesNotAcceptFocus` (232-238). Translucent background, `WA_ShowWithoutActivating` (231-232).
- **Theme use:** `self.setStyleSheet(QSS)` at 241. `card.py:24` imports `BAR_COLOURS, QSS`. Object names set in `_build` (254-329) are styled by QSS: `card`, `bar`, `verdict`, `slot`, `reason`, `info`, `worth`, `footer`, `method`, `stage`, `pin`, `close`, `replace`.
- The verdict bar uses `BAR_COLOURS` via `tone` (434).
- `CARD_WIDTH` is a module constant (`setFixedWidth`, line 240).
- The card has no custom painting: no `paint_corners` and no `Lozenge`.

## 5. Title bar

- **Native.** The main window (`main_window.py:555-575`) sets a title and size and applies `QSS`. It sets no `FramelessWindowHint`, no custom title widget, and no `setTitleBar`. The OS draws the title bar.
- **No toggle.** A grep of `src/` for `frameless`, `titlebar`, `native`, and `WindowType` found only `card.py` (the overlay). There is no setting for the title bar.
- The "title strip" in the spec v3/v4 is therefore new work. It would need a frameless main window, which means handling move, resize and the close and minimise buttons.

## 6. Window and app icon

- **No window icon is set.** A search for `setWindowIcon`, `QIcon`, and `setIcon` found only the tray (`tray.py`) and `QMessageBox.setIcon` (`main_window.py:397`). `app.py:487-491` creates `QApplication` and calls `setStyleSheet(QSS)` with no icon.
- **Tray icon:** `tray.py:16` `make_icon(paused, problem)`. It draws at 16 and 32 px: a `BG` rounded square (`size*0.2` radius), a `▲` in `GOOD`, `NEUTRAL` when paused, and a `WARN` dot on problems. `Tray.setIcon(make_icon(...))` is at `tray.py:110`.
- The tooltip for the tray is `tooltip_for` (`tray.py:33-43`).
- There is no `.ico`, `.png` or `.svg` in `src/`. Spec §8's star asset would be new.

## 7. Modules importing from theme or ornament

| File:line | Import | Names used |
|---|---|---|
| `ui/app.py:30` | `from poecoach.ui.theme import QSS, load_fonts` | `QSS`, `load_fonts` (app.py:489, 491) |
| `ui/calibrate.py:22` | `from poecoach.ui.theme import ERROR_TEXT, TEXT` | colour tokens |
| `ui/card.py:24` | `from poecoach.ui.theme import BAR_COLOURS, QSS` | `BAR_COLOURS` (434), `QSS` (241) |
| `ui/character.py:39` | `from poecoach.ui.ornament import paint_corners` | `paint_corners` (Doll 271, StatsFrame 280) |
| `ui/character.py:41` | `from poecoach.ui.theme import CHAOS, COLD, FIRE, LIGHTNING, RULE, SUNK, TEXT2` | colour tokens |
| `ui/main_window.py:33` | `from poecoach.ui.ornament import OrnamentTabBar` | `OrnamentTabBar` (main_window.py:574) |
| `ui/main_window.py:34` | `from poecoach.ui.theme import QSS` | `QSS` (572) |
| `ui/ornament.py:9` | `from poecoach.ui.theme import GILT` | `GILT` (default colour) |
| `ui/tray.py:11` | `from poecoach.ui import theme` | `theme.BG`, `theme.NEUTRAL`, `theme.GOOD`, `theme.WARN` (make_icon) |
| `tests/ui/conftest.py:297` | `from poecoach.ui.theme import load_fonts` | `load_fonts` (autouse fixture) |
| `tests/ui/test_card.py:8` | `from poecoach.ui import theme` | `theme` |
| `tests/ui/test_character.py:35` | `from poecoach.ui.theme import ERROR_TEXT, MUTED, QSS, TEXT, TEXT2` | tokens and `QSS` |
| `tests/ui/test_settings.py:10, 187` | `from poecoach.ui.theme import QSS` | `QSS` |
| `tests/ui/test_theme.py:5-7` | `theme`, `Lozenge`, `paint_corners`, `FONT_FILES`, `load_fonts` | see §8 |

**What breaks if a token changes:**
- Renaming a token breaks the imports above (ImportError at import time).
- `test_theme.py:26-28` asserts `GILT` and `FOCUS` appear in `QSS`, and that `Georgia` and `Segoe UI` appear in it. That breaks if the QSS fallbacks change.
- `test_theme.py:17-23` asserts that `FONT_FILES` exist and that the two OFL files are present.
- `test_theme.py:10-14` asserts that the families `DISPLAY_FAMILY` and `BODY_FAMILY` register.

## 8. UI tests

- **Location:** `tests/ui/` (test_app, test_card, test_character, test_engine_settings, test_integration, test_legacy_tree_settings, test_main_window, test_my_build, test_settings, test_theme, test_tray, test_verdict_card).
- **Platform:** `tests/ui/conftest.py:12` sets `os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")`. The file is imported before PySide6 loads, so offscreen is the default. Running `uv run pytest -q` works with no extra env.
- **pytest-qt:** `pytest-qt>=4.5.0` is a dev dependency (`pyproject.toml`, dependency-groups). Tests use `qtbot` (for example `test_app.py:22`, `conftest.py:279` for the `card` fixture, `qtbot.addWidget`, `waitUntil`).
- **Fonts:** `conftest.py:295-300` is an autouse fixture (`_bundled_fonts`) that calls `load_fonts()` and asserts it returns `[]`. Layout tests therefore use the bundled faces. This assert will fail if a font file is removed.
- **Screenshot or golden tests:** none. There are no image comparison files. Some tests call `.grab()` for a QImage and check pixels, not against goldens: `test_character.py:643` (`belt.grab().toImage()`), `test_card.py:461` (layout pass), `test_settings.py:192-212`. Read those before changing the paint code.
- **Theme tests:** `test_theme.py` covers font loading (10), font files and licences (17), QSS tokens (26), `paint_corners` (31), `Lozenge` (42), and the tab-underline focus (52).
- **Tray tests:** `test_tray.py:95` (icons drawn at both sizes) and `:103` (problem icon differs from normal). These pin the current `make_icon`.
- **Run commands:** `uv run pytest -q` (all). `uv run pytest -q tests/ui` (UI only). Use `QT_QPA_PLATFORM=offscreen` explicitly on CI.

## 9. Assets

- **`src/` has no SVG, PNG, ICO or `.qrc` files.** Only fonts and their licence texts are bundled.
- Fonts load with `Path(__file__).parent / "fonts"` (`theme.py:57`), not with `importlib.resources`. No `QResource` or `.qrc` is used.
- Symbols and icons are drawn in code: `paint_corners`, `paint_lozenge`, the tray `make_icon` (QPainter), and the `ResistBar` painter.
- The v4 handoff assets live in `.hermes-handoff/visual-v4/` and are not in `src/`: `symbols/*.svg` (about 25, including `star-16.svg` and `star-24.svg`), `icon/star*.png`, and `fonts/` (Vollkorn TTFs). Loading them would be new code (for example `QSvgRenderer` or a path under `ui/`).

## 10. NOTICE and licence

- `NOTICE:41-47`: "Alegreya SC (Medium, Bold) and Source Sans 3 (Regular, Semibold, Bold), SIL Open Font License 1.1, bundled in src/poecoach/ui/fonts/ with their licence texts (OFL-AlegreyaSC.txt, OFL-SourceSans3.txt). Unmodified." Copyright lines for both fonts follow.
- **Vollkorn has no NOTICE entry.** It needs one for v4: its OFL licence text (not in `src/`), and copyright. The `Vollkorn[wght]` variable build and the static files in the handoff folder would need a decision.
- If Alegreya SC and Source Sans 3 are removed, their NOTICE entry, their two OFL text files, and `test_theme.py:17-23` all change with them.
- `pyproject.toml:8` already lists `license-files = ["LICENSE", "NOTICE"]`.

## Unknowns
- Whether the `.ttf` files and OFL texts are included in the built wheel (default `uv_build` packaging was not tested).
- `ornament.py`'s draw functions are not called from `tray.py`; the tray has its own painting.
- Spec v4 §3's title strip needs a frameless main window. That is not in the code today. Behaviour (drag, resize, close) is unknown.
- The `-m pob` tests were not run.
