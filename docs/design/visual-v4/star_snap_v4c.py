"""Search whole-pixel rims for the 16 and 24 px star (v4c fix 7): six points, one up, mirror symmetric.

Scores how even the six points stay when every rim vertex is an integer: tip length, kite area (centre, valley, tip,
valley), point base/height, tip angle error from 60 degrees, and the inner/outer ratio against the approved 0.366.
Run: python star_snap_v4c.py
"""

import itertools
import math


def shoelace(pts):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))) / 2


def metrics(c, top, side, dval, hval):
    C = (c, c)
    T = (c, top)  # top tip
    S = (c + side[0], c - side[1])  # upper-right tip
    D = (c + dval[0], c - dval[1])  # upper-right diagonal valley
    Dl = (c - dval[0], c - dval[1])
    Hv = (c + hval, c)  # right valley
    top_k = shoelace([C, Dl, T, D])
    side_k = shoelace([C, D, S, Hv])

    def bh(tip, a, b):
        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        return math.dist(a, b) / max(1e-6, math.dist(tip, mid))

    L = [math.dist(C, T), math.dist(C, S)]
    R = [math.dist(C, D), math.dist(C, Hv)]
    ang = math.degrees(math.atan2(S[0] - c, c - S[1]))
    ratio = (2 * R[1] + 4 * R[0]) / 6 / ((2 * L[0] + 4 * L[1]) / 6)
    return dict(
        area=(top_k, side_k),
        bh=(bh(T, Dl, D), bh(S, D, Hv)),
        L=L,
        R=R,
        ang=ang,
        ratio=ratio,
        pts=[T, D, S, Hv],
    )


def score(m, want=0.366):
    a = min(m["area"]) / max(m["area"])
    b = min(m["bh"]) / max(m["bh"])
    l = min(m["L"]) / max(m["L"])
    r = min(m["R"]) / max(m["R"])
    return (
        (1 - a) + (1 - b) + (1 - l) + (1 - r) + abs(m["ang"] - 60) / 60 + 2 * abs(m["ratio"] - want)
    )


def run(size, current):
    c = size // 2
    print(f"\n== {size} px, centre {c}")
    m = metrics(c, *current)
    print(
        f"current: score {score(m):.3f} area {m['area'][0]:.2f}/{m['area'][1]:.2f} b/h {m['bh'][0]:.2f}/{m['bh'][1]:.2f} "
        f"L {m['L'][0]:.2f}/{m['L'][1]:.2f} R {m['R'][0]:.2f}/{m['R'][1]:.2f} ang {m['ang']:.1f} ratio {m['ratio']:.3f}"
    )
    res = []
    rng = range(1, c)
    for top in (0, 1, 2):
        for sx, sy, dx, dy, h in itertools.product(rng, rng, rng, rng, rng):
            if (
                c + sx > size
                or math.dist((0, 0), (sx, sy)) < c - 2
                or dy >= c - top - 1
                or sy <= dy - 1
            ):
                continue
            m = metrics(c, top, (sx, sy), (dx, dy), h)
            if not (0.25 < m["ratio"] < 0.5):
                continue
            res.append((score(m), top, (sx, sy), (dx, dy), h, m))
    res.sort(key=lambda r: r[0])
    for s, top, side, d, h, m in res[:10]:
        print(
            f"score {s:.3f} top {top} side {side} diag {d} horiz {h}: area {m['area'][0]:.1f}/{m['area'][1]:.1f} "
            f"b/h {m['bh'][0]:.2f}/{m['bh'][1]:.2f} L {m['L'][0]:.2f}/{m['L'][1]:.2f} R {m['R'][0]:.2f}/{m['R'][1]:.2f} "
            f"ang {m['ang']:.1f} ratio {m['ratio']:.3f} pts {m['pts']}"
        )


# "current" = the drawings now in symbols/: 16 px is the owner's thin whole-pixel choice (ratio 0.268), 24 px the
# whole-pixel snap (0.366). The v4b half-pixel originals were 16 (0, (7, 4), (1.5, 2.5), 3) and 24 (1, (9.5, 5.5), (2, 3.5), 4).
run(16, (0, (7, 4), (1, 2), 2))
run(24, (0, (10, 6), (2, 4), 4))
