# Path of Assistant (@ 86ba48f): code map for an independent project

Scope change: no building inside this repo. This is a reference map of what to copy, what to avoid, and what to improve. Paths are relative to a local reference clone of ariftahab/path-of-assistant at commit 86ba48f (path not significant). Line numbers are from my reads; areas marked "skimmed" were only partly read.

## 1. Clipboard capture and overlay window

**How it works**
- `backend/overlay_app.py:991-1015` `_clipboard_and_focus_loop`: polls `GetClipboardSequenceNumber` every 250 ms (`_get_clipboard_seq`, `:548`). On a sequence change it checks the foreground window (`_foreground_window_info`, `:494`, via `GetForegroundWindow` + `QueryFullProcessImageNameW`). Only if `_clipboard_read_allowed` (`:238`) passes does it read `CF_UNICODETEXT` (`_read_clipboard_text`, `:522`, retries 3x). Then it checks `_is_new_clip` (`:247`, dedupe) and `is_poe_item_text` (`app/item_parser.py:116`) and queues the text.
- `overlay_app.py:52-` (`OverlayController`, `:554`): pywebview/WebView2 window. Win32 styles, `HWND_TOPMOST` re-asserted every ~2 s (`:1028-1034`), `RegisterHotKey` for the drawer key, held only while PoE 2 or the overlay is foreground (`:919`, `:952-956`).
- `backend/main.py:1669-1755`: the backend spawns the overlay with `subprocess.Popen` and drives the window with `ctypes` `ShowWindow`/`FindWindowW`.
- `overlay_app.py:409` `_ensure_backend_running` starts the FastAPI backend if it is not up.

**How well it works**: the reactive model (copy in game, the app reads it) is simple and does not touch game memory, which is good for ToS. The 250 ms poll and the foreground checks make it responsive.

**Limits**
- Windows-only: `ctypes.WinDLL` at import (`:252-253`), `pywebview` only on win32 (`requirements.txt:10`).
- The window-title/exe check is the only guard. Borderless or alt-tab edge cases are handled by polling, not events.
- Clipboard races: another program writing the clipboard in the same 250 ms can hide a copy.
- Reads the foreground title and exe to decide, so a PoE 2 window in another language or a renamed exe breaks it.

**Independent project should**: keep the sequence-number approach (cheap, no hooks). Use `AddClipboardFormatListener` (event, not polling). Keep the game-foreground gate. Keep the WebView2 overlay, but consider a plain Win32/Tauri/Electron shell if it must be cross-platform.

## 2. Headless PoB2 calc: launch and IPC

**How it works**
- `backend/app/pob_engine/__init__.py:57-77` `find_pob2_install`: looks for a user-installed PoB2 folder that has `lua51.dll`, `Launch.lua`, `Modules/`. It checks settings `pob2_install_dir`, env `POB2_INSTALL_DIR`, then APPDATA/LOCALAPPDATA/PROGRAMDATA/PROGRAMFILES.
- `:123-200` `PobEngine`: keeps one `worker.py` subprocess alive (`Popen`, `:179`) with JSON lines on stdin/stdout. Reader threads feed a `queue.Queue` (`:136-150`). Boot timeout 60 s, timeouts per op (`:30-42`). On failure it backs off 600 s (`:43-45`, `_back_off`).
- `backend/app/pob_engine/worker.py:28-65` `LuaJit`: `ctypes.CDLL(lua51.dll)` and direct calls to `luaL_*`/`lua_*`. `:93-105` `boot()`: chdir into PoB2, sets `package.path`, sets a scratch user path (`_user_path`, `:82`) so the real `Settings.xml` is never written, then loads `headless.lua` from memory.
- `backend/app/pob_engine/headless.lua`: stubs the SimpleGraphic API (`:1-40`) so PoB2's calc modules run without a window. Entry points: `poa_load_build` (`:140`), `poa_equip` (`:177`), `poa_compare` (`:235`), `poa_audit` (`:325`), `poa_try_mods` (`:395`), `poa_gems` (`:490`), `poa_skills` (`:533`).
- Protocol: one request per line, `{"op": "load"|"compare"|"equip"...}`, one JSON line back (`worker.py:8-12`).
- Tests stub the engine in `backend/tests/conftest.py:5` (`_no_real_pob2_engine`).

**How well it works**: exact numbers from the user's own PoB2, a few ms per compare once loaded. Failure is isolated in a worker process, and there is a clear error kind for the UI (`last_error_kind`, `:130-132`).

**Limits**
- Needs a local PoB2 install with `lua51.dll`. No install means no exact numbers, only the weapon-only fallback.
- Windows only (`find_pob2_install` returns None off win32, `:59-60`). Uses `ctypes.windll` and `os.add_dll_directory`.
- Depends on PoB2 internals (`Launch.lua`, `Modules/`). A PoB2 update can break it, and the code only notices at boot.
- Uses ctypes against the LuaJIT C API by hand. Fragile, hard to debug, and the 8.3 short-path hack (`worker.py:68-79`) handles non-ASCII user paths.
- Stub-based; some PoB2 UI-only code paths may not match the real app.

**Independent project should**: same idea (a PoB2 headless subprocess, JSON IPC, exact numbers, no write to the user's save). Better: pin a known PoB2 version and ship the calc modules or check the version at boot. Add a `version` op and a smoke test in CI with a fixture PoB2. Consider a LuaJIT binary you bundle, not the user's DLL, if licensing allows.

## 3. Item parser (Ctrl+C text)

- `backend/app/item_parser.py:116` `is_poe_item_text`, `:169` `looks_like_item_copy`, `:206` `parse_single_item` (`dps`, `defences`, `resistances`, `highlights`), `:455` `parse_poe2_items_with_text`, `:481` `parse_poe2_items`.
- Non-English items: `backend/app/item_translate.py` (`translate_item_offline` `:253`, `translate_item_to_english` `:315`, which calls the AI CLI as a last resort). Offline table: `item_text_table.py` (`:139` `ItemTextTable`, `:294` `load_table`), data in `backend/data/item_text_turkish.json`.
- Weapon bases: `backend/app/weapon_dps.py:46` `load_weapon_bases`, data `backend/data/weapon_bases.json`.
- Tests: `backend/tests/test_item_parser.py`, `test_item_translate.py`, `test_weapon_dps.py`.

**How well it works**: deterministic, offline, fast. Good test coverage, including Turkish text and advanced copies.

**Limits**: the parser is English/Turkish-tuned. Other locales go through the AI CLI, which is slow and unreliable (the translator checks the numbers match, `item_translate.py:109`). Mod text matching is regex/template based.

**Independent project should**: keep the deterministic parser. Generate the mod-text templates from the game data (PoB2 `ModCache`/`ModItem` or the GGG `stat_descriptions`) instead of hand-written tables. Use a data-driven locale table, not an AI call.

## 4. .build import (Build Planner) and PoB2 import

- `backend/app/build_guide.py`: `parse_guide` `:176` (handles `.build` and `.zip` of Mobalytics exports), `_parse_stage` `:122`, `_interval` `:76` (`level_interval` values), `suggest_stage` `:214` (picks stage by level), `guide_view` `:354`, `check_want` `:285` (text compare of wanted stats vs item lines), `_check_skills` `:338`, `_check_gem` `:328`, `_pob_gem_names` `:85` (names gems from PoB2 `Data/Gems.lua`).
- Routes: `main.py:404` GET `/api/build-guide`, `:412` POST, `:426` POST `/api/build-guide/stage`, `:437` DELETE. Stored in `sessions.db` table `build_guides` (`sessions.py:113-114`, `owner` + `guide_json`).
- Tests: `backend/tests/test_build_guide.py` (`:57` weapon sets and levels, `:75` stage order, `:147` endpoints).
- PoB2 import: `backend/app/pob_parser.py`: `decode_pob_xml` `:153` (base64 + zlib), `_resolve_raw_code` `:94` (pobb.in and URL), `parse_pob_xml` `:467` (reads `<PlayerStat>` and `<Config>`), `_parse_pob_item_block` `:205`, `find_local_pob2_builds` `:977`, `import_local_pob2_xml` `:1031`, `import_pob2_build` `:1106`. Icon enrichment from poe2wiki `:724`.
- `backend/app/pob_details.py:208` `build_details` (the full XML dump for the chat prompt).
- Mobalytics: `backend/app/mobalytics_parser.py:218` `parse_mobalytics_html`, `:347` `fetch_and_parse_mobalytics_build` (bot-challenge detection `:332`).

**What the guide provides**: `level_interval` per skill and per inventory slot (`build_guide.py:118-130`), one stage per interval, pick by level (`:214`). The `inventory_slots` `additional_text` is read in `_parse_stage` (`:122-150`, skimmed).

**How well it works**: stage selection by level exists and is tested. Text matching is loose (`_offers`, `:272`).

**Limits**
- Text-based matching of stats against items (`check_want`, `:285`): synonyms and "elemental" groupings are hand-coded (`:227`, `:274`).
- No passive-tree diff against a stage. Passive checks are not done per stage.
- No campaign/act resistance penalty model found (grep for `campaign`/`act` penalty returned only eval text).
- Stage order is by level only; no act-number mapping.

**Independent project should**: parse `.build` with a real schema (XML/JSON from the Planner). Model stages as `{act, level_range, passives, skills, slot_mods}`. For the diff, compare passive node IDs (set difference), gem sets, and per-slot mod lists, using PoB2's own stat parser for the mod text, not string matching.

## 5. Storage

- `backend/app/sessions.py:41` `SessionStore`, `:55-114` schema: `sessions` (id, title, env_key, loaded_build_json, character_memory, agy_* ids, timestamps), `messages` (role, content, sources_json, comparisons_json, statuses_json), `build_guides` (owner, guide_json). Migrations via `PRAGMA table_info` + `ALTER TABLE` (`:73-87`).
- Other stores: `backend/data/pob_builds/` (XML snapshots, from equip/undo), `backend/data/app_settings.json` (`app_settings.py:58`), `backend/data/overlay_prefs` via `overlay_state.py:51`, `backend/data/trade_price_state.json`, `backend/data/pob_gems.json`, `backend/data/update_pending.txt`.
- `loaded_build_json` holds the whole build as one JSON blob. No normalized tables for passives, gems or items.

**Limits**: one JSON blob per session makes diffs and history queries awkward. No schema version field. Settings and state are split across several JSON files.

**Independent project should**: use a versioned schema (SQLite or DuckDB) with normalized build, passive, gem and item tables, plus a `schema_version` table. One store for all state.

## 6. Prices

- No poe.ninja or poe2scout code found (only in `item_parser` tests as an ignored URL, and `evals/`).
- Trade search and live trade price exist: `backend/app/tools/trade.py:214` `load_trade_data`, `tools/trade_price.py` (`:186` `load`), `main.py` route `/api/open-trade-link` `:1695`. Live price check is opt-in and off by default (AGENTS.md). It uses the undocumented `api/trade2` endpoints and a rate-limit state file.
- Item upgrade trade link: `backend/app/item_upgrades.py:137` `trade_spec`.

**Limits**: no bulk economy prices (currency/uniques). Only per-item trade search, undocumented API, rate limits, and a ToS disclosure. Off by default.

**Independent project should**: use poe.ninja or poe2scout bulk endpoints (cached, one fetch per hour) for currency and uniques. Use the trade API only per item, opt-in, with the same disclosure. Keep the rare-item band as a separate, labelled estimate.

## 7. AI CLI dependency

- `backend/app/agent.py`: `run_cli_oneshot` `:2731`, streaming per provider (`:1365`, `:1502`, `:1651`, `:1812`, `:1973`, `:2152`, `:2290`, `:2381`, `:2531`). Subprocesses for `agy`, `codex`, `claude`, `opencode`, `cursor`, `copilot`, `qwen`, `amp`, `goose`. `_kill_cli` `:1319`. Model lists from `cli_models.py:81`.
- Used for chat, non-English item translation, and the guide answers.

**Limits**: the chat depends on a local AI CLI being installed and logged in (setup friction). Quota and fallback logic (`tests/test_cli_fallback.py`). Deterministic tools still work without it, but the chat does not.

**Independent project should**: make the AI optional. Keep deterministic answers as the default and call an LLM only for free-text questions, through one provider API, not nine CLIs.

## 8. Browser UI

- Next.js static export (`frontend/out`) served by FastAPI (`main.py` static mount). Overlay UI `frontend/src/components/OverlayHUD.tsx` at `/overlay`, page `frontend/src/app/overlay/page.tsx`. Panels: `EquipmentPaperdoll.tsx`, `SkillsGrid.tsx`, `PassiveTreeCanvas.tsx`, `ItemAdvicePopover.tsx`, `ComparisonCard.tsx`.
- Overlay gets state from SSE `GET /api/overlay/events` (`main.py:1769`).

**Limits**: two processes (backend + desktop overlay) plus the Next build step. The frontend must be rebuilt after edits (CLAUDE.md). Setup is heavy.

**Independent project should**: one process, one UI (Tauri or Electron with the overlay as a window), no separate static build step in dev.

## 9. HTTP API (main.py)

GET: `/api/health` 255, `/api/models` 277, `/api/passive-tree/layout` 283, `/api/build-guide` 404, `/api/sessions` 443, `/api/sessions/{id}` 459, `/api/pob/local-builds` 490, `/api/overlay/state` 818, `/api/overlay/events` 1769, `/api/update/status` 1797, `/overlay` 1814.
POST: `/api/parse-item` 339, `/api/item-ratings` 372, `/api/item-upgrade` 380, `/api/build-guide` 412, `/api/build-guide/stage` 426, `/api/sessions` 448, `/api/pob/sync-local` 521, `/api/pob/import` 572, `/api/mobalytics/parse` 596, `/api/chat` 696, `/api/chat/stop/{turn_id}` 764, `/api/overlay/compare-item` 1023, `/api/overlay/equip-item` 1520, `/api/overlay/undo-local-changes` 1529, `/api/overlay/equip-last-compared` 1603, `/api/overlay/clear-comparison` 1637, `/api/overlay/config` 1643, `/api/overlay/command` 1657, `/api/open-trade-link` 1695, `/api/overlay/launch` 1708, `/api/update` 1802.
PUT/DELETE: `/api/settings` (`app_settings.py:178`), DELETE `/api/build-guide` 437, DELETE `/api/sessions/{id}` 482.
Mutating routes use `_same_site_request` (CSRF-style guard).

## 10. MCP tools (backend/mcp_server.py)

`poe2_tree_search` 173, `poe2_tree_path` 249, `poe2_tree_nearby` 301, `poe2_wiki_search` 358, `poe2_wiki_page` 393, `poe2_query_items` 421, `poe2_query_skills` 483, `poe2_parse_items` 531, `poe2_import_pob` 560, `poe2_list_local_pob_builds` 587, `poe2_import_local_pob` 605, `poe2_parse_mobalytics` 634, plus trade tools built by `_trade_tool` (`:727`, `_run_trade_link` `:807`, `_run_trade_price` `:811`). `main` at `:821`. About 14 tools per AGENTS.md. `_reports_errors` (`:95`) wraps every tool.

## 11. Tests

- `backend/pytest.ini`, `backend/tests/` (about 45 modules). Engine mocked in `conftest.py:5`. Overlay logic tested without Win32 (`test_overlay*.py`). Parser tests use text fixtures inline. `test_build_guide.py` builds `.build` and `.zip` in memory (`:17-29`).
- Gap: no fixture `.build` from the real Planner in the repo (not confirmed).

## 12. Client.txt (existing)

- `backend/app/client_log.py` already exists: `detect_client_txt_path` `:69` (Steam library VDF, drive guesses, `POE2_CLIENT_TXT` env; D: drive path is included at `:93`, so your install path is found), `parse_client_log_line` `:127` (zone, `[LOADING SCREEN]`, level-up, `Generating level N area "id"`), `ClientLogWatcher.poll` `:267` (incremental tail, 256 KB initial, complete lines only), `_apply_event` `:226`.
- Not wired to the build: no `.build` or Config.ini (`poe2_production_Config.ini`) reading found. Not checked: whether `overlay_app` displays it.
- Limit: a level is only the level-up line; deaths are not parsed; no act field.

## Ideas to improve on

1. Clipboard: use `AddClipboardFormatListener` events, not a 250 ms poll.
2. PoB2 calc: version-check PoB2 at boot and fail with a clear message; ship a test fixture PoB2 so CI runs without the user's install.
3. Item parsing: generate mod templates from game data, not hand-written text rules; drop the AI call for locale translation.
4. .build: parse the real schema; model stages with act and level range; diff passive node sets, gem sets and per-slot mods exactly.
5. Storage: normalized, versioned schema instead of one JSON blob per session; one store for all state.
6. Prices: bulk poe.ninja/poe2scout for currency and uniques, cached; trade API per item only, opt-in, with disclosure.
7. Client.txt: add death (`You have been slain`-type lines, verify on real log) and act (zone name to act map) events; use the Config.ini `active_builds` to map character to `.build`.
8. AI: optional, one provider API, deterministic answers first.
9. Platform: keep Windows-first but isolate the Win32 code behind an interface so macOS/Linux can be added.
10. UI: one process and one frontend build step.

## Unknowns
- Not read in full: `pob_parser.py` (beyond the listed functions), `build_guide.py:122-150` `inventory_slots` handling, `overlay_app.py` compare handling after `:1015`, `main.py:1023` body, `agent.py` internals.
- Not verified: whether PoB2 exposes a version string to check at boot; exact Client.txt death line format (check a real log at `<SteamLibrary>/steamapps/common/Path of Exile 2/logs/Client.txt`).
- Not found: any poe.ninja/poe2scout client, any resistance campaign penalty model, any Config.ini reader, any `.build` passive diff.
- Prices from poe.ninja/poe2scout: API shape and terms not checked (no web lookup done).
