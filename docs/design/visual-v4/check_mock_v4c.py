"""v4c fix-round checks for mock.html (sibling of check_mock_v4b.py, which stays as it was).

Reuses check_mock_v4b's MEASURE, kbd_focus and behaviour, and adds:
- left column overflow (scrollHeight - clientHeight) for default / set2 / pin / hover / capture x custom / native bar,
  at 1180x760 and 960x640, in Chromium and Firefox;
- tooltip placement for every slot, hover and pinned, Set 1 and Set 2: overlap with #left, inside the tray, cover of its slot;
- slot gaps: smallest edge gap between any two slots and whether 2 px focus rings (offset 2) can touch;
- tab boxes: whole-pixel edges and overlaps (Firefox at 960 was the failing case);
- long character name: ellipsis and full-name tooltip; Home / End on tabs and on the doll;
- contrast of the changed pairs (from contrast_v4 tokens) and the star coordinates (from symbols/*.svg).

Run: cd C:/Development/poe-coach && uv run --no-project --with playwright python <this file>
Writes: <v4>/shots/*.png (Chromium every state, Firefox default), <v4>/check-mock-v4c.json, <v4>/check-mock-v4c.txt
"""

import json
import math
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_mock_v4b as v4b  # noqa: E402  (MEASURE, kbd_focus, behaviour)
from contrast_v4 import T, cr  # noqa: E402

SHOTS = HERE / "shots"
SIZES = [(1180, 760), (960, 640)]
LONG = "Vesperine of the Drowned Choir"
FIT_STATES = [
    ("default", ""),
    ("set2", "set=2"),
    ("pin", "pin=Body%20Armour"),
    ("hover", "hover=Weapon%201"),
    ("capture", "capture=1"),
]
SHOT_STATES = [
    ("default", ""),
    ("hover-boots-unknown", "?hover=Boots"),
    ("hover-weapon1", "?hover=Weapon%201"),
    ("hover-ring1", "?hover=Ring%201"),
    ("pin-body-unique", "?pin=Body%20Armour"),
    ("pin-helmet-captured", "?pin=Helmet"),
    ("pin-ring2-empty", "?pin=Ring%202"),
    ("set2", "?set=2"),
    ("set2-pin-weapon2-ghost", "?set=2&pin=Weapon%202"),
    ("capture", "?capture=1"),
    ("native-titlebar", "?titlebar=native"),
    ("native-capture", "?titlebar=native&capture=1"),
    ("keyboard-focus", "#kbd"),
    ("long-name", "?name=" + LONG.replace(" ", "%20")),
]
out: list[str] = []


def log(s: str = "") -> None:
    print(s)
    out.append(s)


FIT = r"""
async () => {
  await document.fonts.ready; await new Promise(r => setTimeout(r, 300));
  const l = document.querySelector('#left'), R = e => e.getBoundingClientRect();
  const vis = [...l.children].filter(e => getComputedStyle(e).display !== 'none' && !e.hidden);
  const last = vis[vis.length - 1], btns = [...l.querySelectorAll('.foot .btn')];
  return { over: l.scrollHeight - l.clientHeight, client: l.clientHeight, content: l.scrollHeight,
           spare: +(R(l).bottom - R(last).bottom).toFixed(1),
           ring_room: +(R(l).bottom - Math.max(...btns.map(b => R(b).bottom))).toFixed(1),
           hidden: [...l.querySelectorAll('.facts-stone, .foot .ver')].filter(e => getComputedStyle(e).display === 'none').map(e => e.className) };
}
"""

TIPS = r"""
async () => {
  await document.fonts.ready; await new Promise(r => setTimeout(r, 200));
  const R = e => e.getBoundingClientRect();
  const inter = (a, b) => Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) * Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
  const left = R(document.querySelector('#left')), trayR = R(document.querySelector('#tray')), tipEl = document.querySelector('#tip');
  const rows = [];
  for (const n of [1, 2]) {
    setSet(n, false);
    for (const s of cells) {
      if (n === 2 && !s.weapon) continue;
      for (const pinIt of [false, true]) {
        if (pinned) unpin(false); hideTip();
        pinIt ? pin(s) : showTip(s, false);
        const t = R(tipEl), sr = R(s.el), nail = R(s.el.querySelector('.nail'));
        rows.push({ set: n, key: s.key, mode: pinIt ? 'pin' : 'hover', side: tipEl.dataset.side,
          left_overlap: +inter(t, left).toFixed(1),
          nail_covered: pinIt && inter(t, nail) > 0,
          in_tray: t.left >= trayR.left - 0.5 && t.right <= trayR.right + 0.5 && t.top >= trayR.top - 0.5 && t.bottom <= trayR.bottom + 0.5,
          covers_slot_pct: Math.round(100 * inter(t, sr) / (sr.width * sr.height)), tip: `${t.width.toFixed(0)}x${t.height.toFixed(0)}` });
      }
    }
  }
  if (pinned) unpin(false); hideTip(); setSet(1, false);
  return rows;
}
"""

GAPS = r"""
() => {
  const sl = [...document.querySelectorAll('.slot')].map(e => [e.dataset.key, e.getBoundingClientRect()]);
  let min = [Infinity, ''];
  const pairs = {};
  for (let i = 0; i < sl.length; i++) for (let j = i + 1; j < sl.length; j++) {
    const [ka, a] = sl[i], [kb, b] = sl[j];
    const gx = Math.max(b.left - a.right, a.left - b.right), gy = Math.max(b.top - a.bottom, a.top - b.bottom);
    const gap = Math.max(gx, gy);
    if (gap < min[0]) min = [gap, `${ka}|${kb}`];
    if (ka.startsWith('Charm') && kb.startsWith('Charm')) pairs.charm = +gap.toFixed(2);
    if (ka === 'Helmet' && kb === 'Body Armour') pairs.helmet_body = +gap.toFixed(2);
    if (ka === 'Amulet' && kb === 'Ring 2') pairs.amulet_ring2 = +gap.toFixed(2);
    if (ka === 'Weapon 1' && kb === 'Gloves') pairs.weapon1_gloves = +gap.toFixed(2);
  }
  // 2 px ring at 2 px offset reaches 4 px out of each slot: rings touch when the gap is under 8 px
  return { min_gap: +min[0].toFixed(2), min_pair: min[1], rings_clear: min[0] >= 8, pairs, cell: document.querySelector('#doll').dataset.cell };
}
"""

TABS = r"""
() => {
  const t = [...document.querySelectorAll('.tab')].map(e => e.getBoundingClientRect());
  const frac = v => Math.abs(v - Math.round(v)) > 0.001;
  const ov = [];
  for (let i = 0; i + 1 < t.length; i++) { const o = t[i].right - t[i + 1].left; if (o > 0.0001) ov.push(`${i}/${i + 1} ${o.toFixed(4)}`); }
  return { edges: t.map(r => `${r.left}-${r.right}`).join(' '), fractional: t.some(r => frac(r.left) || frac(r.right)), overlaps: ov };
}
"""

NAME = r"""
async () => {
  await document.fonts.ready; await new Promise(r => setTimeout(r, 200));
  const n = document.querySelector('#plate .name'), cs = getComputedStyle(n);
  return { text: n.textContent, cut: n.scrollWidth > n.clientWidth, title: n.getAttribute('title'), ellipsis: cs.textOverflow,
           box: `${n.clientWidth}x${n.clientHeight}`, plate_h: document.querySelector('#plate').getBoundingClientRect().height,
           sub_top: +(document.querySelector('#plate .sub').getBoundingClientRect().top - document.querySelector('#plate').getBoundingClientRect().top).toFixed(1) };
}
"""


def keys(page) -> list[str]:
    ev = page.evaluate
    r = []
    page.focus(".tab[aria-selected=true]")
    seq = []
    SEL = "document.querySelector('.tab[aria-selected=true]').textContent"
    for k in ("End", "Home", "ArrowLeft", "Home", "ArrowRight", "End", "ArrowRight"):
        page.keyboard.press(k)
        seq.append(f"{k}->{ev('document.activeElement.textContent.trim()')}/{ev(SEL)}")
    r.append("tabs (focus/selected): " + ", ".join(seq))
    page.evaluate("selectTab(tabs[0])")
    page.focus('.slot[data-key="Weapon 1"]')
    page.keyboard.press("End")
    e = ev("document.activeElement.dataset.key")
    page.keyboard.press("Home")
    r.append(f"doll End -> '{e}', Home -> '{ev('document.activeElement.dataset.key')}'")
    return r


def stars() -> list[str]:
    r = []
    for f in sorted((HERE / "symbols").glob("star*.svg")):
        txt = f.read_text(encoding="utf-8")
        nums = [
            float(x)
            for d in re.findall(r' d="([^"]+)"', txt)
            for x in re.findall(r"-?\d+(?:\.\d+)?", d)
        ]
        half = sorted({x for x in nums if x != int(x)})
        r.append(f"{f.name}: {len(nums) // 2} points, non-integer coords {half or 'none'}")
    for name, size in (("star-16.svg", 16), ("star-24.svg", 24)):
        d = re.findall(r' d="([^"]+)"', (HERE / "symbols" / name).read_text(encoding="utf-8"))[0]
        pts = [tuple(map(float, p)) for p in re.findall(r"(-?\d+(?:\.\d+)?) (-?\d+(?:\.\d+)?)", d)]
        c = size / 2
        rad = [math.dist(p, (c, c)) for p in pts]
        ang = [round(math.degrees(math.atan2(p[0] - c, c - p[1])) % 360, 1) for p in pts[0::2]]
        r.append(f"{name} rim {pts}")
        r.append(
            f"   tip radii {[round(x, 2) for x in rad[0::2]]}, tip angles {ang}, valley radii {[round(x, 2) for x in rad[1::2]]}, "
            f"mirror symmetric {all((size - x, y) in pts for x, y in pts)}"
        )
    return r


def contrast() -> list[str]:
    pairs = [
        ("empty/ghost frame at rest, IRON on PIT (was IRON_DIM 1.73)", "IRON", "PIT", 3.0),
        ("empty/ghost frame on hover/focus, IRON on BLOCK", "IRON", "BLOCK", 3.0),
        ("old rest frame, IRON_DIM on PIT", "IRON_DIM", "PIT", 1.0),
        ("empty symbol at rest (unchanged decor), IRON_DIM on PIT", "IRON_DIM", "PIT", 1.0),
        ("focus ring MOLTEN on GROUND (tray)", "MOLTEN", "GROUND", 3.0),
    ]
    return [
        f"{n}: {T[a]} on {T[b]} = {cr(T[a], T[b]):.2f}:1 (need {need}) {'PASS' if cr(T[a], T[b]) >= need else 'FAIL'}"
        for n, a, b, need in pairs
    ]


def run() -> dict:
    res: dict = {
        "fit": {},
        "tips": {},
        "gaps": {},
        "tabs": {},
        "name": {},
        "keys": {},
        "measure": {},
    }
    lone = HERE / "lone-mock" / "mock.html"
    lone.parent.mkdir(exist_ok=True)
    lone.write_bytes((HERE / "mock.html").read_bytes())
    url = lone.resolve().as_uri()
    with sync_playwright() as pw:
        for bname in ("chromium", "firefox"):
            browser = getattr(pw, bname).launch()
            for w, h in SIZES:
                for bar in ("custom", "native"):
                    for st, qs in FIT_STATES:
                        q = "&".join(
                            x for x in (qs, "titlebar=native" if bar == "native" else "") if x
                        )
                        page = browser.new_page(viewport={"width": w, "height": h})
                        page.goto(url + ("?" + q if q else ""))
                        res["fit"][f"{bname} {w}x{h} {bar} {st}"] = page.evaluate(FIT)
                        if st == "default":
                            res["tabs"][f"{bname} {w}x{h} {bar}"] = page.evaluate(TABS)
                            res["gaps"][f"{bname} {w}x{h} {bar}"] = page.evaluate(GAPS)
                            res["tips"][f"{bname} {w}x{h} {bar}"] = page.evaluate(TIPS)
                        page.close()
                for st, qs in SHOT_STATES:
                    page = browser.new_page(viewport={"width": w, "height": h})
                    msgs: list[str] = []
                    page.on(
                        "console",
                        lambda m, msgs=msgs: (
                            msgs.append(m.text[:120]) if m.type in ("error", "warning") else None
                        ),
                    )
                    page.on("pageerror", lambda e, msgs=msgs: msgs.append(f"pageerror {e}"))
                    page.goto(url + (qs if qs.startswith("?") else ""))
                    note = v4b.kbd_focus(page) if qs == "#kbd" else ""
                    r = page.evaluate(v4b.MEASURE)
                    r["console"] = msgs
                    if note:
                        r["keyboard"] = note
                    if st == "long-name":
                        res["name"][f"{bname} {w}x{h}"] = page.evaluate(NAME)
                    res["measure"][f"{bname} {w}x{h} {st}"] = r
                    if bname == "chromium" or st == "default":
                        page.screenshot(path=str(SHOTS / f"{bname}-{w}x{h}-{st}.png"))
                    page.close()
            for fn in (
                v4b.behaviour,
                keys,
            ):  # fresh page each: keys() leaves focus on a slot, which would spoil the dwell test
                page = browser.new_page(viewport={"width": 1180, "height": 760})
                page.goto(url)
                page.evaluate("document.fonts.ready")
                res["keys"].setdefault(bname, []).extend(fn(page))
                page.close()
            browser.close()
    return res


def report(res: dict) -> None:
    log(
        "# check-mock-v4c: v4c fix round, measured in Chromium and Firefox (Playwright), lone copy of mock.html from file://"
    )
    log(
        "\n## 1. Left column: overflow = scrollHeight - clientHeight (0 = no scroll); spare = px under the last stone"
    )
    for b in ("chromium", "firefox"):
        for w, h in SIZES:
            log(f"\n{b} {w}x{h}" + ("" if w == 1180 else " (scroll allowed)"))
            log(f"   {'state':<9} {'custom bar':<36} native caption")
            for st, _ in FIT_STATES:
                cells = []
                for bar in ("custom", "native"):
                    f = res["fit"][f"{b} {w}x{h} {bar} {st}"]
                    cells.append(
                        f"over {f['over']:>3} ({f['content']}/{f['client']}), spare {f['spare']:>5}"
                    )
                log(f"   {st:<9} {cells[0]:<36} {cells[1]}")
    worst = max(v["over"] for k, v in res["fit"].items() if "1180x760" in k)
    log(
        f"\n1180x760 worst overflow over all states, both bars, both browsers: {worst} -> {'PASS' if worst <= 0 else 'FAIL'}"
    )
    cap = res["fit"]["chromium 1180x760 native capture"]
    log(
        f"capture hides: {cap['hidden']}; foot buttons' focus-ring room at 1180 native capture: {cap['ring_room']} px (ring needs 4)"
    )

    log("\n## 2. Tooltips (every slot, hover and pinned, Set 1 + Set 2 weapons)")
    for k, rows in res["tips"].items():
        bad = [r for r in rows if r["left_overlap"] > 0 or not r["in_tray"] or r["nail_covered"]]
        cover = [
            f"{r['key']} {r['mode']} {r['covers_slot_pct']}%"
            for r in rows
            if r["covers_slot_pct"] > 0
        ]
        sides = {}
        for r in rows:
            sides[r["side"]] = sides.get(r["side"], 0) + 1
        log(
            f"{k}: {len(rows)} tips, over stats column {len([r for r in rows if r['left_overlap'] > 0])}, outside tray {len([r for r in rows if not r['in_tray']])}, "
            f"pinned nail covered {len([r for r in rows if r['nail_covered']])}, "
            f"sides {sides}; covering own slot: {cover or 'none'}" + (f"; BAD {bad}" if bad else "")
        )

    log("\n## 3. Slot gaps (focus ring = 2 px at 2 px offset, so rings touch under 8 px)")
    for k, g in res["gaps"].items():
        log(
            f"{k}: cell {g['cell']}, min gap {g['min_gap']} ({g['min_pair']}), rings clear {g['rings_clear']}, pairs {g['pairs']}"
        )

    log("\n## 4. Tabs (whole-pixel edges, overlaps between neighbours)")
    for k, t in res["tabs"].items():
        log(
            f"{k}: fractional edges {t['fractional']}, overlaps {t['overlaps'] or 'none'}; edges {t['edges']}"
        )

    log("\n## 5. Keys and behaviour (1180x760)")
    for b, rows in res["keys"].items():
        log(f"{b}:")
        for r in rows:
            log(f"   {r}")

    log(f"\n## 6. Long name (?name={LONG})")
    for k, n in res["name"].items():
        log(f"{k}: {n}")

    log("\n## 7. Contrast of changed pairs (contrast_v4 tokens)")
    for s in contrast():
        log(s)

    log("\n## 8. Star coordinates (symbols/)")
    for s in stars():
        log(s)

    log(
        "\n## 9. v4b general measure per state (page scroll, overlaps, clipping, text, tip, console)"
    )
    for k, v in res["measure"].items():
        keep = {
            f: val
            for f, val in v.items()
            if f
            in (
                "page_scroll",
                "left_col",
                "slot_overlaps",
                "slot_touching",
                "control_overlaps",
                "clipped",
                "under_12px",
                "smcp_with_digits",
                "elided",
                "tip",
                "running_animations",
                "console",
                "keyboard",
            )
            and not (
                val in ([], None, "")
                and f not in ("slot_overlaps", "slot_touching", "control_overlaps", "clipped")
            )
        }
        log(f"{k}: " + "; ".join(f"{f} {val}" for f, val in keep.items()))


if __name__ == "__main__":
    res = run()
    report(res)
    (HERE / "check-mock-v4c.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    (HERE / "check-mock-v4c.txt").write_text("\n".join(out) + "\n", encoding="utf-8")
