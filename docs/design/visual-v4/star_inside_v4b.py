"""Containment check for the star drawings: every coloured facet and the centre must lie inside the rim outline.

Run: cd C:/Development/poe-coach && QT_QPA_PLATFORM=offscreen uv run python <this file>
Prints one line per star file; appends nothing anywhere else.
"""

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from PySide6.QtCore import QPointF
from PySide6.QtGui import QPainterPath

SYM = Path(__file__).resolve().parent / "symbols"
TOK = re.compile(r"[MLZ]|-?\d+(?:\.\d+)?")


def path(d: str) -> list[QPainterPath]:
    subs, cur, t = [], None, TOK.findall(d)
    i = 0
    while i < len(t):
        c = t[i]
        if c == "M":
            cur = QPainterPath(QPointF(float(t[i + 1]), float(t[i + 2])))
            i += 3
        elif c == "L":
            cur.lineTo(float(t[i + 1]), float(t[i + 2]))
            i += 3
        elif c == "Z":
            cur.closeSubpath()
            subs.append(cur)
            i += 1
        else:  # implicit L
            cur.lineTo(float(t[i]), float(t[i + 1]))
            i += 2
    return subs


for f in sorted(SYM.glob("star-*.svg")):
    if f.stem.startswith(("star-five", "star-six", "star-struck")):
        continue
    ps = [
        el for el in ET.fromstring(f.read_text(encoding="utf-8")).iter() if el.tag.endswith("path")
    ]
    rim = path(ps[0].get("d"))[0]
    rim_poly = rim.toFillPolygon()
    out = []
    for el in ps[1:]:
        for sp in path(el.get("d")):
            pts = [sp.elementAt(k) for k in range(sp.elementCount())]
            bad = [
                (p.x, p.y)
                for p in pts
                if not rim.contains(QPointF(p.x, p.y))
                and not rim_poly.containsPoint(
                    QPointF(p.x, p.y),
                    __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.FillRule.OddEvenFill,
                )
            ]
            # vertices exactly on the rim edge count as inside; test a point nudged 1% toward the facet centroid
            cx = sum(p.x for p in pts) / len(pts)
            cy = sum(p.y for p in pts) / len(pts)
            bad = [
                (x, y)
                for (x, y) in bad
                if not rim.contains(QPointF(x + (cx - x) * 0.01, y + (cy - y) * 0.01))
            ]
            if bad:
                out.append(f"{el.get('fill')} {bad}")
            elif not rim.subtracted(sp).boundingRect().isValid():
                pass
    print(f"{f.name}: facets and centre inside rim: {'YES' if not out else 'NO ' + '; '.join(out)}")
