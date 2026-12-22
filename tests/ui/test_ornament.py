from __future__ import annotations

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from poecoach.ui import ornament
from poecoach.ui.ornament import (
    CUT,
    dashed_path,
    frame_path,
    paint_focus_ring,
    paint_gouge,
    plate_path,
    stone_edges,
    taper_rule,
)

R66 = QRectF(0, 0, 66, 66)


def _render(w: int, h: int, paint) -> QImage:
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(0)
    p = QPainter(img)
    paint(p)
    p.end()
    return img


def _filled(path, w: int = 66, h: int = 66) -> QImage:
    # Integer geometry lands on pixel edges, so coverage is 0 or 255 and counts are exact.
    def go(p: QPainter) -> None:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor(0, 0, 0, 0))
        p.setBrush(QColor("white"))
        p.drawPath(path)

    return _render(w, h, go)


def _count(img: QImage) -> int:
    return sum(
        img.pixelColor(x, y).alpha() > 0 for y in range(img.height()) for x in range(img.width())
    )


def test_normal_frame_area_is_one_pixel_ring():
    assert _count(_filled(frame_path(R66, "Normal", 1))) == 66**2 - 64**2


def test_rare_is_two_rings_with_a_two_pixel_gap():
    img = _filled(frame_path(R66, "Rare", 1))
    # outer ring at 0, inner ring at inset 3 (t + 2): 66^2-64^2 + 60^2-58^2
    assert _count(img) == (66**2 - 64**2) + (60**2 - 58**2)
    assert img.pixelColor(1, 33).alpha() == 0 and img.pixelColor(2, 33).alpha() == 0
    assert img.pixelColor(3, 33).alpha() > 0


@pytest.mark.parametrize("rarity", ["Magic", "Unique"])
def test_magic_and_unique_have_cut_corners(rarity):
    img = _filled(frame_path(R66, rarity, 1))
    for x, y in ((0, 0), (65, 0), (0, 65), (65, 65)):
        assert img.pixelColor(x, y).alpha() == 0
    assert img.pixelColor(33, 0).alpha() > 0  # edges still drawn


def test_dashed_path_runs_four_on_three_off():
    img = _filled(dashed_path(R66, 1))
    row = [img.pixelColor(x, 0).alpha() > 0 for x in range(66)]
    assert row[:14] == ([True] * 4 + [False] * 3) * 2
    col = [img.pixelColor(0, y).alpha() > 0 for y in range(66)]
    assert col[:7] == [True] * 4 + [False] * 3


def test_plate_bottom_edge_depth_follows_cut():
    r = QRectF(0, 0, 100, 20)
    path = plate_path(r)
    pts = [path.elementAt(i) for i in range(path.elementCount())]
    bottom = {round(p.x, 6): r.bottom() - p.y for p in pts if p.y > r.top()}
    for fx, dy in CUT:
        assert bottom[round(fx * 100, 6)] == pytest.approx(dy)
        assert 0 <= dy <= 3


def test_gouge_stays_inside_its_rect():
    r = QRectF(2, 2, 30, 8)
    img = _render(60, 14, lambda p: paint_gouge(p, r))
    assert _count(img) > 0
    for y in range(img.height()):
        for x in range(32, 60):
            assert img.pixelColor(x, y).alpha() == 0
    assert img.pixelColor(2, 6).alpha() > 0  # wide end on the left


def test_painters_draw_without_error():
    def go(p: QPainter) -> None:
        taper_rule(p, QRectF(2, 2, 40, 4), QColor("red"))
        paint_focus_ring(p, QRectF(0, 0, 66, 66))
        stone_edges(p, QRectF(0, 0, 66, 66).toRect())

    img = _render(66, 66, go)
    assert img.pixelColor(2, 33).alpha() > 0  # focus ring, 2 px in
    assert img.pixelColor(33, 33).alpha() == 0


def test_legacy_ornament_api_is_gone():
    for name in ("paint_corners", "paint_lozenge", "Lozenge", "CORNER_SIZE", "LOZENGE_SIZE"):
        assert not hasattr(ornament, name)
