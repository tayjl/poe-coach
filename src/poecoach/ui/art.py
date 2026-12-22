"""Symbol, star and grain art for the v4 look: SVG files tinted at paint time, cached per size.

Symbol SVGs are white paths (shade planes at opacity 0.5); `symbol_image` keeps that alpha and
replaces the colour. Stars carry their own colours. Call `clear_cache` when the screen's DPR
changes.
"""

from __future__ import annotations

from functools import cache, lru_cache
from importlib.resources import files
from typing import Literal

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPixmap,
)
from PySide6.QtSvg import QSvgRenderer

from poecoach.ui.theme import BONE, PIT, WARN

ICON_SIZES = (16, 20, 24, 32, 48, 64, 256)
_ITEMS = (
    "amulet belt body boots bow charm crossbow dagger focus gloves helmet life-flask mace "
    "mana-flask quarterstaff quiver ring sceptre shield spear staff sword unknown wand weapon"
).split()
SYMBOLS = frozenset((*_ITEMS, "mark-tick", "mark-warn"))
# star size -> drawing; sizes of 32 and above use the 32 drawing
STAR_FILES = {16: "star-16", 20: "star-16", 24: "star-24", 32: "star-32"}

SLOT_SYMBOL = {
    "Weapon 1": "weapon",
    "Weapon 2": "weapon",
    "Weapon 1 Swap": "weapon",
    "Weapon 2 Swap": "weapon",
    "Weapon 1 Set 3": "weapon",
    "Weapon 2 Set 3": "weapon",
    "Helmet": "helmet",
    "Body Armour": "body",
    "Gloves": "gloves",
    "Boots": "boots",
    "Amulet": "amulet",
    "Ring 1": "ring",
    "Ring 2": "ring",
    "Ring 3": "ring",
    "Belt": "belt",
    "Charm 1": "charm",
    "Charm 2": "charm",
    "Charm 3": "charm",
    "Flask 1": "life-flask",
    "Flask 2": "mana-flask",
}
# keys are the strings core.services.item_class returns
CLASS_SYMBOL = {
    "Wands": "wand",
    "Staves": "staff",
    "Quarterstaves": "quarterstaff",
    "Bows": "bow",
    "Crossbows": "crossbow",
    "Sceptres": "sceptre",
    "Foci": "focus",
    "Quivers": "quiver",
    "Shields": "shield",
    "Bucklers": "shield",
    "Spears": "spear",
    "Daggers": "dagger",
    "One Hand Maces": "mace",
    "Two Hand Maces": "mace",
    "Flails": "mace",
    "One Hand Swords": "sword",
    "Two Hand Swords": "sword",
    "Two Hand Axes": "weapon",  # no axe symbol in the v4 set
}


def symbol_for(slot: str, item_class: str | None) -> str:
    """The symbol for a slot; a weapon slot with a known item class shows that class instead."""
    base = SLOT_SYMBOL.get(slot, "unknown")
    if base == "weapon" and item_class:
        return CLASS_SYMBOL.get(item_class, "weapon")
    return base


@cache
def svg_bytes(name: str) -> bytes:
    return (files("poecoach.ui") / "assets" / "symbols" / f"{name}.svg").read_bytes()


def _render(name: str, w: int, h: int, dpr: float) -> QImage:
    img = QImage(round(w * dpr), round(h * dpr), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(QByteArray(svg_bytes(name)))
    vb = renderer.viewBoxF()
    scale = min(img.width() / vb.width(), img.height() / vb.height())
    tw, th = vb.width() * scale, vb.height() * scale
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(p, QRectF((img.width() - tw) / 2, (img.height() - th) / 2, tw, th))
    p.end()
    return img


def _lit_edge(img: QImage, px: int) -> QImage:
    """The upper-left edges of `img`, `px` device pixels wide, in BONE at 35%."""
    rim = img.copy()
    p = QPainter(rim)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
    for _ in range(3):  # once would leave the translucent shade planes washed over
        p.drawImage(px, px, img)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    light = QColor(BONE)
    light.setAlphaF(0.35)
    p.fillRect(rim.rect(), light)
    p.end()
    return rim


@lru_cache(maxsize=128)
def _symbol_image(name: str, w: int, h: int, rgba: int, dpr100: int, shade: bool) -> QImage:
    dpr = dpr100 / 100
    img = _render(name, w, h, dpr)
    rim = _lit_edge(img, max(1, round(dpr))) if shade else None  # before the tint
    p = QPainter(img)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    p.fillRect(img.rect(), QColor.fromRgba(rgba))
    if shade:  # forged metal: darker towards the foot, the page's grain and a lit upper-left edge
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
        fade = QLinearGradient(0, 0.3 * img.height(), 0, img.height())
        foot = QColor(PIT)
        foot.setAlphaF(0.0)
        fade.setColorAt(0, foot)
        foot.setAlphaF(0.35)
        fade.setColorAt(1, foot)
        p.fillRect(img.rect(), fade)
        for _ in range(3):
            p.fillRect(img.rect(), grain_brush())
        p.drawImage(0, 0, rim)
    p.end()
    img.setDevicePixelRatio(dpr)
    return img


def symbol_image(
    name: str, w: int, h: int, colour: QColor | str, dpr: float, shade: bool = False
) -> QImage:
    """`name` fitted in w x h logical px (aspect kept, centred) and tinted. `shade` is for gear
    cells only; small marks stay flat. Shared: don't mutate."""
    rgba, dpr100 = QColor(colour).rgba(), round(dpr * 100)
    return _symbol_image(name, w, h, rgba, dpr100, shade)


@cache
def star_pixmap(px: int, state: Literal["live", "paused"] = "live", dpr: float = 1.0) -> QPixmap:
    """A `px` x `px` logical star, rendered at px*dpr device pixels. Shared: don't mutate."""
    size = max((s for s in STAR_FILES if s <= px), default=16)
    name = STAR_FILES[size]
    if state == "paused":
        name = name.replace("star-", "star-paused-")
    dev = round(px * dpr)
    pm = QPixmap(dev, dev)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    QSvgRenderer(QByteArray(svg_bytes(name))).render(p, QRectF(0, 0, dev, dev))
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


@cache
def app_icon(state: Literal["live", "paused"] = "live", problem: bool = False) -> QIcon:
    """The star at every icon size; `problem` adds a WARN square badge (bottom-right, PIT rim)."""
    icon = QIcon()
    for px in ICON_SIZES:
        pm = star_pixmap(px, state)
        if problem:
            pm = pm.copy()
            badge = round(px * 0.375)  # 6 px at 16
            rim = max(1, px // 16)
            p = QPainter(pm)
            p.fillRect(px - badge - rim, px - badge - rim, badge + rim, badge + rim, QColor(PIT))
            p.fillRect(px - badge, px - badge, badge, badge, QColor(WARN))
            p.end()
        icon.addPixmap(pm)
    return icon


@cache
def grain_brush() -> QBrush:
    data = (files("poecoach.ui") / "assets" / "grain.png").read_bytes()
    pm = QPixmap()
    pm.loadFromData(data, "PNG")
    return QBrush(pm)


def clear_cache() -> None:
    _symbol_image.cache_clear()
    star_pixmap.cache_clear()
    app_icon.cache_clear()
    grain_brush.cache_clear()
