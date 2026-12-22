# UX / a11y review 2: visual-v4 mock.html, fix-round re-check

Chromium and Firefox (Playwright, dpr 1), `python -m http.server 8765` in the folder, stopped afterwards. I changed no mock, source or designer file. I can't read images in this profile, so every number is a DOM measurement. Screenshots exist but I did not inspect them.
Scripts: `ux-scripts-2/` (`main2.js` sections 1-6 and 8, `focus2.js`, `star2.js`, and the earlier `audit.js`/`sum.js`). Raw data: `ux-scripts-2/out-<browser><width>.json`. Shots: `ux-shots-2/` (`c1180-capture*.png`, `c960-pin-body.png`, `*-focus-empty.png`, `*-name-long.png`).

## Result per point

| # | Check | Result |
|---|---|---|
| 1 | Left column does not scroll at 1180x760 | **PASS** |
| 2 | Tooltips stay off the stats column, nail visible, no clipping | **PASS** |
| 3 | Empty-frame contrast, focus ring still distinct | **PASS** |
| 4 | Tablist Home/End/arrows | **PASS** |
| 5 | Charm gap, rings, full overlap scan | **PASS** |
| 6 | Tab boxes on whole pixels in Firefox 960 | **PASS** |
| 7 | Star SVGs: integer coordinates, 16 px shape | **PASS** |
| 8 | Long names | **PASS** for layout and ellipsis. The full name is not keyboard-reachable (see I1) |
| 9 | Regressions | **PASS**, nothing changed from review 1 |

## 1. Left column (scrollHeight - clientHeight)
Chromium and Firefox are identical.

| State | 1180 custom | 1180 native | 960 custom | 960 native |
|---|---|---|---|---|
| default, set=2, pin, hover | 0 (700/700), spare 33 | 0 (672/672), spare 5 | 103 | 131 |
| capture=1 | **0**, spare **35** | **0**, spare **7** | 101 | 129 |

- All 10 states at 1180 are 0. The designer's 35 and 7 px match. 960 scrolls by 103/131 (101/129 in capture), which is allowed.
- Capture hides exactly `SECTION.stone.facts-stone` and `P.ver`. Nothing else in `#left` is `display:none`, apart from the banner when capture is off.
- Calling `setCapture(false)` brings both back. The hidden list is back to just the banner, and the overflow is back to 0 (1180) and 103/131 (960).
- The page has no horizontal scroll in any state.

## 2. Tooltips
I tested 14 slots in hover and pinned modes, plus Weapon 1/2 with set=2, with the custom and native bar, at both sizes and in both browsers. That is 64 tips per run, none hidden.
- Overlap with `#left`: **0 px** in all 256 tips.
- Outside the tray: 0. Outside `#win`: 0. Tip scroll or clipped children: 0.
- The nail was never covered (0 px) and always displayed when pinned.
- At 1180 no tip touches its own slot. At 960 a pinned tip covers its own slot in 3 cases: Body Armour 10.7% (custom), Helmet 11.9% (native), Body Armour 18.4% (native). This is the designer's 18%, and the nail stays visible.

## 3. Empty-slot frame
- The empty frames (Ring 2, Belt, Flask 2, Charm 2) and the unknown frame (Boots) are `rgb(127,118,109)` (IRON) on PIT `rgb(6,7,8)`. That is **4.53:1**, so it passes.
- The focus ring is `2px solid #FFB866` at offset 2px. It measures 10.59:1 against the focused slot background and 11.31:1 against the tray. Against the IRON frame (2.61:1) it is separated by the 2 px gap and the thick frame. The frame on the lit BLOCK well is 4.06:1.
- Pass, with a note: IRON-vs-ring contrast is only 2.61:1, but the ring is a separate outline and not adjacent to the frame colour.
- Pre-existing: the empty symbol (IRON_DIM, 1.73:1) is decor, as documented.

## 4. Tablist
- Focus on Character: End goes to Settings, Home to Character, ArrowLeft from Character wraps to Settings, and ArrowRight from Settings wraps to Character. Home and End work in both directions.
- Every key selects and focuses the tab (`aria-selected`). Roving tabindex is correct: exactly one tab has `tabIndex` 0.

## 5. Charms and overlaps
- Charm gap: **17 px** at 1180 (66 px cells, x 703 and 786) and **14 px** at 960. The slot gaps are at least 12 px (Gloves/Flask 1) at 1180 and 10 px at 960, so the 2 px rings plus 2 px offset (8 px) do not touch.
- The full overlap scan (strip, tabs, window buttons, slots, left stones, gear children, toolbar, buttons, page, doll) found **0 overlaps** in both browsers at both sizes.

## 6. Tab boxes
- Firefox 960: Character 254-374, Tree 374-442, Guide 442-524, Items 524-604, Settings 604-707. All edges are integers, the boxes touch but do not overlap, and Chromium is identical. At 1180 they are 364-484, 484-552, 552-634, 634-714 and 714-817, all integers.

## 7. Stars
All six files (star, star-paused, star-core at 16 and 24 px) have 0 non-integer coordinates (60 values at 16, 108 at 24).

| Size | Tip radius | Valley radius | Inner/outer | Tip angles |
|---|---|---|---|---|
| 16 | 8.00-8.06 | 3.61-4.00 | 0.447-0.500 | 0, 60.3, 119.7, 180 |
| 24 | 11.66-12.00 | 4.00-4.47 | 0.333-0.383 | 0, 59, 121, 180 |

- Six points, one straight up, even to within 1 degree. The pierced centre is a 2x2 px hole at 16 and a 4 px hexagon at 24.
- The 16 px star is stubbier than the 24 px one (a ratio of about 0.47 against 0.36). Numerically that is fine, but I did not look at it rendered.

## 8. Long names
`?name=Vesperine-of-the-Ashen-Reliquary-Nightfall` and a spaced variant, custom and native bar, at 1180 and 960, in both browsers.
- `.name` has `overflow:hidden; text-overflow:ellipsis; white-space:nowrap`. The text is 573 px wide in a 344 px box (1180) and a 328 px box (960).
- The plate stays 372x84 (1180) and 356x84 (960). The sub line and the chip stay at the same positions as with the short name, and they stay inside the plate. The column overflow is unchanged.
- The `title` attribute is set on `h1.name` only when the name is cut (the short name has none).

## 9. Regressions
- Contrast: 0 text pairs under 4.5:1 (minimum 5.54:1) in four states: 1180 default, 960 native, set=2 in Firefox, pinned.
- Smallest text is 12 px (the "poe-coach" stand-in caption in the native bar). Everything else is at least 12.5 px. Same as review 1.
- Tab order at 1180: star menu, Character, Minimise, Maximise, Close, Compare with game, Quests, Set 1, Set 2, Copy your gear, then Weapon 1 as the single slot stop. Same as review 1, and Tab leaves the page without a trap.

## New findings
### Improvement
- **I1. The long-name title is mouse-only.** `h1.name` is not focusable (`tabIndex` -1, no `aria-description`, plate has no `title`). Keyboard and touch users cannot see the full name, and the `title` is not exposed to them. The DOM text is the full name, so a screen reader reads it correctly. This matches the spec's "tooltip and accessible description". In Qt, make sure the plate widget gets `setAccessibleDescription(fullName)` and that the tooltip also appears on focus. The mock can't show that, so write it into the spec.

### Polish
- **P1.** The focus ring and the IRON frame contrast at only 2.61:1. It is fine because they are spaced apart, but if the ring is ever drawn flush (offset 0), switch the ring to a brighter colour.
- **P2.** At 960 with the native caption, a pinned tooltip covers 18.4% of Body Armour and 11.9% of Helmet. This is accepted in the brief.

## Pre-existing, unchanged
- The empty symbol is IRON_DIM at 1.73:1 (decor, documented).

## Not checked
- I did not look at any screenshot, so the rendered 16 px star, the capture banner and the plate ellipsis are unverified by eye.
- Real Qt rendering, high-DPI, dwell timing, and the icon-sheet.html and symbol-sheet.html pages.
- 320x568, and touch.
