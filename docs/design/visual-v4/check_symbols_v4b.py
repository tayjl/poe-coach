"""Symbol checks for visual v4, Stage B copy of check_symbols_v4.py (brief §5 plus owner decision 3). Validates and measures; it never draws or edits a symbol.

Run: cd C:/Development/poe-coach && QT_QPA_PLATFORM=offscreen uv run python <v4>/check_symbols_v4b.py [names...]
Writes: <v4>/symbols-check-v4b.txt and <v4>/ascii/<name>.txt
"""

import math
import re
import sys
import xml.etree.ElementTree as ET
from collections import deque
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

V4 = Path(__file__).resolve().parent
SYM = V4 / "symbols"
ASCII = V4 / "ascii"
NS = "{http://www.w3.org/2000/svg}"
ONE_BY_ONE = {(48, 48)}
HI = 4  # px per unit for geometry metrics
out: list[str] = []


def log(s: str = "") -> None:
    print(s)
    out.append(s)


# ---------- parsing ----------
TOK = re.compile(r"[MLHVCQZmlhvcqz]|-?\d*\.?\d+")


def parse_d(d: str):
    """Absolute M/L/H/V/C/Q/Z only (what the hand-written files use). Returns subpaths of vertex lists
    plus segment counts."""
    toks = TOK.findall(d)
    i, cmd = 0, None
    subs: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = []
    nums: list[float] = []
    lines = curves = 0
    rel = False
    x = y = 0.0
    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t
            rel = rel or t.islower()
            i += 1
            if t in "Zz":
                lines += 1
                if cur:
                    subs.append(cur)
                cur = []
            continue
        need = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "Q": 4}[cmd.upper()]
        vals = [float(v) for v in toks[i : i + need]]
        nums += vals
        i += need
        c = cmd.upper()
        if c == "M":
            if cur:
                subs.append(cur)
            x, y = vals
            cur = [(x, y)]
            cmd = "L" if cmd == "M" else "l"
            continue
        if c == "L":
            x, y = vals
        elif c == "H":
            x = vals[0]
        elif c == "V":
            y = vals[0]
        elif c == "C":
            x, y = vals[4], vals[5]
            curves += 1
        elif c == "Q":
            x, y = vals[2], vals[3]
            curves += 1
        if c in "LHV":
            lines += 1
        cur.append((x, y))
    if cur:
        subs.append(cur)
    return subs, lines, curves, nums, rel


def area(poly):
    return (
        abs(
            sum(poly[i][0] * poly[i - 1][1] - poly[i - 1][0] * poly[i][1] for i in range(len(poly)))
        )
        / 2
    )


def inside(pt, poly):
    x, y = pt
    hit = False
    for i in range(len(poly)):
        (x1, y1), (x2, y2) = poly[i - 1], poly[i]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            hit = not hit
    return hit


def centroid(poly):
    return (sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly))


def longest(poly):
    return max(math.dist(a, b) for a in poly for b in poly)


# ---------- rendering ----------
def render(data: bytes, w: int, h: int, colour: QColor | None = None) -> QImage:
    r = QSvgRenderer(QByteArray(data))
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r.render(p, QRectF(0, 0, w, h))
    if colour is not None:
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        p.fillRect(img.rect(), colour)
    p.end()
    return img


def alpha(img: QImage) -> list[list[int]]:
    w, h = img.width(), img.height()
    bpl = img.bytesPerLine()
    raw = bytes(img.constBits())
    return [list(raw[r * bpl + 3 : r * bpl + 4 * w : 4]) for r in range(h)]


def mask(a, thr=64):
    return [[1 if v >= thr else 0 for v in row] for row in a]


def bbox(m):
    ys = [y for y, row in enumerate(m) if any(row)]
    xs = [x for x in range(len(m[0])) if any(row[x] for row in m)]
    return min(xs), min(ys), max(xs), max(ys)


def crop(m):
    x0, y0, x1, y1 = bbox(m)
    return [row[x0 : x1 + 1] for row in m[y0 : y1 + 1]]


def iou_centered(a, b):
    ha, wa, hb, wb = len(a), len(a[0]), len(b), len(b[0])
    H, W = max(ha, hb), max(wa, wb)
    oya, oxa, oyb, oxb = (H - ha) // 2, (W - wa) // 2, (H - hb) // 2, (W - wb) // 2
    inter = uni = 0
    for y in range(H):
        for x in range(W):
            va = a[y - oya][x - oxa] if 0 <= y - oya < ha and 0 <= x - oxa < wa else 0
            vb = b[y - oyb][x - oxb] if 0 <= y - oyb < hb and 0 <= x - oxb < wb else 0
            inter += va & vb
            uni += va | vb
    return inter / uni if uni else 0.0


def erode(m, r=1):
    h, w = len(m), len(m[0])
    o = [[0] * w for _ in range(h)]
    for y in range(h):
        for x in range(w):
            if not m[y][x]:
                continue
            ok = 1
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    yy, xx = y + dy, x + dx
                    if not (0 <= yy < h and 0 <= xx < w and m[yy][xx]):
                        ok = 0
                        break
                if not ok:
                    break
            o[y][x] = ok
    return o


def dilate(m, r=1):
    h, w = len(m), len(m[0])
    o = [[0] * w for _ in range(h)]
    for y in range(h):
        for x in range(w):
            if m[y][x]:
                for dy in range(-r, r + 1):
                    for dx in range(-r, r + 1):
                        yy, xx = y + dy, x + dx
                        if 0 <= yy < h and 0 <= xx < w:
                            o[yy][xx] = 1
    return o


def components(m, min_px=1):
    h, w = len(m), len(m[0])
    seen = [[0] * w for _ in range(h)]
    sizes = []
    for y in range(h):
        for x in range(w):
            if m[y][x] and not seen[y][x]:
                q = deque([(y, x)])
                seen[y][x] = 1
                n = 0
                while q:
                    cy, cx = q.popleft()
                    n += 1
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            yy, xx = cy + dy, cx + dx
                            if 0 <= yy < h and 0 <= xx < w and m[yy][xx] and not seen[yy][xx]:
                                seen[yy][xx] = 1
                                q.append((yy, xx))
                sizes.append(n)
    return sorted((s for s in sizes if s >= min_px), reverse=True)


def ascii_dump(a, cols=32):
    h, w = len(a), len(a[0])
    cw = w / cols
    ch = cw * 2  # character cells are about twice as tall as wide
    rows = max(1, round(h / ch))
    lines = []
    for r in range(rows):
        s = ""
        for c in range(cols):
            x0, x1 = int(c * cw), max(int(c * cw) + 1, int((c + 1) * cw))
            y0, y1 = int(r * h / rows), max(int(r * h / rows) + 1, int((r + 1) * h / rows))
            vals = [a[y][x] for y in range(y0, min(y1, h)) for x in range(x0, min(x1, w))]
            cov = sum(1 for v in vals if v >= 64) / len(vals)
            full = sum(1 for v in vals if v >= 192) / len(vals)
            if cov < 0.3:
                s += " "
            elif full >= 0.5:
                s += "#"
            elif full >= 0.2:
                s += "%"
            else:
                s += "+"  # mostly shade
        lines.append(s.rstrip())
    return "\n".join("|" + ln.ljust(cols) + "|" for ln in lines)


# ---------- main ----------
def main() -> int:
    QGuiApplication(sys.argv[:1])
    names = sys.argv[1:] or sorted(
        p.stem for p in SYM.glob("*.svg") if not p.stem.startswith("star-")
    )
    ASCII.mkdir(exist_ok=True)
    flags: list[str] = []
    hi_masks: dict[str, tuple[tuple[int, int], list[list[int]]]] = {}
    log(
        "# check_symbols_v4b: brief §5 checks. Thresholds: coverage 15-55% (8-55% for 96x192: owner decision, thin weapons are correct), mirror >= 0.15, pair <= 0.6, erosion <= 60%, cuts 2-6 per symbol, cut thick end 1.75-3.5 units (openings > 8 units listed apart)"
    )
    for name in names:
        path = SYM / f"{name}.svg"
        raw = path.read_bytes()
        text = raw.decode("utf-8")
        root = ET.fromstring(text)
        vb = [float(v) for v in root.get("viewBox").split()]
        W, H = int(vb[2]), int(vb[3])
        log(f"\n## {name}  canvas {W}x{H} units")
        # 1. whitelist
        bad = []
        for el in root.iter():
            tag = el.tag.replace(NS, "")
            if tag not in ("svg", "title", "g", "path"):
                bad.append(f"element <{tag}>")
            allowed = {
                "svg": {"viewBox", "width", "height"},
                "path": {"d", "fill", "fill-opacity", "fill-rule"},
                "g": {"fill", "fill-opacity", "fill-rule"},
                "title": set(),
            }.get(tag, set())
            for k, v in el.attrib.items():
                if k not in allowed:
                    bad.append(f"attr {k} on <{tag}>")
                if k == "fill" and v.upper() != "#FFFFFF":
                    bad.append(f"fill {v}")
                if k == "fill-opacity" and v != "0.5":
                    bad.append(f"fill-opacity {v}")
        for word in (
            "stroke",
            "transform",
            "<use",
            "<circle",
            "<ellipse",
            "<rect",
            "<line",
            "<polygon",
            "style",
        ):
            if word in text:
                bad.append(f"text contains '{word}'")
        comments = re.findall(r"<!--(.*?)-->", text, re.S)
        has_idea = any(c.strip().startswith("idea:") for c in comments)
        has_acc = any(c.strip().startswith("accident:") for c in comments)
        if not (has_idea and has_acc):
            bad.append("missing idea/accident comment")
        paths = [el for el in root.iter() if el.tag.replace(NS, "") == "path"]
        shade = [p for p in paths if p.get("fill-opacity") == "0.5"]
        if len(shade) > 2:
            bad.append(f"{len(shade)} shade planes (max 2)")
        vert = lines = curves = 0
        off_grid = 0
        rel_used = False
        cut_w: list[float] = []
        nsub = 0
        for p in paths:
            subs, ln, cv, nums, rel = parse_d(p.get("d"))
            rel_used |= rel
            vert += sum(len(s) for s in subs)
            lines += ln
            curves += cv
            off_grid += sum(1 for n in nums if abs(n * 2 - round(n * 2)) > 1e-9)
            nsub += len(subs)
            for s in subs[1:]:
                if inside(centroid(s), subs[0]):
                    cut_w.append(2 * area(s) / longest(s))
        if rel_used:
            bad.append("relative commands")
        lim = (14, 40) if (W, H) in ONE_BY_ONE else (25, 90)
        log(f"1. whitelist: {'PASS' if not bad else 'FAIL ' + '; '.join(bad)}")
        log(
            f"   vertices {vert} (budget {lim[0]}-{lim[1]}){'' if lim[0] <= vert <= lim[1] else '  FLAG'}; "
            f"segments {lines + curves}, curves {curves} = {100 * curves / max(1, lines + curves):.0f}% (max 40%); "
            f"off 0.5 grid: {off_grid}; paths {len(paths)}, subpaths {nsub}, shade planes {len(shade)}"
        )
        openings = [w for w in cut_w if w > 8]
        cuts = [w for w in cut_w if w <= 8]
        bad_cut = [w for w in cuts if not 1.75 <= w <= 3.5]
        log(
            "   cuts (subpaths inside their mass), thick-end estimate 2*area/length in units: "
            + (", ".join(f"{w:.2f}" for w in cuts) or "none")
            + (f"; openings: {', '.join(f'{w:.2f}' for w in openings)}" if openings else "")
            + f"; count {len(cuts)} (2-6)"
            + (f"  FLAG cut width {', '.join(f'{w:.2f}' for w in bad_cut)}" if bad_cut else "")
            + ("" if 2 <= len(cuts) <= 6 else "  FLAG cut count")
        )
        if bad_cut or not 2 <= len(cuts) <= 6:
            flags.append(f"{name}: cuts")
        if bad or not lim[0] <= vert <= lim[1]:
            flags.append(f"{name}: whitelist/budget")
        # 2. renders
        rs = []
        for cell in (60, 49.5):
            for dpr in (1, 1.5):
                w = math.ceil(W * cell / 48 * dpr)
                h = math.ceil(H * cell / 48 * dpr)
                img = render(raw, w, h, QColor("#A39847"))
                ink = sum(1 for row in alpha(img) for v in row if v)
                rs.append(f"{cell}px x{dpr}: {w}x{h} ink {ink}px")
        log("2. QSvgRenderer + SourceIn: " + "; ".join(rs))
        # 3. coverage (hi-res)
        a = alpha(render(raw, W * HI, H * HI))
        tot = W * H * HI * HI
        ink = sum(1 for row in a for v in row if v >= 64)
        shade_px = sum(1 for row in a for v in row if 64 <= v < 192)
        cov = 100 * ink / tot
        floor = 8 if (W, H) == (96, 192) else 15
        log(
            f"3. coverage {cov:.1f}% of canvas (alpha-weighted {100 * sum(map(sum, a)) / 255 / tot:.1f}%); "
            f"shade-only share of ink {100 * shade_px / ink:.1f}% (max 25%)"
            + f"; floor {floor}%"
            + ("" if floor <= cov <= 55 else "  FLAG")
            + ("" if shade_px / ink <= 0.25 else "  FLAG shade")
        )
        if not floor <= cov <= 55 or shade_px / ink > 0.25:
            flags.append(f"{name}: coverage/shade")
        m = mask(a)
        c = crop(m)
        mir = 1 - iou_centered(c, [row[::-1] for row in c])
        log(f"4. mirror score {mir:.3f}" + ("  FLAG (< 0.15)" if mir < 0.15 else ""))
        if mir < 0.15:
            flags.append(f"{name}: mirror {mir:.3f}")
        hi_masks[name] = ((W, H), c)
        comps = components(m, min_px=HI * HI)  # pieces of at least 1 square unit
        log(
            f"   pieces (8-connected, >= 1 unit^2): {len(comps)} (allowed 1-4) sizes in unit^2: "
            + ", ".join(f"{s / HI / HI:.0f}" for s in comps)
        )
        # mass thinner than 2.5 units: opening with radius ~1.25 units removes it
        r = round(1.25 * HI)
        opened = dilate(erode(m, r), r)
        thin = sum(
            1 for y in range(len(m)) for x in range(len(m[0])) if m[y][x] and not opened[y][x]
        )
        log(
            f"   ink in parts thinner than 2.5 units (opening r=1.25u): {100 * thin / ink:.1f}% (tips and edges, info)"
        )
        # 6. erosion at 49.5 px cell
        a2 = alpha(render(raw, math.ceil(W * 49.5 / 48), math.ceil(H * 49.5 / 48)))
        m2 = mask(a2, 128)
        e = erode(m2, 1)
        n2 = sum(map(sum, m2))
        lost = 100 * (n2 - sum(map(sum, e))) / n2
        log(
            f"6. erode 1 px at 49.5 px cell: {lost:.1f}% of ink lost"
            + ("  FLAG (> 60%)" if lost > 60 else "")
        )
        if lost > 60:
            flags.append(f"{name}: erosion {lost:.1f}%")
        # 7. ascii
        dump = ascii_dump(a, 32)
        (ASCII / f"{name}.txt").write_text(
            f"{name} ({W}x{H} units, 32 columns; # mass, % mixed, + shade)\n{dump}\n",
            encoding="utf-8",
        )
        log(f"7. ascii/{name}.txt written")
    # 5. pairs
    log("\n## 5. pair scores (same footprint, centred IoU; flag > 0.6)")
    by_fp: dict[tuple[int, int], list[str]] = {}
    for n, (fp, _) in hi_masks.items():
        by_fp.setdefault(fp, []).append(n)
    any_pair = False
    for fp, ns in sorted(by_fp.items()):
        for i in range(len(ns)):
            for j in range(i + 1, len(ns)):
                any_pair = True
                s = iou_centered(hi_masks[ns[i]][1], hi_masks[ns[j]][1])
                log(
                    f"{ns[i]} vs {ns[j]} ({fp[0]}x{fp[1]}): {s:.3f}" + ("  FLAG" if s > 0.6 else "")
                )
                if s > 0.6:
                    flags.append(f"pair {ns[i]}/{ns[j]} {s:.3f}")
    if not any_pair:
        log("no two symbols share a footprint")
    log("\nFLAGS: " + ("; ".join(flags) if flags else "none"))
    (V4 / "symbols-check-v4b.txt").write_text("\n".join(out) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
