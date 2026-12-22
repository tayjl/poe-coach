"""Check the v4 Stage A pages in real Firefox and Chromium, each opened as a lone copy from file:// (no server).

Based on visual-v3/check_pages.py. Per browser x page: fonts loaded, external refs, images decoded, console errors,
horizontal clipping of text boxes, and (specimens) the HTML side of the figure probe: widths of "1111" and "0000"
with lnum+tnum per family, and whether smcp changes the width. Screenshots go to page-shots/ (not shots/,
which is the Stage B folder).

Run: cd C:/Development/poe-coach && uv run --no-project --with playwright --with pillow python <this file>
Writes: <v4>/page-shots/*.png, <v4>/check-pages-v4.json and prints a summary.
"""

import json
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
SHOTS = HERE / "page-shots"
SHOTS.mkdir(exist_ok=True)
PAGES = ["proof.html", "font-specimens.html"]

PROBE = r"""
async () => {
  await document.fonts.ready;
  await new Promise(r => setTimeout(r, 300));
  const fams = [...new Set([...document.fonts].filter(f => f.status === 'loaded').map(f => f.family.replace(/"/g, '') + ' ' + f.weight))];
  const external = [...document.querySelectorAll('link[href], img[src], script[src]')]
    .map(e => e.getAttribute('href') || e.getAttribute('src')).filter(h => h && !h.startsWith('#') && !h.startsWith('data:'));
  const imgs = [...document.images].map(i => `${i.naturalWidth}x${i.naturalHeight}`);
  const broken = [...document.images].filter(i => !i.complete || i.naturalWidth === 0).length;
  const issues = [];
  for (const el of document.querySelectorAll('body *')) {
    if (el.offsetParent === null || el.closest('.scroll') || el.tagName === 'PRE') continue;
    const s = getComputedStyle(el);
    if (el.clientWidth > 0 && el.scrollWidth > el.clientWidth + 1 && s.overflowX !== 'visible')
      issues.push(`h-clip ${el.tagName}.${el.className} "${(el.textContent || '').trim().slice(0, 30)}"`);
  }
  const figs = {};
  for (const [fam, w] of [['Vollkorn', 400], ['Vollkorn', 600], ['Vollkorn SC', 600], ['Fira Sans', 400], ['Fira Sans', 600], ['Junicode', 400], ['Junicode', 600]]) {
    if (!document.fonts.check(`${w} 16px "${fam}"`)) continue;
    const m = (txt, feat) => { const s = document.createElement('span');
      s.style.cssText = `font: ${w} 16px "${fam}"; font-feature-settings: ${feat}; position: absolute; white-space: pre;`;
      s.textContent = txt; document.body.appendChild(s); const v = s.getBoundingClientRect().width; s.remove(); return v.toFixed(2); };
    figs[`${fam} ${w}`] = `tnum 1111=${m('1111', '"lnum","tnum"')} 0000=${m('0000', '"lnum","tnum"')}; plain 1111=${m('1111', 'normal')}; ` +
      `"Grim Halo" plain=${m('Grim Halo', 'normal')} smcp=${m('Grim Halo', '"smcp"')}`;
  }
  return { fonts_loaded: fams.join(', '), external, imgs: imgs.join(' '), broken, issues: issues.slice(0, 10),
           page_w: document.documentElement.scrollWidth, page_h: document.documentElement.scrollHeight,
           figs: document.querySelector('.col.A') ? figs : undefined };
}
"""


def run() -> dict:
    iso = SHOTS / "isolated"
    iso.mkdir(exist_ok=True)
    for p in PAGES:
        (iso / p).write_bytes((HERE / p).read_bytes())
    res = {}
    with sync_playwright() as pw:
        for name in ("firefox", "chromium"):
            try:
                browser = getattr(pw, name).launch()
            except Exception as e:  # noqa: BLE001
                res[name] = {"launch_error": str(e).splitlines()[0][:200]}
                continue
            for p in PAGES:
                page = browser.new_page(viewport={"width": 1280, "height": 800})
                msgs: list[str] = []
                page.on(
                    "console",
                    lambda m, msgs=msgs: (
                        msgs.append(f"{m.type}: {m.text[:160]}")
                        if m.type in ("error", "warning")
                        else None
                    ),
                )
                page.on("pageerror", lambda e, msgs=msgs: msgs.append(f"pageerror: {e}"))
                page.on(
                    "requestfailed",
                    lambda r, msgs=msgs: msgs.append(f"requestfailed: {r.url[-60:]}"),
                )
                page.goto((iso / p).resolve().as_uri())
                r = page.evaluate(PROBE)
                r["console"] = msgs[:8]
                shot = SHOTS / f"{name}-{p.replace('.html', '')}.png"
                page.screenshot(path=str(shot), full_page=True)
                r["shot"] = str(shot)
                res[f"{name} {p}"] = r
                page.close()
            browser.close()
    return res


if __name__ == "__main__":
    res = run()
    for k, v in res.items():
        print(f"== {k}")
        for f, val in v.items():
            if f == "figs" and val:
                for fam, s in val.items():
                    print(f"   fig {fam}: {s}")
            elif val is not None:
                print(f"   {f}: {val}")
    (HERE / "check-pages-v4.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
