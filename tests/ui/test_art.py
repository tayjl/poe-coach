"""Art loader: SVG whitelist, rendering, coverage, stars, tint, caches, slot mapping.

Vertex-grid, mirror and pair-similarity checks stay design-time tools
(docs/design/visual-v4/check_symbols_v4b.py): they check a fixed drawing, not code.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from importlib.resources import files

import pytest
from PySide6.QtCore import QByteArray
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

from poecoach.calc.slots import POB_GEAR_SLOTS
from poecoach.core.services import _CLASS_BY_LAST_WORD
from poecoach.ui import art
from poecoach.ui.character import MAIN_SLOTS, SMALL_SLOTS
from poecoach.ui.theme import PIT, R_RARE

SYMBOL_DIR = files("poecoach.ui") / "assets" / "symbols"
ITEMS = sorted(art.SYMBOLS - {"mark-tick", "mark-warn"})
STARS = [f"star-{s}" for s in (16, 24, 32)] + [f"star-paused-{s}" for s in (16, 24, 32)]
# Skills page: gem pips (skilllist.Pip) and the row's arrow
MARKS = ["go", "pip-extra", "pip-full", "pip-half", "pip-hollow"]
ALL_FILES = sorted(art.SYMBOLS) + STARS + MARKS
ALLOWED = {"svg", "title", "path", "g"}
FORBIDDEN_ATTRS = {"href", "{http://www.w3.org/1999/xlink}href"}
# spec-changes §8: the whole-pixel rims that lock the 0.268 (16) and 0.366 (24) ratios
RIM_16 = "M8 0 L9 6 L15 4 L10 8 L15 12 L9 10 L8 16 L7 10 L1 12 L6 8 L1 4 L7 6 Z"
RIM_24 = "M12 0 L14 8 L22 6 L16 12 L22 18 L14 16 L12 24 L10 16 L2 18 L8 12 L2 6 L10 8 Z"


@pytest.fixture(autouse=True)
def _fresh_cache():
    art.clear_cache()


def _viewbox(name: str) -> tuple[int, int]:
    _, _, w, h = (int(v) for v in re.search(r'viewBox="([^"]+)"', _text(name)).group(1).split())
    return w, h


def _text(name: str) -> str:
    return art.svg_bytes(name).decode("utf-8")


def _alpha_share(img: QImage, lo: int = 128, hi: int = 255) -> float:
    n = sum(
        1
        for y in range(img.height())
        for x in range(img.width())
        if lo <= img.pixelColor(x, y).alpha() <= hi
    )
    return n / (img.width() * img.height())


def test_exactly_the_shipped_files():
    shipped = sorted(p.name for p in SYMBOL_DIR.iterdir())
    assert shipped == sorted(f"{n}.svg" for n in ALL_FILES)
    assert len(shipped) == 38
    assert len(art.SYMBOLS) == 27
    assert (files("poecoach.ui") / "assets" / "grain.png").is_file()


@pytest.mark.parametrize("name", ALL_FILES)
def test_svg_whitelist(name):
    root = ET.fromstring(art.svg_bytes(name))  # comments are dropped by the parser
    for el in root.iter():
        tag = el.tag.rpartition("}")[2]
        assert tag in ALLOWED, f"{name}: <{tag}> is not allowed"
        assert not FORBIDDEN_ATTRS & set(el.attrib), f"{name}: href"


@pytest.mark.parametrize("name", ALL_FILES)
def test_renders(qapp, name):
    assert QSvgRenderer(QByteArray(art.svg_bytes(name))).isValid()


@pytest.mark.parametrize("name", sorted(art.SYMBOLS))
def test_symbol_has_opaque_pixels(qapp, name):
    assert _alpha_share(art.symbol_image(name, 64, 64, "#FFFFFF", 1.0), 255) > 0


@pytest.mark.parametrize("name", ITEMS)
def test_coverage_band(qapp, name):
    w, h = _viewbox(name)
    # alpha >= 64 as in check_symbols_v4b: opacity-0.5 shade planes render at alpha 127
    share = _alpha_share(art.symbol_image(name, w, h, "#FFFFFF", 1.0), 64)
    low = 0.08 if (w, h) == (96, 192) else 0.15
    assert low <= share <= 0.55, f"{name}: {share:.1%}"


@pytest.mark.parametrize("name", ITEMS)
def test_shade_share(qapp, name):
    w, h = _viewbox(name)
    img = art.symbol_image(name, w, h, "#FFFFFF", 1.0)
    covered = _alpha_share(img, 1)
    shade = _alpha_share(
        img, 118, 138
    )  # opacity 0.5 planes (alpha 128, antialiased edges included)
    assert shade <= 0.25 * covered, f"{name}: {shade / covered:.1%}"


def _star(name: str, px: int) -> QImage:
    r = QSvgRenderer(QByteArray(art.svg_bytes(name)))
    img = QImage(px, px, QImage.Format.Format_ARGB32)
    img.fill(0)
    p = QPainter(img)
    r.render(p)
    p.end()
    return img


def _is_pit(c: QColor) -> bool:
    pit = QColor(PIT)
    return (
        c.alpha() >= 128
        and abs(c.red() - pit.red()) < 40
        and abs(c.green() - pit.green()) < 40
        and abs(c.blue() - pit.blue()) < 40
    )


def _coloured_pieces(img: QImage) -> int:
    on = {
        (x, y)
        for y in range(img.height())
        for x in range(img.width())
        if img.pixelColor(x, y).alpha() >= 128 and not _is_pit(img.pixelColor(x, y))
    }
    pieces = 0
    while on:
        pieces += 1
        todo = [on.pop()]
        while todo:
            x, y = todo.pop()
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    if (x + dx, y + dy) in on:
                        on.remove((x + dx, y + dy))
                        todo.append((x + dx, y + dy))
    return pieces


@pytest.mark.parametrize("name", ["star-16", "star-paused-16"])
def test_star_16_pierced_and_whole(qapp, name):
    img = _star(name, 16)
    assert any(_is_pit(img.pixelColor(x, y)) for x in (7, 8, 9) for y in (7, 8, 9))
    assert _coloured_pieces(img) == 1


@pytest.mark.parametrize("name", ["star-24", "star-paused-24"])
def test_star_24_pierced(qapp, name):
    assert _is_pit(_star(name, 24).pixelColor(12, 12))


@pytest.mark.parametrize(
    ("name", "rim"),
    [
        ("star-16", RIM_16),
        ("star-paused-16", RIM_16),
        ("star-24", RIM_24),
        ("star-paused-24", RIM_24),
    ],
)
def test_star_rim_path_is_locked(name, rim):
    first = ET.fromstring(art.svg_bytes(name)).find(".//{*}path")
    assert first is not None
    assert first.get("d") == rim
    assert first.get("fill") == PIT


def test_star_pixmap_sizes_and_states(qapp):
    assert art.star_pixmap(16).width() == 16
    assert art.star_pixmap(20).size().width() == 20
    live, paused = art.star_pixmap(24).toImage(), art.star_pixmap(24, "paused").toImage()
    assert live != paused
    assert art.star_pixmap(64).width() == 64  # 32 and above use the 32 drawing


def test_tint_is_exact_and_keeps_alpha(qapp):
    img = art.symbol_image("ring", 48, 48, R_RARE, 1.0).convertToFormat(QImage.Format.Format_ARGB32)
    want = QColor(R_RARE)
    opaque = 0
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            if c.alpha() == 255:
                opaque += 1
                assert (c.red(), c.green(), c.blue()) == (want.red(), want.green(), want.blue())
    assert opaque > 0
    assert _alpha_share(img, 1, 254) > 0  # shade planes stay translucent


def test_aspect_kept_and_centred(qapp):
    img = art.symbol_image("belt", 96, 96, "#FFFFFF", 1.0)  # a 2:1 symbol in a square box
    rows = [y for y in range(96) for x in range(96) if img.pixelColor(x, y).alpha() > 0]
    assert 24 <= min(rows) and max(rows) <= 71  # the 96x48 drawing sits in the middle half


def test_dpr_scales_pixels(qapp):
    img = art.symbol_image("ring", 48, 48, "#FFFFFF", 2.0)
    assert (img.width(), img.height()) == (96, 96)
    assert img.devicePixelRatio() == 2.0


def test_star_pixmap_dpr(qapp):
    pm = art.star_pixmap(16, "live", 2.0)
    assert (pm.width(), pm.height()) == (32, 32)
    assert pm.devicePixelRatio() == 2.0
    assert art.star_pixmap(16).devicePixelRatio() == 1.0


def test_cache_hit_and_clear(qapp):
    art.clear_cache()
    a = art.symbol_image("ring", 48, 48, "#FF0000", 1.0)
    b = art.symbol_image("ring", 48, 48, QColor("#FF0000"), 1.0)
    assert a.cacheKey() == b.cacheKey()
    assert art.symbol_image("ring", 48, 48, "#00FF00", 1.0).cacheKey() != a.cacheKey()
    assert art._symbol_image.cache_info().currsize == 2
    art.clear_cache()
    assert art._symbol_image.cache_info().currsize == 0


def test_grain_brush(qapp):
    brush = art.grain_brush()
    assert not brush.texture().isNull()
    assert brush is art.grain_brush()


def test_every_gear_slot_maps_to_a_shipped_symbol():
    slots = {*POB_GEAR_SLOTS, *MAIN_SLOTS, *SMALL_SLOTS}
    for slot in slots:
        assert slot in art.SLOT_SYMBOL, slot
        assert art.symbol_for(slot, None) in art.SYMBOLS
    assert art.symbol_for("Weapon 1", None) == "weapon"
    assert art.symbol_for("Helmet", None) == "helmet"
    assert art.symbol_for("Flask 2", None) == "mana-flask"
    assert art.symbol_for("Jewel:1", None) == "unknown"


def test_class_symbols_follow_item_class():
    assert art.symbol_for("Weapon 1", "Wands") == "wand"
    assert art.symbol_for("Weapon 2 Swap", "Bucklers") == "shield"
    assert art.symbol_for("Weapon 1", "Axes of Doom") == "weapon"
    assert art.symbol_for("Helmet", "Wands") == "helmet"  # only weapon slots take a class symbol
    assert set(art.CLASS_SYMBOL.values()) <= art.SYMBOLS
    # every class the base-name fallback in core.services can return has a symbol
    assert set(_CLASS_BY_LAST_WORD.values()) <= set(art.CLASS_SYMBOL)


def test_shading_darkens_the_foot_and_small_marks_stay_flat(qapp):
    flat = art.symbol_image("body", 80, 120, "#F2E274", 1.0)
    shaded = art.symbol_image("body", 80, 120, "#F2E274", 1.0, shade=True)
    solid = [y for y in range(120) if flat.pixelColor(40, y).alpha() == 255]
    top, foot = solid[0], solid[-1]
    assert shaded.pixelColor(40, foot).lightness() < flat.pixelColor(40, foot).lightness() - 20
    assert shaded.pixelColor(40, top).lightness() > shaded.pixelColor(40, foot).lightness()
    assert shaded.pixelColor(0, 0).alpha() == 0  # nothing painted outside the silhouette


@pytest.mark.parametrize("px", [1, 2])
def test_lit_edge_keeps_only_the_upper_left_edges(qapp, px):
    block = QImage(20, 20, QImage.Format.Format_ARGB32_Premultiplied)
    block.fill(0)
    p = QPainter(block)
    p.fillRect(4, 4, 12, 12, QColor("white"))
    p.end()
    rim = art._lit_edge(block, px)
    light = round(0.35 * 255)
    for i in range(px):
        assert rim.pixelColor(4 + i, 10).alpha() == pytest.approx(light, abs=1)  # left
        assert rim.pixelColor(10, 4 + i).alpha() == pytest.approx(light, abs=1)  # top
    for x, y in ((4 + px, 10), (10, 4 + px), (15, 10), (10, 15), (3, 10)):
        assert rim.pixelColor(x, y).alpha() == 0, (x, y)


@pytest.mark.parametrize("dpr", [1.0, 2.0])
def test_lit_edge_is_on_shaded_gear_only_and_cached(qapp, monkeypatch, dpr):
    def draw(shade: bool):
        return art.symbol_image("body", 80, 120, "#F2E274", dpr, shade=shade)

    rims = []
    real = art._lit_edge
    monkeypatch.setattr(art, "_lit_edge", lambda img, px: rims.append(px) or real(img, px))
    art.clear_cache()
    draw(False)
    assert rims == []
    lit = draw(True)
    assert draw(True) is lit and rims == [round(dpr)]
    assert lit.devicePixelRatio() == dpr
    assert lit.pixelColor(0, 0).alpha() == 0  # nothing painted outside the silhouette
