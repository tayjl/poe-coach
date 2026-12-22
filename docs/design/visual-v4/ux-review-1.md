# UX / a11y review 1: visual-v4 mock.html (Character page)

Tested with Playwright 1.6x, Chromium 161 (all states) and Firefox 159 (all states, layout only). dpr 1. Local `http.server` on :8765, stopped afterwards. No mock or source file edited. Scripts: `ux-scripts/` (measure.js, driver.js, audit.js, kbd.js, kbd2.js, tip.js, plate.js, star.js). Raw per-state JSON: `ux-scripts/out/`. Screenshots: `ux-shots-1/` (`c`=Chromium, `f`=Firefox, `<w>-<state>.png`, e.g. `c1180-capture.png`). I cannot view images in this profile, so every number comes from DOM measurement, not from reading screenshots.

## Summary

| # | Check | Result |
|---|---|---|
| 1 | Left column, no scroll at 1180x760, every state | **FAIL**: capture mode 43 px over (custom bar) and 71 px over (native bar). The other 8 states are 0 |
| 2 | Clipping and overflow | PASS at 1180. Page has no horizontal scroll at either size. The only overflow is the left column itself (see 1 and the 960 table) |
| 3 | Overlaps | PASS with notes: only the known suspects (details below) |
| 4 | Contrast | PASS for all text. 0 text pairs under 4.5:1. Non-text: only the empty-slot frame is under 3:1 (1.73:1, the designer's own "decor" figure) |
| 5 | Keyboard | PASS with 2 polish items |
| 6 | Text size | PASS: smallest is 12 px. Nothing under 11 px |

### Left column, scrollHeight minus clientHeight

| State | 1180x760 custom bar | 1180x760 native | 960x640 custom | 960x640 native |
|---|---|---|---|---|
| default | **0** (700/700) | **0** (672/672) | 103 (683/580) | 131 (683/552) |
| `?set=2` | 0 | 0 | 103 | 131 |
| `?pin=Body Armour` | 0 | 0 | 103 | 131 |
| `?hover=Boots` | 0 | 0 | 103 | 131 |
| `?capture=1` | **43** (743/700) | **71** (743/672) | 179 | 207 |

Chromium and Firefox agree to the pixel. Default has 33 px of spare height at 1180 (custom bar), and native has about 5. Capture adds the banner (72 px plus a 4 px gap), which is the overrun. 960 scrolling is allowed.

## Findings (by severity)

### Critical
**C1. Capture mode breaks the owner's "no scroll" rule at 1180x760.**
- Selector `#left` (`.left`), `?capture=1`. Over by 43 px with the custom bar and 71 px with `&titlebar=native`.
- Expected: 0. Shots: `c1180-capture.png`, `c1180-capture-native.png`.
- Effect: the `.stone.foot` section (Compare with game, Quests) is pushed to y=709–795 in a 752 px container. Its focus ring is clipped by 4 px at the bottom when it is tabbed to (`left:…/-4.0`).
- Fix, by arithmetic only (not rendered): while capturing, drop the Facts stone (52+4 = 56 px) and the last `.foot p` plus its row margin (about 22 px). That gives 78 px of room, which is enough for 71 and 43 and leaves 7 px spare. Alternatives: make the banner one stone with the plate, or cut `.foot` to one line.

### Improvement
**I1. Tooltips cover the stats column.**
- Selector `#tip`. At 1180x760, Weapon 1 hover is at x 127–443, and Ring 1 at 289–605, so a ~250 px wide band overlaps `#left`. `inTray=false` for Weapon 1, Ring 1, Gloves and Flask 1; at 960 also Helmet, Body Armour, Belt, Charm 1 and Charm 2.
- A pinned tip (`?pin=`) stays there until Esc and hides Defences and Resistances. The tip never leaves the viewport, never overlaps its own slot, has no clipped children and no scroll.
- Expected: either confined to the tray or accepted as an overlay. The owner should decide. If it is kept, say so in the spec.

**I2. Empty slot frame is 1.73:1 against the PIT well.** Belt, Flask 2, Charm 2, and Ring 2, Boots in some states.
- IRON_DIM `#3A3836` on `#060708`. The slots are focusable buttons, so WCAG 1.4.11 asks for 3:1 for the shape of a control. Contrast-report.txt lists the pair as "decor". When focused, the ring is 10.6:1.
- Fix if wanted: use IRON (4.53:1) for the empty frame, or accept the choice (empty slots are an approved state).

### Polish
**P1.** Tab keys: ArrowRight on `role=tab` moves and activates the next tab (selected, Tree). `End` does nothing, and Home was not tested. ARIA tabs normally support Home and End.
**P2.** `.plate .name` has `overflow:hidden` and `line-height:32px`. The scrollHeight is 35 (Chromium) or 36 (Firefox). "Vesperine" renders identically with `overflow:visible` (pixel compare, both browsers), so nothing is cut now. Names with tall descenders were not tested.
**P3.** Charm 1 and Charm 2 touch (see below), so the 2 px focus ring (+2 px offset) of one sits over the neighbour's frame.

### Pre-existing / by design
- 960x640 stats column scrolls by 103 to 207 px (allowed).
- Set 1/Set 2 overlap by 1 px on purpose (`margin-left:-1px`).
- Status text, "Weapon set" label and wordmark are hidden under 1000/1040 px (intentional).

## Known suspects

| Suspect | Verdict | Measured |
|---|---|---|
| Tree and Guide tab overlap in Firefox at 960 | **Confirmed**, Firefox only | 0.017 px overlap, 44 px tall (40 px with native bar). Present in all 10 states at 960. Chromium: edges exactly flush (374.523 / 442.211). Not seen in Firefox at 1180. Invisible to the eye |
| Charm 1 and Charm 2 touch | **Confirmed**, both browsers, all states | x gap 0 (1180: 710–776 and 776–842, 66 px each; 960: gap 0 at 56 px). No overlap |
| 16 px star has half-pixel valley points | **Confirmed** | `.caption .ic svg` (shown with `titlebar=native`) at integer position (12,8). Outer path has 4 valley points at .5: (9.5,5.5), (6.5,5.5), (9.5,10.5), (6.5,10.5). All other points are whole. The 24 px star in `.starbtn` also uses .5 coordinates (2.5, 8.5, 21.5) |

No other overlaps were found. I tested tabs, window buttons, strip children, left stones, right stones, toolbar items, slots and buttons, in 20 state/size combinations in each browser.

## Contrast (Chromium, computed colours, blended onto real backgrounds)
- 64 text runs in default pin state, up to 63 in the others. Lowest: tooltip "Not known yet" IRON on PIT 4.53 (18 px semibold, needs 4.5). Then BONE_3 on BLOCK 5.54 (`.aside`, `.foot p`). Matches `contrast-report.txt` (IRON/PIT 4.53, BONE_3/BLOCK 5.54).
- Window glyphs 8.84. Resistance bars 8.16–14.0. Cap ticks 6.18. Primary button edge CRIMSON/BLOCK 3.50. Button edge IRON/BLOCK 4.06. Resting slot ink 4.03 (Magic) to 6.85. Focus ring MOLTEN 8.7–11.8 (outline `2px solid #FFB866`).
- Grain overlay (alpha ≤ 6/255) not included.

## Keyboard
- Tab order: star button, Character tab (the other tabs are a roving tab stop), Minimise, Maximise, Close, then the left column buttons, Set 1, Set 2, Copy your gear, then **one** slot stop (Weapon 1). It follows the visual order (bar, left, right). No traps: Tab leaves to the browser and Shift+Tab returns to the last slot.
- Slots: roving tabindex. ArrowRight went Weapon 1 to Ring 1, ArrowDown went to Gloves. **Focusing a slot shows its tooltip (`tipVis` true)**, so the hover state is reachable by keyboard. Enter pins it. Tab then reaches "Close item details" and "Copy this slot". Esc closes and focus stays on the slot.
- Focus ring: 2 px solid, offset 2 px (−4 px inside the bar). No clipping in default (the capture clip is C1).
- In capture mode the banner's Skip slot and Done come before Compare with game in the tab order, as in the DOM.

## Text size
Smallest runs: 12 px (capture cue "Copy now", native stand-in caption "poe-coach"), then 12.5 px (facts labels, asides, footers, tooltip meta). Tap targets: buttons 28 px tall, close X 28x28, slots ≥66, bar buttons 46x44. All are above the 24 px WCAG 2.2 minimum and below 44 px.

## Not checked
- Long or tall-descender character names, and name ellipsis (not in the mock's states).
- Screenshots read by eye (no image viewer available): all visual claims here are measured.
- Windows high-contrast/forced-colors (only the CSS rule was read), reduced motion, 1180 hover on every slot with Firefox (tooltip geometry was checked in Chromium only).
- Pixel-sampled focus ring contrast: used computed colours and the designer's ratios instead.
- Qt rendering: the mock is HTML only.
