# poe-coach research 04: item scoring, defensive context, trade value, overlay UX

Research only. Sources were search snippets, and I did not read whole repos. Treat repo capability claims as "per their README" until you test them. PoE2 1.0 numbers are from Dec 2026 pages.

## 1. Item scoring methods

| Method | How it works | Pros | Cons | Effort |
|---|---|---|---|---|
| PoB2 swap delta | Put the item in the slot, re-run the calc, and diff Full DPS, EHP, resists and Spirit | Real numbers for this build, including skill, tree and supports | Needs a PoB2 checkout and LuaJIT. The item must parse. Single-skill DPS can mislead for hybrid builds | Medium |
| PoB "Trade for these items" | Per slot, PoB builds a weighted-sum trade query from the build's own stat weights (default Full DPS and EHP, adjustable). It opens trade sorted by weighted sum. [PoB wiki](https://github-wiki-see.page/m/BigMilt/PathOfBuilding/wiki/Items-Tab), [PoB2 help.txt](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/help.txt), [Reddit how-to](https://www.reddit.com/r/PathOfExile2/comments/1krn7m5/where_do_i_spend_my_money/) | Finds upgrades to buy, not just judges one item. Reuses PoB's own weights | Needs the trade API and a session. Linear weights ignore interactions | Reuse |
| Pseudo-mods (Awakened PoE Trade and Exiled Exchange 2, "EE2") | Combine related mods into totals such as total elemental resistance, total life and total ES, and pre-fill ranges slightly below the roll. [EE2 how-to](https://exiledexchange2.wiki/how-to-use/), [outputlag](https://outputlag.com/guides/path-of-exile-2-price-check-trade-site-exiled-exchange-2/) | Simple and fast. Matches how buyers search | The user ticks the filters, so it is not build-aware. It gives price, not upgrade value | Low |
| Stat weights (Pawn in WoW, poe.ninja aggregation, FilterBlade-style rules) | Score = sum(weight × stat). Show a percent versus the equipped item. [Pawn](https://www.curseforge.com/wow/addons/pawn), [Pawn guide](https://wowforeveraddons.com/articles/pawn-wow-forever) | Instant, offline, easy to explain | Weights go stale. Misses set and proc effects. Pawn's own docs say "a hint, not a rule" | Low |
| Guide-priority matching | Parse the `.build` `inventory_slots[].additional_text`, which is free-text prose with markup like `<grey>{Stat Priority ... 1. ...}`. [GGG docs](https://www.pathofexile.com/developer/docs/game), [format notes](https://github.com/damdor/poe-buildwright/blob/main/docs/build_planner_format.md) | Works for every guide. Needs no calc and no build code. Matches what the guide author says | Prose needs fuzzy mapping to mod text. Priorities are ordinal, not numeric. "Highest physical dps" is not a mod | Medium |

**Key point for the .build format:** it has no numeric weights. Ranking comes from list order. Use a decaying weight such as 1/rank. Also pull `unique_name` hints.

### Can PoB2 run headless per item? Yes, with caveats
These repos wrap the real PoB2 calc via LuaJIT (all found by search, none run by me):
- [lifan-builds/poe2brain](https://github.com/lifan-builds/poe2brain) says `poe2 pob eval-item --equip-slot "<slot>" --item-text "<text>" --json` does a non-destructive `GetMiscCalculator()` swap. It returns `full_dps_delta`, `total_ehp_delta` and `spirit_unreserved_delta`.
- [ExileMcp](https://lightnow.ai/servers/io.github.grayslawson/exile-mcp) says its long-lived LuaJIT process answers in about 478ms warm for a batched perturbation pass. It also derives per-mod weights and Trade2 weighted filters.
- [brunogallo/Poe-Build-Skill](https://github.com/brunogallo/Poe-Build-Skill/blob/main/skills/poe2-build/SKILL.md) has `runlua.py` and `compare_items.lua build.xml items.txt [--slot ...] [--sort dps|ehp]`. It takes items as PoB-format text, which is the same as the Ctrl+C text.
- [hetri-courses/pob2-mcp](https://github.com/hetri-courses/pob2-mcp) patches a PoB2 clone and exposes about 30 stdio actions, including `lua_add_item_text` and `lua_parse_item_text`.
- [ianderse/pob-mcp](https://glama.ai/mcp/servers/ianderse/pob-mcp/tree) (PoE1) uses PoB's native TradeQueryGenerator weights.

Pattern: run a long-lived LuaJIT process with PoB's HeadlessWrapper, load the build XML (decoded from the PoB code), and send item text over stdio. Keep the process warm. Cold start is likely seconds. Licensing: PoB is MIT, but check what you bundle.

**Risks:** PoB2 changes often. Pin a version per league. Items with unknown mods parse as zero. Full DPS depends on which skill is selected. PoB ignores the Ctrl+C "unidentified" and "corrupted" nuances. Always show the compared slot, and for rings or weapon sets, show the better of the two slots.

## 2. Defensive context
- Default max resist is 75%, hard cap 90%. The campaign applies elemental penalties: Act 2 -10, Act 3 -20, Act 4 -30, endgame -60. [PoE2 wiki](https://www.poe2wiki.net/wiki/Resistance), [exiledb](https://exiledb.com/guides/resistance-after-campaign). Raw resistance needed for the cap is 75 plus the penalty, so 105% at Act 4 and 135% at endgame.
- **Gotchas:** The 1.0 notes drop the Interludes and add Acts 5 and 6, and their penalties are not published ([poe2source](https://poe2source.com/learn/poe2/foundations/core-mechanics)). So the penalty table should be editable data. Chaos resistance is not penalised by this rule. Take the penalty from the PoB "Config" tab setting, or from Client.txt area level, or ask the user.
- **Gap beats totals.** For each resist compute gap = cap − (raw − penalty). Colour and rank by the largest gap. An item scores a "defensive win" when it closes the worst gap. Overcap is wasted and should be shown as grey. Example: "+30 fire res fixes your 28% fire gap" is better than "+30 fire res".
- Next scarce stat after resists: Spirit (unreserved delta from PoB), then life/ES, and attributes versus gem requirements (ExileMcp lists these in what-if output). Use this order: cap gaps first, then Spirit and attributes, then life/ES/EHP.

## 3. Trade value for one rare
- **EE2 and Awakened:** similar-listing search on official trade. The user picks filters and looks at the cheapest cluster. They say "listings are offers, not sales", so the median of the cheapest 5 to 6 beats the single cheapest ([conquestcapped](https://conquestcapped.com/guides/path-of-exile-2/price-check/)). Aim for 10 to 40 matches.
- **poeprices.info (PoE1):** ML regression over similar items. It shows a "based on X items" count as a confidence hint, a histogram, and a bar chart of per-mod contributions to explain the price. [help](https://poeprices.info/help), [explanation post](https://www.reddit.com/r/pathofexile/comments/988fpc/tool_explanation_of_an_individual_prediction_on/). Users call it unreliable for some items, and a missing key mod means "don't trust".
- **PoE2:** [StashSage](https://rheinze08.github.io/StashSage/) (XGBoost plus KNN on unsold listings, two numbers that may disagree) and [Haggleglass](https://github.com/gecoultglycun1989/path-of-exile-2-haggleglass-overlay) (range plus confidence). I found no official or widely trusted PoE2 equivalent, so I could not verify their accuracy. Listings are asks, so ML trained on them is biased high.
- **Recommendation:** MVP is a price band, not a number. Use a trade2 search with 2 to 3 mods that the build values most, taken from the PoB weights or guide priority rather than user ticks. Show the lowest-quartile to median of listings, the count, and listing age. Confidence: High (≥10 listings), Low (3 to 9), "No comps" (<3). Never show a bare number.
- Trade2 needs rate limiting and a User-Agent. Check GGG's API terms before shipping.

## 4. UX patterns
**What works**
- **Verdict first.** Pawn: a green arrow plus a percent on the tooltip, and "only show upgrades" to cut noise. Pawn auto-selects the scale for the current spec, so there is zero setup.
- **Hotkey popup near the cursor.** EE2: Ctrl+D opens a check window, Ctrl+Alt+D pins it. It closes when the mouse leaves. Needs windowed or borderless mode. [EE2 guide](https://poe2launch.com/exiled-exchange-2).
- **Manual summon beats always-on.** League players say that "Nothing it provides is useful without being distracting" for overlays that show unprompted, but timers on demand help. One commenter notes the overlay "eases cognitive load" only for narrow cases ([r/summonerschool](https://www.reddit.com/r/summonerschool/comments/zpa8yb/i_really_really_really_despise_overwolf_yet_some/)).
- **Progressive disclosure.** Verdict, then one reason line, then an expandable breakdown (Pawn's Compare tab). Mobalytics' live companion gives a short cheat sheet panel.
- RaiderIO-style colour tiers are familiar from the community, but I did not fetch sources for it.

**Complaints** ([r/leagueoflegends](https://www.reddit.com/r/leagueoflegends/comments/1kq5bef/either_ban_the_use_of_overlays_or_natively/), [r/summonerschool](https://www.reddit.com/r/summonerschool/comments/10nfv72/porofessor_vs_mobalytics_vs_blitz/))
1. FPS drops and stutter, mostly blamed on Overwolf, and high CPU in Blitz.
2. Clutter and distraction: "too bright, too distracting, too cluttering".
3. Ads, account nags, loading-screen ads.
4. Crashes and failing to load at match start.
5. Stale or wrong numbers (see Pawn's wrong default weights after a patch).

**Design rules for poe-coach:** a separate always-on-top transparent window and not injection. This is plain Win32 with no Overwolf dependency. No hooks, and read the clipboard only after a hotkey. Place the card beside the cursor, clamped to the screen, never over the centre or the health globes. Dismiss on Esc or a mouse move. Colour plus an icon and a word, because colour alone fails for colour-blind users. Show an "as of build X" stamp.

## Recommended scoring pipeline
1. **Parse** the Ctrl+C text and identify the slot. Rings and weapons are compared with the worse equipped one.
2. **Fast heuristic (under 50ms, offline):**
   - Guide-priority score: fuzzy-match mods to the slot's ranked list from the `.build`, with weight 1/rank, roughly (sum of matched weights ÷ best possible).
   - Defensive-gap score using the resist table in section 2.
   - Combine into Better / Similar / Worse versus the equipped item, and show a "rough" badge.
3. **Accurate delta (async, about 0.5 to 3s):** the warm LuaJIT PoB2 process, equip the item, return the Full DPS %, EHP %, resist and Spirit deltas. Replace the heuristic verdict when it lands, with the badge changing to "PoB-checked". Show the heuristic immediately so nothing blocks.
4. **Trade value (optional, on a second hotkey or expand):** weighted trade2 query from PoB's mod weights, with band and confidence.
5. **Verdict rule:** Green if DPS ≥ +3% (or EHP ≥ +3%) with no cap regression. Yellow if between -3% and +3%, or an upgrade that breaks a resist cap. Red if worse. Thresholds are my guess, so tune them with testers.

## "One glance" card
Top to bottom, about 280 px wide:
1. **Verdict bar (large):** green "UPGRADE", yellow "SIDEGRADE / FIX RESISTS", red "SKIP", grey "UNKNOWN" if parsing failed. Includes an arrow icon.
2. **Headline number:** "+12% DPS" in big white text. Beneath, small: "EHP +4%".
3. **One reason line:** for example "Closes your 28% cold gap" or "Matches guide mods 1, 2 and 4".
4. **Worth:** "~3 ex (5 listings)" with a Low / High confidence tag. Hidden until the user expands.
5. **Warnings (red chips):** "Fire res -20% below cap", "Needs 15 more Dex", "Lost 8 Spirit".
6. **Footer (tiny, grey):** "vs. your Ring 2 · PoB-checked · build v3". An expand chevron opens the breakdown, with mod-by-mod match and the full stat diff.

Left unverified: Mobalytics, Blitz and Porofessor design specifics beyond user complaints, and RaiderIO. I did not test any repo.
