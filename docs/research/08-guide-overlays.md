# Mobalytics PoE2 guides and overlay: research for poe-coach (checked 22 Dec 2026)

## Summary
1. UNCONFIRMED: that Mobalytics draws an in-game PoE2 overlay today. Pages say "use your favourite features in-game", but no hotkey, screenshot or PoE2 overlay document was found, and the Overwolf listing omits PoE2 [M1][M5].
2. CONFIRMED: its PoE2 Build Tracker links your GGG account, tracks gems, gear and passives, follows creator edits, and is paid after a 3-day trial [M2].
3. CONFIRMED: `.build` carries tree, gems, supports, slot hints, level ranges and hover text. It has no field for act prose, quest rewards or runes [G2].
4. CONFIRMED: Mobalytics' terms bar automated access to its site. poe-coach should import files and codes the user fetches, and not scrape guides [M9].
5. CONFIRMED: GGG permits but does not encourage separate overlay apps. Users must know what is read; screen and clipboard are read once per key press [G1].
6. CONFIRMED (several tools): use Windowed Fullscreen or Windowed; an injection-free overlay won't show over exclusive fullscreen [D1][D2][D3].
7. Players complain of scrolling and clutter, ads, missing levelling stages, faint tree highlights and FPS loss (mostly single reports each).
8. Free rivals already overlay PoE2 guides, notably 9SKY [D1]. "An overlay" alone will not set poe-coach apart (inferred).
9. Biggest gap (inferred): guide discovery. Without guides or a permitted feed, poe-coach follows other sites' guides; it does not replace their library.
10. No official rule or ruling approves any particular overlay [G3].

Labels: **C** confirmed (official page or 2+ independent sources), **S** single source, **I** my inference.
Caveat: Reddit text came through a search/extract tool that appears to paraphrase. Treat wording as gist, not quotation.

## Mobalytics feature | can poe-coach get the data | source
| Mobalytics feature | can poe-coach get the data | source |
|---|---|---|
| Name, author, ascendancy, link | **.build** | C [G2] |
| Build variants (Act 1 … Aspirational) | **.build**, one file per variant; PoB may hold several loadouts | C [M3][M4]; PoB format [P1]; Mobalytics PoB contents unverified |
| Passive tree, ascendancy, weapon sets | **.build** (node ids, `weapon_set`, `level_interval`); **PoB** (tree specs) | C [G2][P1] |
| Passive priority with reasons | **Web only**, unless the creator put it in hover text | S [M4]; I |
| Attribute choices and requirements | Partly: node ids and hover text in **.build** | S [G2]; I |
| Active gems | **.build** and **PoB**. Meta gems not supported in .build | C [G2][P1] |
| Support gems | **.build** `support_skills`; **PoB** | C [G2][P1] |
| Gem priority | Partly: `level_interval`, `additional_text`. Ranked list and alternatives **web only** | C [G2][M4] |
| Gear slots, uniques, stat priority | **.build** slot text, `unique_name`; **PoB** full items | C [G2][P1] |
| Flasks and charms | **.build** slot entries (`Flask1`, `Charm1` in repo fixtures); **PoB** items | S [R1]; I for Mobalytics exports |
| Runes / soul cores | No .build field (free text only); **PoB** item text probably; ranked list **web** | C [G2][M6]; I for PoB |
| Jewels | **.build** socket node only; jewels themselves likely **PoB** | S [G2]; I |
| Act-by-act levelling steps, rotations | **Web only** | C [M4][M6] |
| Quest rewards to choose | **Web only** | S [M4] |
| Overview, strengths, how it plays, FAQ | **Web only**; `.build description` is optional and Mobalytics' use of it is unverified | S [M4][G2] |
| Vendor/waystone regex, loot filter | **Web only** (filters link out to GGG/FilterBlade) | C [M4][M6] |
| Videos, changelog, comments, live characters | **Web only** | S [M4] |
| Atlas tree | **Web**; no documented .build field | S [M7]; I |
| Guide search, tier list, verified builds | **Web only** | C [M1][M8] |
| Auto progress tracking | Not Mobalytics' data. Partial substitute: Client.txt level, zone, allocated passives; Config.ini build per character | S [R2] |
| Creator updates | Re-download. Whether pathofexile2.com subscriptions write local files is unverified | [G2]; I |

## 1. Mobalytics for PoE2 today
- **Overlay:** PoE2 pages advertise in-game use via the Desktop App and also "Have a 2nd monitor? Download our Free App" [M1] (C as marketing; behaviour unverified).
  - `llms.txt` calls the tracker a "desktop-app / web feature" and describes the free overlay app for Riot titles [M10] (S).
  - Overwolf listing names LoL, TFT, Diablo IV, Valorant and others, with overlay and second-monitor support, but not PoE2 [M5] (S).
- **Opening it:** not found for PoE2. A Dec 2024 user was told Ctrl+Tab and it did not work [U1] (S, old). The hotkey help article covers LoL only (hold Tab plus a function key) [M11] (S).
- **Interactive or click-through; which screens in-game:** not found. Do not assume either way.
- **Screens on the web:** variants, equipment, gems, tree, quest rewards, play style, exports, filter [M4] (C).
- **Progress:** "Track This Build", connect the PoE2 account; "we track where you are, so you just have to click the next highlighted passive"; gems, skills, equipment and next target item [M2] (C).
- **Account:** needed for tracking; permission revocable [M2]. Whether `.build` download needs login: not found.
- **Price:** guides are public. Tracker has a 3-day trial, "often" reset each league [M2]. Plus is "from $5.83 per month" on a LoL-branded page [M12] (S); PoE2-specific price not confirmed.

## 2. What a guide contains
- Structure seen on a 1.0 guide: overview, early uniques, strengths/weaknesses, variants Act 1–4, 5&6, Endgame, Late, Aspirational; equipment with regex; gem priority, weapon-set-2 and alternative gems; tree; quest rewards; how it plays; FAQ; changelog; comments; video; "Build Planner Export" (all variants); PoB code; loot filter [M4] (S).
- Levelling is often long prose: where each gem comes from, weapon bases by level, boss checkpoints [M4][M6] (C, two guides). One guide links out to Exile-UI for its "In-Game Campaign Leveling Overlay" [M6] (S).
- Importing a PoB code gives numbers and items; it does not give the page's written advice (I). PoB builds do have a Notes field [P1]; whether Mobalytics fills it is unverified.

## 3. Praise and complaints
**In-game Build Planner**
- Praise: no tab switching, notes per node, shows where you diverge; wants more notes [U2 `1tf5i2a`] (S).
- Only endgame shown with no levelling order, lines confused with weapon-set paths [U2 `1tts3fq`]; faint highlight, wants vivid path and self-marking [U2 `1tsem0a`] (S each).
- Variants exported as many files, subfolders ignored; wants one levelling file plus one per budget [U2 `1u6iylp`] (S).
**Mobalytics**
- Constant scrolling and section toggling; build uses under half the screen; a user made a tabbed extension that remembers position [U2 `1wnqofz`] (S).
- Ads, sluggishness, too many tabs, "avoid Overwolf" [U2 `1rmcatf`, `1p9poe0`, `1kxw52m`, `1pkh66f`] (C, recurring across threads).
- Wants a free tracker [U2 `1yo04zo`] (S). A step demanded 10 Strength the suggested tree never gave [U2 `1ypo8ls`] (S).
- Praise: detailed and easier than other tools [U3][U4] (S each).
**Overlays in play**
- Overwolf overlay FPS 120 → 50–65; another saw drops after 10–30 minutes; another saw none [U2 `1icjgn7`] (mixed).
- Path of Levelling 2's early beta: multiple instances, shows when game unfocused, scrollbars at 1080p, hotkey needed before clicking [U5] (S, old beta). A later release advertises click-through and drag/resize via Ctrl+Alt+S [U9] (S, author).
- Exile-UI: step panel, gear tracker, campaign timer; PoE2 tree overlay, gem tooltips and search strings were retired [X1] (C, project wiki). No clear user praise or complaint found.

## 4. GGG rules
Explicit [G1], page read 22 Dec 2026:
- Separate apps: "While not encouraged, these are permitted"; public OAuth client if using APIs.
- Macros (inputs affecting the game): manual only, not from timers, file changes or screen reading; one function; one game action.
- Screen, clipboard or log data: only "as long as the user is aware of what you are doing with that data"; screen or clipboard "once per manual key press".
- Apps that interact with the game or game files: strictly against Terms of Use.
- No commercial revenue from GGG IP; required "not affiliated with or endorsed by" notice.
- Wording on when macro/overlay rules apply was clarified in changelog 3.30.0 [G4]; a secondary site dates it 12 Nov 2026 [G5] (S for date).
- Staff, 11 Dec 2026: overlays depend on function; each named one would need auditing [G3].

My interpretation (not GGG's words):
- No rule addresses drawing over the game, click-through, or a show/hide hotkey that sends nothing to the game. None of these is approved either.
- Logs are in the rule's scope but not named in the once-per-press cap. Zone/level updates from Client.txt look acceptable if disclosed; this is not stated.
- Read the clipboard only after the user's own copy, once. No auto-retry, no screen reading (including pixel checks to auto-hide).
- `.build` is an official third-party format [G2]; reading and writing those files is low risk. That "game files" clause is aimed elsewhere is inference.
- OAuth registration was closed as of 19 Dec [R2], so account-based tracking is not available to poe-coach now.

## 5. Display
- Windowed Fullscreen or Windowed: supported by three tools' docs [D1][D2][D3] (C).
- Exclusive fullscreen: those tools say no window draws over it (C). Overwolf 300.0.11 can show a non-interactive overlay in some exclusive games [D4]; this relies on its overlay hooking (I), which poe-coach must not copy.
- Pitfalls: admin-level mismatch [D2][D3]; 125–200% scaling detection (fixed in Overwolf 317.0.19) [D4]; hide when game not focused [D2]. An old PoE1 Vulkan report had Windowed Fullscreen behaving like fullscreen [D6] (S, not verified for PoE2).

## 6. What a player needs before switching (ranked; ranking is I)
**Must-have**
1. One-monitor guide panel: compact next step, hotkey show/hide, click-through by default, remembers position. Evidence: owner goal; [M1]; [U2 `1wnqofz`], [U5].
2. Whole-guide following: every variant, levelling included, stage picked by level with manual override. [M2][U2 `1tts3fq`, `1u6iylp`].
3. Next passive, gem, support and gear, with tick-off. [M2][U2 `1tsem0a`]; tick-off is offered by 9SKY [D1].
4. Easy import: detect `.build` files, paste PoB code, show what each lacks. Commenters struggle to place files [M3] (C within one page); [G2].
5. First run: no sign-up; find game and log; state what is read; check display mode; detect character and ask which build when unsure. [G1] requires awareness; [D1][D2] do similar; [R2].
6. Finding a guide: "Find a guide" step with links by class to creator sites, then import; show patch version and update date. Newcomers report outdated, overwhelming choices [U6][U7][U8] (C).
7. Low CPU and FPS cost, tested under load; no ads or Overwolf. [U2 `1icjgn7`, `1kxw52m`].
**Nice-to-have**
1. Campaign zone route and permanent-reward reminders [X1][D1][M6].
2. Creator prose and quest choices via a per-stage "open guide" link, or the user's own pasted notes (I; respect [M9]).
3. Vendor regex and loot-filter links [M4].
4. Atlas tree, videos, changelog links [M4][M7].
**Where poe-coach could be better**
1. Free progress following, no account [U2 `1yo04zo`].
2. Advice beyond the guide on your actual items (owner goal; 9SKY already scores copied items [D1], so quality must beat it).
3. Requirement check: warn before a step needs Str/Dex/Int you lack [U2 `1ypo8ls`].
4. Merge variant files into one timeline [U2 `1u6iylp`].
5. One glanceable view instead of a long page [U2 `1wnqofz`, `1pkh66f`].

Risk: an unsigned installer triggers SmartScreen warnings [D1] (S); plan signing for a public release (I).

## Gaps and limits
- No video watched and no app installed. Mobalytics PoE2 overlay needs a hands-on test by the owner: does it appear, how, what screens, clickable, FPS.
- Page widgets (PoB code, export button, tree) did not extract; no Mobalytics PoB code or `.build` download was inspected.
- One Reddit page refused extraction (`1hflpvx`; used search text). No Cloudflare or login bypass attempted.
- This research read Mobalytics pages with an extraction tool; that is not a route for the app [M9].
- Some rivals import guides by having the user pass a site check [X2]; terms risk, not recommended.

## Sources
- M1 https://mobalytics.gg/poe-2
- M2 https://mobalytics.gg/lol/glp/poe2-build-tracker
- M3 https://mobalytics.gg/poe-2/guides/build-files
- M4 https://mobalytics.gg/poe-2/builds/scorpius-shadow-league-starter
- M5 https://www.overwolf.com/app/mobalytics
- M6 https://mobalytics.gg/poe-2/builds/allie-s-trapper-starting-guide
- M7 https://poe2launch.com/builds (calls it a planner with passive and Atlas planning)
- M8 https://mobalytics.gg/poe-2/builds · M9 https://mobalytics.gg/terms/ · M10 https://mobalytics.gg/llms.txt
- M11 https://support.mobalytics.gg/hc/en-us/articles/18415548379789 · M12 https://mobalytics.gg/lol/glp/plus
- G1 https://www.pathofexile.com/developer/docs/index · G2 https://www.pathofexile.com/developer/docs/game
- G3 https://www.pathofexile.com/forum/view-thread/4023910 · G4 https://www.pathofexile.com/developer/docs/changelog
- G5 https://gamenewsline.com/path-of-exile-tool-rules-one-press-one-read/
- P1 https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/GLOSSARY.md
- R1 tests/fixtures/build_lookup/ (fake-named fixtures) · R2 docs/research/03-data-live-tos.md
- U1 https://www.reddit.com/r/PathOfExile2/comments/1hflpvx/
- U2 https://www.reddit.com/comments/ID/ (replace ID with the code shown)
- U3 https://www.youtube.com/watch?v=bsDgFjLKZtY · U4 https://www.reddit.com/comments/1yh1gad/
- U5 https://www.reddit.com/r/PathOfExile2/comments/1jqz0i8/ · U9 https://www.reddit.com/r/PathOfExile2/comments/1tpuhqz/
- U6 https://www.reddit.com/comments/1ylnm1b/ · U7 https://www.reddit.com/comments/1ymfy0h/ · U8 https://www.reddit.com/comments/1ygqk1v/
- D1 https://ninthskygames.com/en/poe2/overlay · D2 https://poebro.com/help/overlay-and-hotkeys
- D3 https://exiledexchange2.wiki/troubleshooting/ · D4 https://support.overwolf.com/support/solutions/articles/9000199444-overwolf-release-notes
- D6 https://www.reddit.com/r/pathofexile/comments/gtb84j/
- X1 https://github.com/Lailloken/Exile-UI/wiki/Act%E2%80%90Tracker · X2 https://epoe.io/changelog
