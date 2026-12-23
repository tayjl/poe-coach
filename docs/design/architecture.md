# poe-coach: architecture plan (MIT, fresh history)

Plan only, no code. Sources:
- Research notes (`docs/research/`), 01–08.
- Path of Assistant notes (`docs/research/05-path-of-assistant-notes.md`). PoA's source is used for reference only, from a local clone.
- Hermes source at `hermes/hermes-agent` (read-only).

Local checks: the user's own PoB2 is 0.26.0. Client.txt lines confirmed: `: Jane_Lich (Lich) is now level 45`, `: Jane_Lich has been slain.`, `[SCENE] Set Source [Aggorat]`. BuildPlanner holds 7 Lich stages plus 4 "SHIELD WALL" files.

## Decisions (2026-12-19)

| # | Topic | Decision |
|---|---|---|
| D1 | Rare prices | **First:** a value tier with a confidence level, plus a **Search on trade** button that opens the browser. No trade API calls. **Later:** an opt-in setting, **off by default**, with a clear ToS-risk warning. It sends one trade2 search per click, with no POESESSID or cookie, and follows the `X-Rate-Limit-*` and `Retry-After` headers. |
| D2 | PoB2 | The app **pins and manages its own PoB2 copy**, because the app is meant for other players too. It downloads a pinned release (MIT; the licence notice is kept) and checks its SHA-256. The copy is stored under the app data folder, together with the Lua runtime it needs, and is updated only when the user clicks update. The user's own PoB2 is at most an optional place to import builds from; it is never run. |
| D3 | Card trigger | The card pops up on every item Ctrl+C while PoE2 is focused. A setting switches to a dedicated hotkey. Ctrl+D is blocked because Exiled Exchange 2 uses it. |
| D4 | AI | Both directions. **First:** Hermes calls the app's CLI through a skill shipped in the repo. **Later:** the in-app Ask tab runs Hermes. |
| D5 | Repo | This repo, fresh history, MIT. Learn from Path of Assistant; never copy its code. |
| D6 | Scope (2026-12-22) | A public Mobalytics replacement and competitor for PoE2, polished to that level. The in-game guide overlay is core, not a Phase 6 extra. Roadmap order is to be reworked from the overlay research and design. |

## Project rules

See `.hermes.md` at the repo root (the single source).

## 1. Product principles and the verdict card

| # | Principle | From |
|---|---|---|
| P1 | **One answer, then drill down.** Verdict → one reason → details on click. | 01 §4, 04 §4 |
| P2 | **Numbers are deterministic, AI is optional.** No AI call sits on the verdict path. Every number shows its source and age. | 01 §6 |
| P3 | **Zero input.** Watch files and clipboard. Never ask for something we can detect. | 01 #4, 02 gap |
| P4 | **Stage-aware.** Advice for the current act and stage, never the level-95 build. | 01 #5, coaching skill |
| P5 | **Hands off the game.** Read the clipboard only after a copy made while PoE2 is focused. The app never sends keys, so hotkey mode shows the item the user last copied. | 03 §3 |
| P6 | **Fast, then exact.** A rough verdict in under 50 ms, upgraded to "PoB-checked" when the calculation lands. | 04 |
| P7 | **Gaps beat totals.** "Closes your 28% cold gap" beats "+30 cold res". | 04 §2 |
| P8 | **Price is a band with a confidence level, never a bare number.** | 04 §3 |

**Verdict card** (about 300 px wide, beside the cursor, clamped to the screen, never over the centre or the globes). It appears on every item Ctrl+C or Ctrl+Alt+C while PoE2 is focused.

**Hotkey mode.** Settings → *Show the card*: "When I copy an item" / "Only when I press my hotkey". The user records a key. Ctrl+D is rejected with "Ctrl+D is used by Exiled Exchange 2. Choose another key." Pressing the key shows the item copied in the past 30 s; if there is none, the card says "Copy an item in the game first (Ctrl+C)."

```
┌───────────────────────────────┐
│ ▲ UPGRADE            Ring 2   │  verdict bar: colour + icon + word
│ +12% DPS                      │  headline (largest delta)
│ EHP +4% · Spirit ±0           │
│ Closes your 28% cold gap      │  one reason line
│ [Fire res 9% under cap] [Dex] │  warning chips (max 3)
│ Worth: Likely valuable · Low  │  rares: tier + confidence + [Search on trade ↗]
│ Rough · ACT 3 stage · 2m      │  footer: method · stage · snapshot age   ⌄
└───────────────────────────────┘
```

**Verdicts:**
- `▲ UPGRADE` (green)
- `◆ SIDEGRADE` / `◆ FIX RESISTS` (amber)
- `▼ SKIP` (red)
- `? CAN'T READ ITEM` (grey)

**Starting rule** (tune with testing): upgrade if DPS or EHP ≥ +3% and no cap regression; sidegrade if within ±3%, or if it is an upgrade that breaks a cap; otherwise skip.

Esc or moving the mouse away dismisses the card, and a pin icon keeps it open. Uniques and currency show `Worth: ~3 ex · 2h ago`.

## 2. Stack

**Recommendation: one Python 3.11 process (uv, src layout) + PySide6 Qt Widgets + SQLite (WAL) + an app-managed PoB2 headless worker (child process).**

| Concern | Choice | Why |
|---|---|---|
| Language | Python 3.11 (installed; every library supports it) | The student knows it. Core logic stays testable without a UI. |
| UI | PySide6 (LGPL, dynamic link): tray icon, frameless `Qt.Tool` top-most card, main window | One language, one process, with no browser or JS build. `QClipboard.dataChanged` is event-driven, unlike PoA's 250 ms poll. Qt windows can be translucent and click-through, which is the overlay path. |
| Hotkeys / foreground | `platform/win32.py` (ctypes `RegisterHotKey`, `GetForegroundWindow`) behind an interface | Mac/Linux can come later. |
| Calc engine | Pinned PoB2 release in `%LOCALAPPDATA%/poe-coach/engine/<version>/` plus its Lua runtime, JSON lines over stdio | Every player gets the same numbers. Nothing depends on whatever PoB2 the user has installed. |
| Packaging | uv for development. PyInstaller one-folder build, then an Inno Setup installer. The engine is downloaded on first run (with consent), not bundled. | Smaller installer, and the engine updates without reinstalling the app. |
| HTTP | `httpx`, ETag cache, honest UA `poe-coach/<ver> (+repo URL)` | Research 03 §7. |

**Alternatives:**
- (a) **pywebview + HTML/CSS:** web styling, but needs WebView2 and two languages.
- (b) **Tauri + Python sidecar:** the best overlay story, but three toolchains is too much for one student to own.

Qt Quick (QML) is the upgrade path inside the same stack if needed.

**Overlay later:** the same `VerdictCard` widget in a translucent, top-most window docked to a screen edge. The strip is click-through; the panel takes clicks in its own rectangle (focus behaviour not yet proven, step O0). Plan: [overlay/ui-spec.md](overlay/ui-spec.md). It needs PoE2 in windowed or borderless mode. No hooks and no injection.

## 3. Module map

```
src/poecoach/
  core/       models.py, bus.py (events), services.py (facade: the ONLY API for ui/cli/mcp/ai)
  platform/   paths.py (Steam VDF, Documents known-folder, app data dir), win32.py (hotkey, foreground)
  ingest/     clipboard.py, itemtext.py, clientlog.py, configini.py, buildfile.py, pobcode.py, watch.py
  storage/    db.py, migrations/0001_init.sql …
  engine/     pin.toml (version, asset URL, sha256, runtime URL+sha256, licence path), manager.py
  calc/       worker/ (headless.lua, worker.py), engine.py (pool, smoke test), heuristic.py
  pricing/    ninja.py, scout.py, ggg_exchange.py, cache.py, rare.py, tradelink.py, trade_optin.py
  guide/      stages.py, diff.py, resist.py, data/{campaign_penalties.toml, zones.toml}
  verdict/    score.py (heuristic + PoB delta + price → Verdict)
  ai/         profile.py, registry.py, resolve.py, brief.py, adapters/{hermes_cli,anthropic_sdk,openai_compat,agent_cli}.py
  tools.py    one table of tool functions → CLI subcommands AND MCP tools
  cli/        main.py (`poecoach …`), mcp.py (`poecoach mcp`, stdio)
  ui/         app.py, tray.py, card.py, main_window.py (Character · Progress · Loot · Skills · Tree, Settings as a cog)
data/mods.json   mod templates generated from the pinned PoB2 data by scripts/gen_mods.py (committed, version-stamped)
integrations/hermes/skills/poe-coach/SKILL.md   (shipped in the repo; the user installs it)
tests/fixtures/  trimmed Client.txt, the 7 .build files, item copies, PoB XML
LICENSE (MIT), NOTICE, licenses/ (PoB2, LuaJIT)
```
Import rule: `ui`, `cli` and `ai` import `core.services` only. `core` imports nothing from Qt.

| Module | Design |
|---|---|
| **ingest/clipboard** | On `dataChanged`, read the clipboard only if the foreground exe is `PathOfExile*.exe`. Dedupe by hash. Then either show the card (copy mode) or keep the item for 30 s (hotkey mode). |
| **ingest/itemtext** | A fresh deterministic parser (ideas from EE2's MIT parser, credited in NOTICE). It uses the committed `data/mods.json`, so it works before the engine is downloaded. English first; other languages come from data tables, never from AI. |
| **ingest/clientlog** | Polls the file size every 1 s, reads new complete lines and remembers the byte offset (resets if the file shrinks). Events: `level`, `death` (own name only), `zone` (`Generating level N area "G3_14"` + `[SCENE]`) → act via `zones.toml`, `passive_alloc`, `points_granted`. Active character = latest own event, cross-checked with `active_builds`. |
| **ingest/configini** | Reads `active_builds` (character → `.build` path) only. |
| **ingest/buildfile** | `watchdog` on `BuildPlanner/`. Reads passives (id, level_interval, weapon_set), skills + supports, and inventory_slots (`additional_text` → ranked priority lines). Groups files into a guide family by the shared title suffix and orders stages ACT n → EARLY ENDGAME → ENDGAME. |
| **ingest/pobcode** | Pasted PoB code or pobb.in link → XML. **Optional import:** "Import from my Path of Building 2" opens a file picker at the user's PoB2 Builds folder when one is detected. The user's PoB2 is never run. |
| **engine/manager** | Reads `pin.toml`. Downloads the pinned **release asset** (not a git source archive, whose bytes can change) to a temp folder and checks SHA-256 before unpacking. Writes to `engine/<version>/`, keeps PoB's `LICENSE.md`, then switches the active version atomically and keeps the previous one for rollback. The Lua runtime (PoB's `lua51.dll` via ctypes, or a pinned LuaJIT, MIT; spike 0.2 decides) has its own pin and checksum. Updates happen only when the user clicks **Update engine** in Settings. A new app release may ship a newer `pin.toml`, but it applies only after that click. |
| **storage** | `%LOCALAPPDATA%/poe-coach/coach.db`; numbered SQL migrations + `schema_version`. The app is the only writer; CLI and MCP read it and send calculations through the app. |
| **calc** | One warm worker on the active engine. A smoke test at start (a fixture build's Life within 1%). Ops: `load`, `eval_item(slot, text)` → Full DPS, EHP, resists, Spirit and attribute deltas, plus `stats`. Rings and weapon sets are checked in both slots and the better one is shown. No engine or a failure → "Rough" badge plus a reason. |
| **calc/heuristic** | Offline, under 50 ms: guide-priority match (weight 1/rank), resist-gap closure, weapon DPS from base data. Always runs first. |
| **pricing** | Bulk only: poe.ninja, poe2scout and the GGG exchange CDN, at most hourly per category, with ETag; values in exalts. **Rares:** `rare.py` gives a tier ("Vendor" / "Worth a check" / "Likely valuable") with a confidence level. `tradelink.py` builds a trade-site search URL that opens in the default browser. `trade_optin.py`, **off by default**: one search plus one fetch per click, honest UA, no cookie, waits as `X-Rate-Limit-*` and `Retry-After` say, and turns itself off for the session after a 429. |
| **guide** | Stage pick: act from the log → stage → level_interval; a user pin overrides. Diff: passives, gems and supports, slot priorities, resist gaps. The penalty TOML is editable: A1 0, A2 −10, A3 −20, A4 −30, A5/A6 unverified for 1.0, endgame −60, chaos excluded. Output: at most 3 next actions, in this order: cap gaps → gems → Spirit/attributes → passives → weakest slot. |
| **ai** | See below. |
| **ui** | Tray (always running, optional start with Windows) and the card. Now panel: character, level, act, stage, 3 next actions, resist gap bars, deaths this session, snapshot age, engine status. Settings → Prices (opt-in), Engine, Card trigger, AI. |

**Opt-in wording (Settings → Prices):**
- Toggle label: "Check rare prices from inside poe-coach (experimental)".
- Help text, always visible: "Off: Search on trade opens the trade site in your browser. On: poe-coach runs one search on the official trade site each time you click. GGG doesn't document this for apps, so it may stop working or be limited, and using it is at your own risk. poe-coach never uses your login and waits when the site asks it to."
- Turning it on shows that text in a confirm dialog with the buttons `Turn on` and `Keep off`.

**Storage tables (0001):**
- `schema_version`, `settings(key, json)`, `consents`, `characters`
- `log_events(ts, character_id, kind, payload, file_gen, file_offset UNIQUE(source, file_gen, file_offset))`, `zones(area_id, name, act)`
- `guides(id, family, path, sha256, author, link)`, `guide_stages(ordinal, label, act_from, act_to, lvl_min, lvl_max)`, `stage_passives`, `stage_skills`, `stage_slots`, `stage_slot_priorities(slot, rank, text_raw, stat_key, weight)`
- `engine_installs(version, path, sha256, runtime_sha256, installed_at, active, smoke_ok)`
- `snapshots(character_id, source: code|import|planner, taken_at, engine_version, xml, stats_json)`, `snapshot_items`, `snapshot_passives`, `snapshot_gems`
- `items_seen(hash, raw, parsed_json, ts)`, `evaluations(item_id, snapshot_id, slot, method, dps_pct, ehp_pct, res_json, verdict, reason, engine_version)`
- `prices(source, league, category, key, value_ex, volume, fetched_at)`, `http_cache(url, etag, fetched_at, status)`, `trade_searches(ts, query_hash, status, rate_state)`
- `ai_threads`, `ai_messages`

**Contract (`core/models.py`, shared by every step):**
- `Verdict{kind: upgrade|sidegrade|fix_resists|skip|unknown, method: rough|pob, slot, dps_pct, ehp_pct, spirit, res_deltas, reason, warnings[], worth: PriceBand|RareTier|null, trade_url, stage_label, engine_version, created_at}`
- `PriceBand{low, median, unit:"ex", count, confidence: high|low|none, source, as_of}`
- `RareTier{tier: vendor|check|valuable, confidence, reasons[]}`
- `LiveState{character, class, level, act, zone, stage_id, snapshot_age_s, deaths_session, engine{version, status}}`
- `NextAction{kind, text, source: guide|pob|heuristic, fact_ids[]}`

CLI and MCP JSON carries `"schema": "poecoach/1"`.

**No user-started server:** the running app listens on the local named pipe `\\.\pipe\poe-coach` for calculations. The CLI reads SQLite directly, and starts a short-lived worker of its own if the app is closed (slower, flagged in the output).

### AI layer, modelled on Hermes's provider layer

How Hermes does it (read from `hermes-agent`): each backend is a declarative **`ProviderProfile`** (`providers/base.py:176`: `name, aliases, api_mode, env_vars, base_url, auth_type ∈ api_key|oauth_*|external_process, default_aux_model`). Profiles register themselves into a registry (`plugins/model-providers/<name>/__init__.py` → `register_provider`; user plugins in `$HERMES_HOME/plugins/model-providers/` override built-in ones). A **runtime resolver** applies explicit choice > `config.yaml` > env > defaults and returns `{provider, api_mode, base_url, api_key, source}`. **Transports are chosen by `api_mode`**: `anthropic_messages` goes through `agent/anthropic_adapter.py`, which translates the internal OpenAI-style messages; `chat_completions` is used for everything OpenAI-compatible; external-process providers use `process://`. Each key is **scoped to its own base URL**. There is a fallback chain. The user's Hermes uses `provider: anthropic`, `api_mode: anthropic_messages`, `base_url: https://api.anthropic.com`.

poe-coach copies that shape at small scale:

| Piece | poe-coach |
|---|---|
| `AdapterProfile` | `name, display_name, kind (agent_cli \| sdk), api_mode (process_oneshot \| anthropic_messages \| chat_completions), env_vars, base_url, default_model, command[]`, plus `is_available()`, which never raises and never touches the network (same rule as Hermes `CatalogProviderBase`). |
| Registry | Built-in adapters, plus user TOML adapters in `%LOCALAPPDATA%/poe-coach/adapters/*.toml` (any CLI agent via a command template). A user file overrides a built-in of the same name. |
| Resolver | UI pick > settings > env (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`/`OPENAI_BASE_URL`) > auto-detect on PATH (`hermes` → `claude` → `codex`) > none, in which case the Ask tab explains the options. |
| Transport | `ask(brief: CoachBrief, question) -> Iterator[Chunk]`. One internal message format; each `api_mode` translates it. |
| `CoachBrief` | Versioned JSON of computed facts (LiveState, stage, gaps, last Verdict, NextActions, prices with age), capped at about 4k tokens. The system prompt says: use only these facts for numbers, cite `fact_ids`, and label general game knowledge as such (matches the user's coaching skill). |

Build order (D4):
1. **Hermes → app (first):** `integrations/hermes/skills/poe-coach/SKILL.md` teaches the agent `poecoach status|item|guide next|prices --json`. Hermes prefers CLI tools over MCP, and this needs no AI code in the app.
2. **MCP server** `poecoach mcp` (stdio, official `mcp` SDK), generated from `tools.py`, for Claude Desktop, Claude Code, Cursor and others.
3. **App → Hermes (later):** the Ask tab runs `hermes chat --query-file - --oneshot -Q --format stream-json [-p <profile>] -s poe-coach` with the brief on stdin, so there is no shell quoting. Hermes's own provider layer talks to Anthropic, and the app never sees a key. (The stream-json event shape still needs to be checked against a real run.)
4. **Other agent CLIs** (Claude Code `claude -p`, Codex and others) through TOML command templates.
5. **Built-in chat (optional):** `anthropic` SDK (`x-api-key`) or `openai` SDK with `base_url` (Ollama, LM Studio, OpenRouter). Keys are stored in Windows Credential Manager via `keyring` and sent only to their own base URL. **Reject** OAuth setup tokens (`sk-ant-oat…`), and never read Claude Code credential files. Consumer OAuth is not routed through the app.

## 4. Where we beat Path of Assistant

| PoA today (code map) | poe-coach |
|---|---|
| FastAPI backend + Next.js + pywebview overlay, two processes, frontend rebuilds | One Python process and one Qt UI, with no build step |
| 250 ms clipboard poll (`overlay_app.py:991`) | Event-driven `dataChanged` + foreground gate; optional dedicated hotkey (never Ctrl+D) |
| Runs the user's installed `lua51.dll` via hand-written ctypes, no version check (`worker.py:28`) | App-managed **pinned PoB2 copy**: checksum, smoke test, rollback, update only when the user clicks; the same numbers for every player; clear "Rough" fallback |
| Hand-written mod regex, AI CLI for translation | Mod templates generated from PoB2 data, locale tables |
| Stage picked by level only, no passive diff, no penalty model | Act-aware stages; passive, gem and slot diffs; editable campaign penalty table; gap-first ranking |
| One JSON blob per session, settings spread over JSON files | Normalised, versioned SQLite as the single store |
| Per-item trade2 only, no bulk prices | Bulk ninja/scout/GGG CDN cache. Rares get a value tier and a browser link; trade2 only as an off-by-default opt-in that follows the rate limits |
| Client.txt without deaths, act or Config.ini | Deaths, act, `active_builds` → guide link with no setup |
| Nine AI CLIs required for chat | AI optional; profile registry like Hermes; Hermes skill on the CLI first, then MCP, Ask tab, SDK |
| No snapshot freshness | "Gear snapshot 3 h old (lvl 41 → 45)" + "I equipped this" button |

## 5. Zero-setup first run

**Auto-detected:**
- Client.txt: Steam `libraryfolders.vdf` + `appmanifest_2694490.acf`, then the standalone path.
- Config.ini and BuildPlanner: Documents known-folder, OneDrive-safe.
- The active character (log, cross-checked with `active_builds`), guide family and stage (`.build` names + current act).
- The league (poe.ninja leagues).
- Hermes, Claude Code and Codex on PATH.
- The user's own PoB2 Builds folder, used only to pre-open the optional import picker.

**User does once** (one screen):
1. **Consent:** "poe-coach reads Client.txt, your game Config.ini and your Build Planner files. It reads the clipboard only when you copy an item in Path of Exile 2. It never touches the game." Plus the GGG non-affiliation notice.
2. **Engine checkbox**, ticked by default: "Download Path of Building 2 <version> for exact numbers (<size> MB, MIT licence)." `<version>` and `<size>` come from `pin.toml`. If unticked or offline, the Now panel says: "Exact numbers are off. Go to Settings → Engine to download."
3. `[Start]`. The first card appears on the first item Ctrl+C. Optional later: paste a PoB code or click "Import from my Path of Building 2"; pick an AI adapter; switch the card to a hotkey.

## 6. Roadmap

Owner profiles: **database**, **backend**, **frontend**. **Parallel** = can run at the same time as the other "yes" steps in its group once its needs are met. Pinning call: the engine manager is **Phase 2.1 but may start during Phase 1** (right after spike 0.2), so Phase 1 stays a small slice with heuristic verdicts only.

**State (2026-12-22):** Tracked pairs Steps 1 to 4 (`docs/design/tracked-pairs.md` §8) are built, not committed or pushed. They add database schema 8 (migrations 0007 and 0008), Settings and the pair picker, and a window shell with the Character, Progress and Loot tabs. Their step numbers are not the roadmap step numbers above. Nothing else in this table is marked done here.

| Step | Owner | Files | Acceptance checks | Verify command | Parallel |
|---|---|---|---|---|---|
| **0.1** Scaffold | backend | `pyproject.toml`, `src/poecoach/__init__.py`, `tests/`, `.github/workflows/ci.yml` (windows-latest), `.hermes.md` (the project rules), LICENSE, NOTICE | CI green on a placeholder test; `--version` prints | `uv run pytest -q && uv run poecoach --version` | yes, with 0.2 |
| **0.2** Spike: managed PoB2 engine | backend | `docs/adr/0001-pob-engine.md`, `scratch/spike_engine.py` (not shipped), draft `src/poecoach/engine/pin.toml` | Downloads the pinned PoB2 **release asset** (not the user's install) to a temp folder; SHA-256 recorded. Headless load of the Jane_Lich XML gives Life/ES/Full DPS within 1% of the PoB GUI; warm eval < 300 ms. ADR picks the Lua runtime (ctypes on PoB's `lua51.dll` vs a pinned LuaJIT exe) and lists needed files, size, licences, SmartScreen/AV behaviour | `uv run python scratch/spike_engine.py --xml tests/fixtures/pob/jane_lich.xml` | yes, with 0.1 |
| **Phase 1: Ctrl+C an item → rough verdict for my guide stage, live act/level** (no engine needed) | | | | | |
| 1.1 Storage + migrations + contract models | database | `storage/db.py`, `storage/migrations/0001_init.sql`, `core/models.py` | Empty → v1; re-run is a no-op; JSON round-trip of every model | `uv run pytest -q tests/storage tests/core` | yes (needs 0.1) |
| 1.2 Paths + Config.ini + Client.txt tailer | backend | `platform/paths.py`, `ingest/clientlog.py`, `ingest/configini.py`, `guide/data/zones.toml` | Fixture → level/death/zone/act events; offset resume; truncation; other players' deaths ignored | `uv run pytest -q tests/ingest/test_clientlog.py tests/ingest/test_configini.py` | yes |
| 1.3 `.build` parser + stages | backend | `ingest/buildfile.py`, `guide/stages.py` | 7 Lich files → 6 ordered stages + separate Shield Wall family; priority lines parsed from `additional_text` | `uv run pytest -q tests/ingest/test_buildfile.py` | yes |
| 1.4 Item text parser + mod data | backend | `ingest/itemtext.py`, `scripts/gen_mods.py`, `data/mods.json` | 30 fixtures (normal + advanced copy): rarity, base, slot, mods, corrupted/unidentified; `mods.json` stamped with the pinned PoB version | `uv run pytest -q tests/ingest/test_itemtext.py` | yes (gen script uses the spike's download) |
| 1.5 Heuristic verdict + services facade | backend | `calc/heuristic.py`, `verdict/score.py`, `core/services.py` | Golden item × stage → expected `Verdict` (method `rough`) | `uv run pytest -q tests/verdict` | no (needs 1.1–1.4) |
| 1.6 Qt shell: tray, clipboard gate, card, Now panel, card-trigger setting | frontend | `ui/app.py`, `ui/tray.py`, `ui/card.py`, `ui/main_window.py`, `platform/win32.py` | pytest-qt for every card state; card < 200 ms after a copy; copy vs hotkey mode; Ctrl+D rejected with the exact message; Esc dismisses; visible keyboard focus | `uv run pytest -q tests/ui` + manual in-game copy | yes (fake facade on 1.1) |
| 1.7 CLI `status / item / guide next` | backend | `tools.py`, `cli/main.py` | `--json` validates against `poecoach/1`; works with the app closed | `uv run poecoach status --json` | no (needs 1.5) |
| **Phase 2: managed engine + exact numbers** | | | | | |
| 2.1 Engine manager + Settings → Engine | backend + frontend | `engine/pin.toml`, `engine/manager.py`, `ui/main_window.py` (Engine) | Checksum mismatch → refuse + delete; atomic activate; rollback; offline → clear message; updates only on click; licence file kept | `uv run pytest -q tests/engine` (mocked HTTP + tiny fake asset) | yes, with Phase 1 (needs 0.2) |
| 2.2 PoB worker on the managed engine | backend | `calc/worker/headless.lua`, `calc/worker/worker.py`, `calc/engine.py` | Smoke test passes on the pinned engine; crash → restart with backoff; failure → "Rough" + reason | `uv run pytest -q -m pob tests/calc` | no (needs 2.1) |
| **[2.3](verdict-engine.md)** Contract v2 (`guide_pick`, `later`, guide/unique/worn refs) + migration 0002 | database | `core/models.py`, `storage/migrations/0002_verdict_engine.sql` | `/1` JSON still loads; v1 → v2 DB keeps rows; CLI emits `poecoach/2` | `uv run pytest -q tests/core tests/storage tests/cli` | yes, with 2.4, 2.5 |
| **[2.4](verdict-engine.md)** PoB code paste + PoB2 save reader + Builds folder discovery (no fetch) | backend | `ingest/pobcode.py`, `ingest/pobxml.py`, `ingest/gearsource.py`, `platform/paths.py`, `calc/slots.py` | Code ↔ XML; links refused with a message; `Settings.xml` buildPath honoured | `uv run pytest -q tests/ingest/test_pobcode.py tests/ingest/test_pobxml.py tests/platform` | yes, with 2.3, 2.5 |
| **[2.5](verdict-engine.md)** Unique data from the pinned PoB2 (enabler flag, level) | backend | `scripts/gen_uniques.py`, `data/uniques.json`, `data/enablers.toml`, `verdict/uniques.py` | Last variant only; 98 Grants Skill; version-stamped | `uv run pytest -q tests/verdict/test_uniques.py` | yes, with 2.3, 2.4 |
| **[2.6](verdict-engine.md)** My build: saves watcher, Sync, Ctrl+C slot updates | backend | `ingest/pobsaves.py`, `verdict/worn.py`, `core/services.py` | Newest save loads; worn copy recognised; both rings | `uv run pytest -q tests/ingest/test_pobsaves.py tests/verdict/test_worn.py` | yes, with 2.7, 2.8 (needs 2.3, 2.4) |
| **[2.7](verdict-engine.md)** Guide lookup + guide from a pasted PoB code | backend | `guide/lookup.py`, `guide/pobguide.py` | now/later/earlier/not listed; item sets → stages | `uv run pytest -q tests/guide` | yes, with 2.6, 2.8 |
| **[2.8](verdict-engine.md)** PoB compare: resists, act penalty, both ring slots | backend | `calc/worker/headless.lua`, `calc/compare.py` | Resists match the PoB GUI; better ring slot chosen | `uv run pytest -q -m pob tests/calc` | yes, with 2.6, 2.7 (needs 2.4) |
| **[2.9](verdict-engine.md)** Verdict decision table + card wording (Rough fallback wired) | backend | `verdict/decide.py`, `verdict/explain.py`, `core/services.py` | Every table row and example A–F; price never decides | `uv run pytest -q tests/verdict && uv run pytest -q -m pob tests/verdict` | no (needs 2.3–2.8) |
| **[2.10](verdict-engine.md)** Card content, My build settings, guide paste | frontend | `ui/card.py`, `ui/main_window.py`, `ui/app.py` | Rough → PoB-checked in place; I'm wearing this; keyboard focus | `uv run pytest -q tests/ui` + manual | yes (fake facade after 2.3) |
| **[2.11](verdict-engine.md)** Labelled rare estimate (optional) | backend | `calc/worker/headless.lua`, `verdict/estimate.py` | "Estimate:" label; never changes the kind | `uv run pytest -q -m pob tests/verdict/test_estimate.py` | yes, with 2.10 |
| **Phase 3: prices** | | | | | |
| 3.1 Bulk clients + cache + scheduler | backend | `pricing/ninja.py`, `scout.py`, `ggg_exchange.py`, `cache.py` | ETag 304 path; ≤ 1 fetch/h/category; offline uses cache + age | `uv run pytest -q tests/pricing` | yes, with Phase 2 (needs 1.1) |
| 3.2 Worth line, rare tier, Search on trade link (D1 a) | backend + frontend | `pricing/rare.py`, `pricing/tradelink.py`, `ui/card.py` | Uniques/currency show ex + age; rares show a tier, never a bare number; link opens the default browser; zero trade API requests (test asserts it) | `uv run pytest -q tests/pricing/test_rare.py tests/ui/test_card.py` | no (needs 3.1, 1.6) |
| 3.3 Opt-in trade search, off by default (D1 b) | backend + frontend | `pricing/trade_optin.py`, `ui/main_window.py` (Prices) | Off by default; confirm dialog with the exact warning; one search + fetch per click; no Cookie header (asserted); follows `X-Rate-Limit-*`/`Retry-After`; off for the session after a 429 | `uv run pytest -q tests/pricing/test_trade_optin.py` | no (needs 3.2) |
| **Phase 4: guide coach** | | | | | |
| 4.1 Diff engine + next 3 actions | backend | `guide/diff.py` | Fixture snapshot vs ACT 3 → expected missing gems, nodes, gaps | `uv run pytest -q tests/guide` | yes, with Phase 3 (needs 2.3) |
| 4.2 Guide tab, Now actions, deaths per session | frontend | `ui/main_window.py` | Updates on level and zone events | `uv run pytest -q tests/ui/test_now.py` | no (needs 4.1) |
| **Phase 5: AI (D4 order)** | | | | | |
| 5.1 Hermes skill on the CLI (first) | backend | `integrations/hermes/skills/poe-coach/SKILL.md`, `docs/hermes.md` | Every command has an example; each example's output validates against `poecoach/1` | `uv run pytest -q tests/integrations/test_skill_examples.py` | yes (any time after 1.7) |
| 5.2 MCP server | backend | `cli/mcp.py` | MCP inspector lists the tools; same JSON as the CLI | `uv run pytest -q tests/cli/test_mcp.py` | yes, with 5.1 |
| 5.3 Adapter registry + Ask tab running Hermes (later) | backend + frontend | `ai/profile.py`, `registry.py`, `resolve.py`, `brief.py`, `adapters/hermes_cli.py`, `adapters/agent_cli.py`, `ui/main_window.py` (Ask) | Fake `hermes` binary test; brief ≤ 4k tokens; stream-json parsed (check the real event shape first); no key in logs | `uv run pytest -q tests/ai` | no (needs 5.1) |
| 5.4 SDK chat (Anthropic + OpenAI-compatible) | backend + frontend | `ai/adapters/anthropic_sdk.py`, `openai_compat.py` | Mocked HTTP; `sk-ant-oat` rejected; key sent only to its base URL | `uv run pytest -q tests/ai/test_sdk.py` | yes, with 5.3 |
| **R.1** Contributor files (after the first proper release) | docs | `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, `.github/ISSUE_TEMPLATE/`, `.github/PULL_REQUEST_TEMPLATE.md` | Setup, test and safety rules match `.hermes.md`; templates ask for PoE2 version and PoB pin | manual review | after first release |
| **6** Installer, start with Windows, docked overlay, `oauth_ggg` stub (for when GGG reopens registration) | backend + frontend | `packaging/poecoach.spec`, `packaging/installer.iss`, `ui/overlay.py`, `ingest/oauth_ggg.py` | Clean-VM install → first run downloads and verifies the engine; overlay is click-through | `uv run pyinstaller packaging/poecoach.spec` + VM checklist | yes, within the phase |

**After the in-game guide overlay (owner, 2026-12-22), in order:** (1) own tips on a stage, slot, skill or tree step; (2) shareable guide files with a documented format; (3) a guide website, as a separate later project.

## 7. Risks

| Risk | Mitigation |
|---|---|
| A PoB2 release changes its layout or Lua runtime | Pin + ADR; smoke test before activation; keep the previous engine for rollback; heuristic always works |
| Download tampering or a changed asset | SHA-256 in `pin.toml`; release assets only, never source archives; refuse on mismatch |
| AV/SmartScreen flags the downloaded DLL/exe | GitHub release URLs only; spike 0.2 documents the behaviour; fall back to rough verdicts |
| Trade opt-in breaks or is rate-limited (AMBER under ToS 7i) | Off by default with a warning; follows the headers; the browser link always works |
| Client.txt changes or isn't English; Act 5/6 penalties unverified; poe.ninja limits | One tested parser module + "log not understood" state; editable TOML marked "assumed"; hourly ETag fetches with poe2scout/GGG fallbacks |

**Checks still to do** (not questions for the user):
- The Hermes `stream-json` event shape, before 5.3.
- The trade-site search URL format, before 3.2.
- The Act 5/6 resistance penalties for 1.0.

The earlier open questions are answered; see **Decisions (2026-12-19)** at the top.

