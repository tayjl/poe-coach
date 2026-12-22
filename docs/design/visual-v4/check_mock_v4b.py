"""Check the v4 Stage B pages in real Firefox and Chromium, each opened as a lone copy in an empty folder from file://.

New-named sibling of check_pages_v4.py. mock.html: every state at 1180x760 and 960x640 (page scroll, left column fit,
slot and control overlaps, clipped text, tooltip inside the window, small caps holding digits, text under 12 px, idle
animations, fonts, console), plus behaviour tests (dwell, pin, Esc, keyboard, Set 1 / Set 2, X, click away, capture).
Sheets: fonts, images decoded, console. Screenshots: shots/ (Chromium, every state, both sizes; Firefox default).

Run: cd C:/Development/poe-coach && uv run --no-project --with playwright python <this file>
Writes: <v4>/shots/*.png, <v4>/check-mock-v4b.json, <v4>/check-mock-v4b.txt
"""

import json
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
SHOTS = HERE / "shots"
SHOTS.mkdir(exist_ok=True)
SIZES = [(1180, 760), (960, 640)]
STATES = [
    ("default", ""),
    ("hover-boots-unknown", "?hover=Boots"),
    ("pin-body-unique", "?pin=Body%20Armour"),
    ("pin-helmet-captured", "?pin=Helmet"),
    ("pin-ring2-empty", "?pin=Ring%202"),
    ("set2", "?set=2"),
    ("set2-pin-weapon2-ghost", "?set=2&pin=Weapon%202"),
    ("capture", "?capture=1"),
    ("native-titlebar", "?titlebar=native"),
    ("native-capture", "?titlebar=native&capture=1"),
    ("keyboard-focus", "#kbd"),
]
out: list[str] = []


def log(s: str = "") -> None:
    print(s)
    out.append(s)


MEASURE = r"""
async () => {
  await document.fonts.ready;
  await new Promise(r => setTimeout(r, 600));
  const R = e => e.getBoundingClientRect();
  const vis = e => { const r = R(e); const s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && !e.closest('[hidden]'); };
  const inter = (a, b) => Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) * Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
  const W = innerWidth, H = innerHeight, res = {};
  res.page_scroll = `${document.documentElement.scrollWidth - W}x${document.documentElement.scrollHeight - H}`;
  const left = document.querySelector('#left');
  const lastKid = [...left.children].filter(vis).pop();
  res.left_col = `${left.clientWidth}x${left.clientHeight}, content ${left.scrollHeight}, ${left.scrollHeight > left.clientHeight + 0.5 ? 'SCROLLS by ' + (left.scrollHeight - left.clientHeight) : 'fits, spare ' + (R(left).bottom - R(lastKid).bottom).toFixed(1)}`;
  res.cell = document.querySelector('#doll').dataset.cell;
  const slots = [...document.querySelectorAll('.slot')];
  const ov = [], touch = [];
  for (let i = 0; i < slots.length; i++) for (let j = i + 1; j < slots.length; j++) {
    const a = R(slots[i]), b = R(slots[j]), x = inter(a, b);
    if (x > 0.01) ov.push(`${slots[i].dataset.key}/${slots[j].dataset.key} ${x.toFixed(1)}`);
    else if (Math.abs(a.right - b.left) < 0.5 && a.top < b.bottom && b.top < a.bottom) touch.push(`${slots[i].dataset.key}|${slots[j].dataset.key}`);
  }
  res.slot_overlaps = ov; res.slot_touching = touch;
  const dollR = R(document.querySelector('#doll')), trayR = R(document.querySelector('#tray'));
  res.doll_in_tray = dollR.left >= trayR.left && dollR.right <= trayR.right && dollR.top >= trayR.top && dollR.bottom <= trayR.bottom;
  const ctl = [...document.querySelectorAll('.starbtn, .wordmark, .tab, .status .pip, .status .stxt, .wb, .toolbar > *, .seg .btn, .foot .btn, .banner .btn, .banner .prog')]
    .filter(e => vis(e) && !e.classList.contains('grow') && R(e).width > 1.5);
  const cov = [];
  for (let i = 0; i < ctl.length; i++) for (let j = i + 1; j < ctl.length; j++) {
    if (ctl[i].contains(ctl[j]) || ctl[j].contains(ctl[i])) continue;
    if (ctl[i].parentElement.classList.contains('seg') && ctl[i].parentElement === ctl[j].parentElement) continue;  // shared 1 px edge, by design
    const x = inter(R(ctl[i]), R(ctl[j]));
    if (x > 0.5) cov.push(`${ctl[i].className || ctl[i].tagName}"${ctl[i].textContent.trim().slice(0, 12)}" / ${ctl[j].className || ctl[j].tagName}"${ctl[j].textContent.trim().slice(0, 12)}" ${x.toFixed(1)}`);
  }
  res.control_overlaps = cov;
  const tabsR = R(document.querySelector('.tabs'));
  const gaps = {};
  const sm = document.querySelector('.wordmark'), st = document.querySelector('.status');
  if (vis(sm)) gaps.wordmark_to_tabs = (tabsR.left - R(sm).right).toFixed(1);
  gaps.star_to_tabs = (tabsR.left - R(document.querySelector('.starbtn')).right).toFixed(1);
  const stxt = document.querySelector('.status .stxt');
  const stR = R(stxt).width > 2 ? R(stxt) : R(document.querySelector('.status .pip'));
  gaps.tabs_to_status = (Math.min(stR.left, R(document.querySelector('.status .pip')).left) - tabsR.right).toFixed(1);
  gaps.status_text = R(stxt).width > 2 ? 'shown' : 'hidden (pip keeps name)';
  const tb = document.querySelector('.toolbar'); const kids = [...tb.children].filter(vis);
  gaps.toolbar_spare = (R(tb).right - 12 - R(kids[kids.length - 1]).right + (R(document.querySelector('.toolbar .grow')).width)).toFixed(1);
  res.strip = gaps;
  const clip = [], small = [], scDigits = [];
  for (const el of document.querySelectorAll('body *')) {
    if (!vis(el) || ['SCRIPT', 'STYLE', 'svg', 'path'].includes(el.tagName)) continue;
    const own = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
    if (!own) continue;
    const s = getComputedStyle(el), r = R(el);
    if (s.clipPath.includes('inset(50%)')) continue;  // visually hidden on purpose (text kept for screen readers)
    if (parseFloat(s.fontSize) < 12) small.push(`${el.tagName}.${el.className} ${s.fontSize}`);
    if (el.scrollWidth > el.clientWidth + 1 && s.overflow !== 'visible') clip.push(`h ${el.tagName}.${el.className} "${el.textContent.trim().slice(0, 30)}" ${el.scrollWidth}>${el.clientWidth}`);
    const box = el.closest('.stone, .plate, .strip, .tip, .caption, .slot');
    if (box && !box.classList.contains('slot')) {
      const b = R(box);
      if (r.left < b.left - 0.5 || r.right > b.right + 0.5 || r.top < b.top - 0.5 || r.bottom > b.bottom + 0.5)
        clip.push(`box ${el.tagName}.${el.className} "${el.textContent.trim().slice(0, 30)}" [${r.left.toFixed(0)},${r.top.toFixed(0)},${r.right.toFixed(0)},${r.bottom.toFixed(0)}] in [${b.left.toFixed(0)},${b.top.toFixed(0)},${b.right.toFixed(0)},${b.bottom.toFixed(0)}]`);
    }
    if (!el.closest('#left') && (r.right > W + 0.5 || r.bottom > H + 0.5 || r.left < -0.5)) clip.push(`win ${el.tagName} "${el.textContent.trim().slice(0, 30)}"`);
    const ff = s.fontFeatureSettings || '';
    if (/smcp/.test(ff) && /\d/.test(el.textContent)) scDigits.push(el.textContent.trim().slice(0, 30));
  }
  res.clipped = clip.slice(0, 12); res.under_12px = small.slice(0, 8); res.smcp_with_digits = scDigits;
  const elided = [...document.querySelectorAll('.facts dd, .plate .name')].filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.textContent);
  res.elided = elided;
  const tip = document.querySelector('#tip');
  if (!tip.hidden) {
    const t = R(tip), sb = R(document.querySelector('.strip')).bottom;
    res.tip = `${tip.dataset.side} ${t.width.toFixed(0)}x${t.height.toFixed(0)} at ${t.left.toFixed(0)},${t.top.toFixed(0)}; margins L ${t.left.toFixed(0)} R ${(W - t.right).toFixed(0)} T ${(t.top - sb).toFixed(0)} B ${(H - t.bottom).toFixed(0)}; ` +
      (t.left >= 8 - 0.5 && W - t.right >= 8 - 0.5 && t.top - sb >= 8 - 0.5 && H - t.bottom >= 8 - 0.5 ? 'INSIDE' : 'OUTSIDE');
    res.tip_role = `${tip.getAttribute('role')} "${tip.getAttribute('aria-label') || ''}"`;
  }
  res.fonts = [...new Set([...document.fonts].filter(f => f.status === 'loaded').map(f => f.family.replace(/"/g, '') + ' ' + f.weight))].join(', ');
  await new Promise(r => setTimeout(r, 400));
  res.running_animations = document.getAnimations().length;
  res.broken_imgs = [...document.images].filter(i => !i.complete || i.naturalWidth === 0).length;
  return res;
}
"""

BEHAVIOUR = r"""
async () => {
  const r = {}; const q = s => document.querySelector(s); const slot = k => q(`.slot[data-key="${k}"]`);
  const wait = ms => new Promise(f => setTimeout(f, ms));
  return r;
}
"""


def kbd_focus(page) -> str:
    for i in range(30):
        page.keyboard.press("Tab")
        k = page.evaluate(
            "document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.key || '' : ''"
        )
        if k:
            page.keyboard.press("ArrowRight")
            return f"Tab x{i + 1} reached '{k}', ArrowRight -> '{page.evaluate('document.activeElement.dataset.key')}'"
    return "doll not reached by Tab"


def behaviour(page) -> list[str]:
    r = []
    ev = page.evaluate
    TIP_HIDDEN = "document.querySelector('#tip').hidden"
    PINNED = "(document.querySelector('.slot.pinned') || {dataset: {}}).dataset.key || 'none'"
    FOCUS = "document.activeElement.dataset.key || document.activeElement.getAttribute('aria-label') || document.activeElement.textContent.trim().slice(0, 20)"
    LABEL = "k => document.querySelector(`.slot[data-key='${k}']`).getAttribute('aria-label')"
    box = page.locator('.slot[data-key="Boots"]').bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.wait_for_timeout(40)
    early = not ev(TIP_HIDDEN)
    page.wait_for_timeout(300)
    late = not ev(TIP_HIDDEN)
    r.append(f"dwell: tip shown at 40 ms {early}, at 340 ms {late} (want False, True)")
    page.mouse.move(5, 300)
    page.wait_for_timeout(50)
    r.append(f"pointer leaves: tip hidden {ev(TIP_HIDDEN)}")
    page.click('.slot[data-key="Body Armour"]')
    role = ev("document.querySelector('#tip').getAttribute('role')")
    name = ev("document.querySelector('#tip').getAttribute('aria-label')")
    r.append(f"click Body: pinned {ev(PINNED)}, role {role}, name '{name}'")
    page.keyboard.press("Escape")
    r.append(f"Esc: tip hidden {ev(TIP_HIDDEN)}, focus on '{ev(FOCUS)}'")
    page.click('.slot[data-key="Helmet"]')
    page.mouse.click(5, 300)
    r.append(f"click away: pinned {ev(PINNED)}, tip hidden {ev(TIP_HIDDEN)}")
    page.click('.slot[data-key="Helmet"]')
    page.click(".tip .tx")
    r.append(f"close button: tip hidden {ev(TIP_HIDDEN)}, focus '{ev(FOCUS)}'")
    page.keyboard.press("Enter")
    r.append(f"Enter on focused cell: pinned {ev(PINNED)}")
    page.keyboard.press("Tab")
    inside = ev("!!document.activeElement.closest('.tip')")
    r.append(f"Tab while pinned: focus '{ev(FOCUS)}', inside tip {inside}")
    page.keyboard.press("Escape")
    r.append(f"Esc from tip button: focus '{ev(FOCUS)}', tip hidden {ev(TIP_HIDDEN)}")
    page.keyboard.press("End")
    e1 = ev(FOCUS)
    page.keyboard.press("Home")
    r.append(f"End -> '{e1}', Home -> '{ev(FOCUS)}'")
    seq = []
    for k in ("ArrowDown", "ArrowDown", "ArrowRight", "ArrowUp", "ArrowRight"):
        page.keyboard.press(k)
        seq.append(ev(FOCUS))
    r.append(f"arrows from Weapon 1 (Down, Down, Right, Up, Right): {seq}")
    stops = ev("[...document.querySelectorAll('.slot')].filter(s => s.tabIndex === 0).length")
    r.append(f"Tab stops in doll: {stops}")
    page.click('.seg .btn[data-set="2"]')
    pressed = ev(
        "[...document.querySelectorAll('.seg .btn')].map(b => b.getAttribute('aria-pressed')).join('/')"
    )
    w1 = page.evaluate(f"({LABEL})('Weapon 1')")
    w2 = page.evaluate(f"({LABEL})('Weapon 2')")
    r.append(f"Set 2: pressed {pressed}; W1 '{w1}'; W2 '{w2}'")
    page.wait_for_timeout(400)
    r.append(f"400 ms after swap: running animations {ev('document.getAnimations().length')}")
    page.click('.slot[data-key="Weapon 1"]')
    page.keyboard.press("x")
    cur = ev("document.querySelector('.seg .btn[aria-pressed=true]').textContent")
    r.append(f"X with Weapon 1 pinned: set now {cur}, pinned {ev(PINNED)}")
    page.click("#copyGear")
    shown = not ev("document.querySelector('#banner').hidden")
    boots = page.evaluate(f"({LABEL})('Boots')")
    r.append(f"Copy your gear: banner shown {shown}, Boots '{boots}'")
    page.keyboard.press("Escape")
    gone = ev("document.querySelector('#banner').hidden")
    r.append(f"Esc ends capture: banner hidden {gone}")
    page.focus(".tab[aria-selected=true]")
    page.keyboard.press("ArrowRight")
    sel = ev("document.querySelector('.tab[aria-selected=true]').textContent")
    r.append(f"tabs ArrowRight: selected '{sel}'")
    return r


def run() -> dict:
    res: dict = {}
    lone = {}
    for p in ("mock.html", "symbol-sheet.html", "icon-sheet.html"):
        d = HERE / f"lone-{p.replace('.html', '')}"
        d.mkdir(exist_ok=True)
        (d / p).write_bytes((HERE / p).read_bytes())
        extra = [x.name for x in d.iterdir() if x.name != p]
        lone[p] = (d / p).resolve().as_uri()
        log(f"lone copy {d}: other files in folder {extra or 'none'}")
    with sync_playwright() as pw:
        for name in ("chromium", "firefox"):
            try:
                browser = getattr(pw, name).launch()
            except Exception as e:  # noqa: BLE001
                log(f"== {name}: launch error {str(e).splitlines()[0][:200]}")
                continue
            for p in ("symbol-sheet.html", "icon-sheet.html"):
                page = browser.new_page(viewport={"width": 1280, "height": 800})
                msgs: list[str] = []
                page.on(
                    "console",
                    lambda m, msgs=msgs: (
                        msgs.append(m.text[:120]) if m.type in ("error", "warning") else None
                    ),
                )
                page.on(
                    "requestfailed",
                    lambda rq, msgs=msgs: msgs.append("requestfailed " + rq.url[-60:]),
                )
                page.goto(lone[p])
                r = page.evaluate(
                    "async () => { await document.fonts.ready; return { imgs: document.images.length, broken: [...document.images].filter(i => !i.naturalWidth).length, "
                    "fonts: [...new Set([...document.fonts].filter(f => f.status === 'loaded').map(f => f.weight))].join('/') }; }"
                )
                log(
                    f"== {name} {p}: images {r['imgs']}, broken {r['broken']}, Vollkorn weights loaded {r['fonts']}, console {msgs or 'clean'}"
                )
                page.close()
            for w, h in SIZES:
                for state, qs in STATES:
                    page = browser.new_page(viewport={"width": w, "height": h})
                    msgs = []
                    page.on(
                        "console",
                        lambda m, msgs=msgs: (
                            msgs.append(m.text[:120]) if m.type in ("error", "warning") else None
                        ),
                    )
                    page.on("pageerror", lambda e, msgs=msgs: msgs.append(f"pageerror {e}"))
                    page.on(
                        "requestfailed",
                        lambda rq, msgs=msgs: msgs.append("requestfailed " + rq.url[-60:]),
                    )
                    page.goto(lone["mock.html"] + (qs if qs.startswith("?") else ""))
                    note = kbd_focus(page) if qs == "#kbd" else ""
                    r = page.evaluate(MEASURE)
                    r["console"] = msgs
                    if note:
                        r["keyboard"] = note
                    res[f"{name} {w}x{h} {state}"] = r
                    if name == "chromium" or state == "default":
                        page.screenshot(path=str(SHOTS / f"{name}-{w}x{h}-{state}.png"))
                    page.close()
            page = browser.new_page(viewport={"width": 1180, "height": 760})
            page.goto(lone["mock.html"])
            page.evaluate("document.fonts.ready")
            res[f"{name} behaviour"] = behaviour(page)
            page.close()
            browser.close()
    return res


if __name__ == "__main__":
    res = run()
    for k, v in res.items():
        log(f"== {k}")
        if isinstance(v, list):
            for s in v:
                log(f"   {s}")
            continue
        for f, val in v.items():
            if val in ([], None, "") and f not in ("slot_overlaps", "control_overlaps", "clipped"):
                continue
            log(f"   {f}: {val}")
    (HERE / "check-mock-v4b.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    (HERE / "check-mock-v4b.txt").write_text("\n".join(out) + "\n", encoding="utf-8")
