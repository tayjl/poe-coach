# PoE2 tool landscape for poe-coach (research as of 2026-12-19)

"Active" = GitHub `pushed_at` from api.github.com/repos/<owner>/<repo> (fetched 2026-12-19). Verdicts: **REUSE** (lib/data), **INTEGRATE** (read output), **LEARN**.

## 1. Core engines and data

| Tool | What / input | Live? | Stack / licence | Active | Verdict |
|---|---|---|---|---|---|
| **PoB2 Community** ([repo](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2)) | Offline planner: DPS, EHP, Spirit, tree deltas. Input: build XML/share code. | Snapshot (calc on demand) | Lua, MIT (README) ([licence](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2#licence)); GitHub reports NOASSERTION | Push 2026-12-19; v0.26.0 per [poe2k](https://poe2k.com/db/tools/exilelens.md) | **REUSE** as the calc engine |
| PoB2 headless | **Yes.** `src/HeadlessWrapper.lua` states it runs "headless on any OS", LuaJIT preferred ([file](https://raw.githubusercontent.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/dev/src/HeadlessWrapper.lua)). | | | | |
| **poe2brain** ([repo](https://github.com/lifan-builds/poe2brain)) | CLI+MCP: persistent LuaJIT PoB2 JSON-RPC daemon pinned to PoB2 v0.26.0, loads PoB codes/poe.ninja/maxroll/pobb.in/`.build`, exports share code or GGG `.build` JSON, trade2 upgrades, crafting, SQLite+FTS5 data ([PyPI](https://pypi.org/project/poe2brain/0.2.7/)). Windows CI. | Live trade2 + local calc | Python, **GPL-3.0** + CLA | Push 2026-12-19; 374 stars | **LEARN** (GPL would infect poe-coach; best architecture reference). Study its daemon pattern |
| **brunogallo/Poe-Build-Skill** ([SKILL.md](https://github.com/brunogallo/Poe-Build-Skill/blob/main/skills/poe2-build/SKILL.md)) | Agent skill: scripts run PoB2 headless via bundled LuaJIT (`runlua.py`) for DPS/EHP, trade prices, poe.ninja comparisons. | On demand | Python+Lua, MIT | Push 2026-12-19 (1 star) | **REUSE/LEARN**: closest to the "CLI tools not MCP" idea |
| **the-ai-r/poe2-build-skills** ([repo](https://github.com/the-ai-r/poe2-build-skills)) | Skills running PoB2 headless: calculate/compare/edit | On demand | Lua, MIT | Push 2026-09-28 | LEARN |
| seagoat/pob-calc-mcp ([topic list](https://github.com/topics/path-of-building?l=lua)) | Headless PoB1/PoB2 MCP, persistent LuaJIT workers | On demand | Lua, MIT | Push 2026-12-08 | LEARN (worker pool) |
| pob-cli / pathofbuilding-mcp | PoE1 only: [pob-cli](https://github.com/qpooqp777/pob-cli), [pathofbuilding-mcp](https://pypi.org/project/pathofbuilding-mcp/0.5.0/) | n/a | | | Ignore (PoE1) |
| "pobapi" / "pob-headless" | Searched; only PoE1 libraries and the generic [pob-headless-runtime](https://github.com/topics/path-of-building?l=lua) turned up. No PoE2 pobapi found. Treat as no standalone PoE2 library. | | | | |
| **poe2db.tw** | Fan DB: mods, gems, tree. Unofficial JSON at `poe2db.tw/data/passive-skill-tree/<ver>/data_us.json`, needs Referer header ([moberlin8 notes](https://github.com/moberlin8/poe2-project/blob/main/docs/api_endpoints.md)). No stated licence or API policy found. | Snapshot | Web | Updates per patch ([AFK Times](https://afktimes.com/en/path-of-exile-2/guides/best-tools-poe-ninja-poe2db-pob/)) | **REUSE** carefully for gem tiers and mods. Cache locally and be polite. Prefer the PoB2 data files, which are already in the repo |
| **Maxroll planner** | Public JSON `GET planners.maxroll.gg/profiles/poe2/<id>`, no auth ([poe2-copilot docs](https://github.com/ArponAG/poe2-copilot/blob/main/docs/development.md)). Terms not checked. | Snapshot | Web | n/a | **INTEGRATE** (guide import by link) |

## 2. Economy and price data

| Tool | What / input | Live? | Stack / licence | Active | Verdict |
|---|---|---|---|---|---|
| **poe.ninja economy API** ([docs](https://poe.ninja/docs/api)) | Documented public economy endpoints (PoE2: `/poe2/api/economy/leagues`, exchange overview). Responses cached about 5 min. No SLA or versioning. Desktop apps "should proxy through their own backend". Heavy users get blocked. | Near-live (about 5 min to 1 h) | Web | Live | **INTEGRATE**. Use sparingly with ETag caching |
| **poe.ninja builds/profiles/PoB API** | Officially **not allowed**: "internal... not available for third-party use" ([docs](https://poe.ninja/docs/api)). Reading the page DOM is the workaround another tool uses ([poe-ninja-build-cost](https://github.com/yaredmax/poe-ninja-build-cost)). | | | | **Avoid**. Build-comparison data should come from elsewhere or from the user |
| **poe2scout** ([repo](https://github.com/poe2scout/poe2scout)) | Item + currency prices, history; public API `api.poe2scout.com/swagger`. New clients must use `api.poe2scout.com`. | ~15 min TTL ([poe2brain notes](https://github.com/lifan-builds/poe2brain/blob/f31975d08a979faf141dd8187d616c8c3bc07d30/.agents/skills/poe2brain/references/trade-economy.md)) | C#/Python, MIT | Push 2026-12-11 | **INTEGRATE**: best bulk base-unique/currency source, no auth. Verify rate limits yourself |
| **GGG trade2 API** | Official trade search for roll-sensitive items; per-IP rate limits, 30 min lockout if exceeded ([poe-ninja-build-cost](https://github.com/yaredmax/poe-ninja-build-cost)). | Live | | | **INTEGRATE** on demand only |
| **Exiled Exchange 2** ([repo](https://github.com/Kvan7/Exiled-Exchange-2)) | Hover item, hotkey, reads clipboard, shows price overlay. Needs no account. Fork of Awakened PoE Trade. | Live | Electron/Vue/TS, MIT | Push 2026-12-18; v1.0.104 | **LEARN** (clipboard parsing, price logic) and coexist. **REUSE** the item-parser code (MIT) if in TS. Don't rebuild the overlay |
| Awakened PoE Trade ([repo](https://github.com/SnosMe/awakened-poe-trade)) | PoE1 original | Live | MIT | Push 2026-11-30 | LEARN |
| **Sidekick** ([repo](https://github.com/Sidekick-Poe/Sidekick)) | PoE1+2 price check, dangerous map mods. Uses poe2scout, poe.ninja, poe2db. | Live | C#/Blazor, MIT | Push 2026-12-19 | LEARN / coexist. Same .NET stack if poe-coach picks C# |
| **Exilence CE** (successor to Exilence Next; [repo](https://github.com/exilence-ce/exilence-ce)) | Net worth, profit/hour from stash. Needs GGG login. [Legacy repo archived 2026-11-23](https://github.com/exilence-ce/exilence-ce-legacy). | Periodic | Rust+GPUI, AGPL-3.0 | Push 2026-12-06 | **Skip**; out of scope. AGPL means no code reuse. PoE2 support not verified |
| RuneshapePriceChecker ([repo](https://github.com/Barragek0/RuneshapePriceChecker)) | OCR price overlay for one league mechanic | Live | | | Skip |

## 3. Build guides and in-game

| Tool | What / input | Live? | Stack / licence | Active | Verdict |
|---|---|---|---|---|---|
| **GGG Build Planner `.build`** | JSON files in `Documents\My Games\Path of Exile 2\BuildPlanner`. Root `Build`: name, ascendancy, passives, skills, items. Game shows tree overlay. No in-game editing ([schema summary](https://github.com/moberlin8/poe2-project/blob/main/docs/api_endpoints.md), [GGG docs](https://www.pathofexile.com/developer/docs/game#build-planner)). | Snapshot | JSON | Official | **REUSE** as import and export format |
| **Mobalytics** | Build guides; per-section `.build` export, so one file per Act/Mid/End stage ([Reddit](https://www.reddit.com/r/PathOfExile2/comments/1tqg6t0/mobalytics_now_supports_build_export/)). Gear stats become tooltips only. Manual download, unzip, copy ([video](https://www.youtube.com/shorts/4WQhcAO3EdY)). | Snapshot | Web | Live | **INTEGRATE** via watching the BuildPlanner folder |
| **Mobalytics Desktop** | Overwolf app, free; its PoE2 "Build Tracker" detects your build stage and suggests next steps ([llms.txt](https://mobalytics.gg/llms.txt)). Note: the same page describes the Overwolf app mainly for Riot titles; PoE2 coverage of the desktop app not verified. | Live | Overwolf, closed, Plus is paid | Live | **LEARN** (the UX poe-coach should match), closed source |
| **Lailloken Exile-UI** ([repo](https://github.com/Lailloken/Exile-UI)) | AHK overlay QoL for PoE1+2, mostly leveling and QoL, SSF-oriented | Live | AutoHotkey, MIT | Push 2026-12-18 | LEARN only |

## 4. Closest competitors: upgrade finders and all-in-ones

| Tool | What | Stack / licence | Active | Verdict |
|---|---|---|---|---|
| **Path of Assistant** ([glama](https://glama.ai/mcp/servers/ariftahab/path-of-assistant/tree)) | Local-first workspace + HUD: Ctrl+C any item gives its DPS change via PoB2, "Should I equip this?" AI answer, `.build`/Mobalytics import, character sync, runs from any CLI agent | Python/FastAPI + Next.js, MIT; 64 stars, push 2026-12-19 | **LEARN hard**; it already covers about half of poe-coach's brief. Evaluate fork or contribute vs build |
| **ExileLens** ([poe2k](https://poe2k.com/db/tools/exilelens.md)) | Hover item vs PoB2 build: upgrade/downgrade/sidegrade | Windows, MIT, 46 stars, v1.2.0 2026-12-17 | **LEARN/INTEGRATE** (item scoring) |
| **ePOE** ([poe2k](https://poe2k.com/db/tools/epoe.md)) | Price check, upgrade suggestions, stash badges, build planner. Closed source | Windows/Linux | LEARN (UX only) |
| **poe2-copilot** ([docs](https://github.com/ArponAG/poe2-copilot/blob/main/docs/development.md)) | Follows a guide (Mobalytics/Maxroll), tells you what to do next, reads PoB2 saves | Python web app, no licence, 0 stars | LEARN (guide-diff model) |
| **rpeters1430/poe2-mcp** ([repo](https://github.com/rpeters1430/poe2-mcp)) | MCP server: GGG OAuth API or zero-config (poe.ninja account name, PoB2 code, `Client.txt` tail, Ctrl+C); advisory-only `emit_advisory` tool. Its offence stats are explicitly **not DPS** and have no PoB engine | TypeScript, **no licence file** (API reports none), 0 stars, push 2026-12-19 | **LEARN**: `Client.txt` event regex and advisory pattern. Do not copy code without licence |
| **moberlin8/poe2-project** ([repo](https://github.com/moberlin8/poe2-project)) | Scrapers, FAISS index, MCP bot; endpoint notes useful | Python, no licence, push 2026-09-01 | LEARN: endpoint notes only (poe.ninja rate limit "about 12 req/5 min" there is unofficial) |
| PoB "trade for upgrades" | Built into PoB: search trade for item upgrades, uses PoB calc (not re-verified for PoE2) | Lua | LEARN. poe2brain/Path of Assistant replicate it headlessly |
| poe.ninja item weights | No public equivalent found | | |

## The gap

Every tool above does one slice. PoB2 needs manual export/import. Price checkers know nothing about your build. Mobalytics knows the guide but not your gear value. Path of Assistant is nearest, but it needs a browser UI, a server and an external AI CLI. poe-coach's gap:

1. **Zero-input sync**: auto-watch `Client.txt` (zone, level), the BuildPlanner folder (guide), and clipboard (items). The player stops exporting.
2. **One merged answer per state**: "your best next upgrade, its approximate price, its DPS delta, and the next guide step", not 5 apps.
3. **Persistent local store** (SQLite) that an agent can read via a CLI, not an MCP daemon.
4. **Low-cognitive-load UX**: one glanceable panel, not a dashboard.

## Recommended reuse list

1. **PoB2 `HeadlessWrapper.lua` + LuaJIT**, run as a persistent worker (pattern from poe2brain/Poe-Build-Skill). Pin a PoB2 version, since PoB2 changes quickly.
2. **GGG `.build` JSON** as the guide import format. Watch the folder instead of the website.
3. **poe2scout API** (bulk) + **poe.ninja economy** (documented endpoints, ETag cache, proxy/cache locally) + **trade2** (single items on demand). Avoid poe.ninja builds API.
4. **Exiled Exchange 2 item-text parser** (MIT) for clipboard items. Or run EE2 side by side.
5. **Learn from, don't copy**: Path of Assistant (MIT, closest product), ExileLens (item verdict UX), poe2-mcp (`Client.txt` patterns, no licence), poe2brain (GPL, architecture only).
6. **Don't build**: price overlay, net-worth tracker, build theorycrafting UI.

## Unverified

- Exilence CE PoE2 support; Lailloken PoE2 feature list; Mobalytics Desktop PoE2 coverage.
- Maxroll and poe2db terms of use.
- Whether PoB2 "trade for upgrades" exists in the PoE2 fork.
- Star counts and dates are from GitHub on 2026-12-19.
