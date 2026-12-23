# ADR 0001: Managed Path of Building PoE2 engine and Lua runtime

Status: accepted (spike 0.2, 2026-12-19). Spike code: `spike_engine.py` in the scratch folder (not shipped).

## Context

poe-coach needs exact Full DPS / EHP / resist numbers and the delta for an item swap. The app must run its own pinned copy of Path of Building Community for PoE2 (PoB2, MIT) headless. It must not run, read or depend on the user's installed PoB2 (the user's is 0.26.0, used only as a version reference).

## Options

| | (a) ctypes on PoB's own `lua51.dll` | (b) pinned LuaJIT exe |
|---|---|---|
| What it is | The release ships `lua51.dll`, a 64-bit LuaJIT 2.1 (`luaJIT_version_2_1_1784580905`) that exports the full C API (345 exports incl. `luaL_newstate`, `lua_pcall`). Python loads it with `ctypes` and runs PoB in-process inside a worker. | A separate `luajit.exe`, run as a subprocess, with stdin/stdout JSON lines straight to a Lua script. |
| Extra download | None. Same asset, same SHA-256. | LuaJIT publishes **source only**; there is no official Windows binary. We would build it (MSVC) or trust a third-party build. Not done. |
| Native modules | `lua-utf8.dll` (required at `Common.lua:30`) links against `lua51.dll`, so it works as is. | The same DLL imports `lua51.dll` by name, so (b) would still need a `lua51.dll` next to it. (b) saves nothing. |
| Version drift | The runtime is the exact one PoB2 was tested with. | Our LuaJIT could differ from PoB's build flags. |
| Risk | Hand-written ctypes against the C API. Small (about 8 functions) and proven by the spike. A Lua crash kills the worker process, which the manager restarts. | Cleaner process, but a new binary to pin, scan and sign. |

## Decision

**(a)**: ctypes on the `lua51.dll` shipped in the pinned PoB2 release, inside a persistent worker subprocess. No extra runtime download, no LuaJIT binary to build or trust. Option (b) is rejected for now; revisit only if ctypes proves flaky.

LuaJIT's own licence (MIT) is already in PoB's `LICENSE.md`, so it needs a NOTICE line but no second pin.

## Pin

- Release: `v0.26.0` (latest stable at 2026-12-19, published 2026-12-14, not a prerelease; commit `3d6df1a6600976d50131baa5698e606f31e51db5`). 0.26.0 is also the user's installed version.
- Asset: `PathOfBuildingCommunity-PoE2-Portable.zip`
- URL: `https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/releases/download/v0.26.0/PathOfBuildingCommunity-PoE2-Portable.zip`
- Size: 421,640,197 bytes (402 MiB)
- SHA-256: `4dfb354faa4be433d7de7b48478b406c591117d24daab57d10a6db9d0ff96358` (computed locally; equals the GitHub API `digest`)
- Contents: about 2,000 files, 475 MB extracted. About 360 MB of that is `TreeData/0_1`..`0_5` (old passive tree versions).

### The release is missing two files the headless path needs

The release does not contain `HeadlessWrapper.lua` or `_SimpleGraphic.def.lua`; both live only in the git source tree (`src/`). Without `_SimpleGraphic.def.lua` the SimpleGraphic API is not defined (the real one is in the GUI `SimpleGraphic.dll`, which we do not load). Pin them from the same tag:

- `https://raw.githubusercontent.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/v0.26.0/src/_SimpleGraphic.def.lua`, SHA-256 `2466cf30b4ebd7633a499374aacba812dc8093c679c6158e47fa8e023e5957fe` (553 lines, MIT)
- `HeadlessWrapper.lua` (same tag, SHA-256 `c23402983ee99e683108f3da7182a67837fd76bf3594ae5cb91906ce691e16ad`) is **not used**. Its stubs return `""` for `GetScriptPath/GetRuntimePath/GetUserPath` and `0` for `GetTime`. We write our own `headless.lua` (as the spike's `BOOT` does).

For the pin, the engine manager should store the def file in the repo (it is 553 lines, MIT, small) and check its hash, rather than fetch it from raw.githubusercontent at run time.

## Files needed (minimal set, verified by running the spike on it)

Path: `engine/<version>/` (the tree below). 92 MB on disk with PoB's art, 39 MB without it (see below).

| Path | Why |
|---|---|
| `Launch.lua`, `manifest.xml`, `GameVersions.lua`, `UpdateCheck.lua`, `LICENSE.md` | `Launch.lua` reads the manifest for the version. `UpdateCheck.lua` is read at `Launch.lua:357` and crashes if absent; it does nothing because `LaunchSubScript` is a no-op in headless mode. |
| `Modules/`, `Classes/`, `Data/` (54 MB), `lua/` (dkjson, xml, base64, sha1, sha2) | The calc engine and its data |
| `TreeData/1_0`, `TreeData/legion` (27 MB) | The current passive tree. Loaded for this XML. |
| `lua51.dll`, `lua-utf8.dll` | Runtime and the one native module PoB requires |
| `_SimpleGraphic.def.lua` | From source at the tag, see above |

Not needed: all other DLLs (SimpleGraphic, libcurl, lcurl, GLFW, ANGLE, MSVC runtimes...), `Path of Building-PoE2.exe`, `Update.exe`, `Assets/`, `SimpleGraphic/` fonts, `TreeData/0_1..0_5`. Removing `lua-utf8.dll` fails with `module 'lua-utf8' not found`. The `lcurl.safe` require is stubbed out by our wrapper.

Caveat: `TreeData/0_1..0_5` hold older tree versions. A build XML whose `treeVersion` is old would need them. Jane_Lich's build loaded fine on `1_0`. Step 2.2 must catch a missing-tree error and report it, not crash. The lowest-risk option is to keep the full extract when disk is not a concern (475 MB), and use the minimal set when it is. The ADR picks **minimal**; the manager should extract with an allow-list.

The release is one portable zip of 402 MiB (no smaller asset exists). Until 2026-12-23 the manager downloaded all of it and extracted the allow-list.

### Only the needed parts are downloaded (2026-12-23)

- **5.3 MiB (5,598,106 bytes) in 8 requests**, 1,277 files, 39 MB on disk. `engine/engine_files.json` lists each file's place in the zip and its SHA-256; `scripts/gen_engine_files.py` writes it. **Run the script after every pin change**, with `--check` on a folder unpacked from the verified zip: a partial download can't prove the zip's own hash.
- **PoB's art is left out** (113 `.png`, `.jpg`, `.webp` and `.dds.zst` files, 53 of the 58 MB the folders above compress to). `PassiveTree.lua:LoadImage` opens a tree image only to see if it exists and carries on without it. Everything else goes through `NewImageHandle`, which is a stub in `_SimpleGraphic.def.lua` that reads no file and reports 1 x 1. All `pob` tests pass without the art. Check this again when the pin changes.
- Each file is checked before the staging folder is activated. A damaged range is fetched once more.
- If the server ignores Range, or a range is damaged twice, the install stops and says so. The button and message then show 402 MiB, and only a second press downloads the whole zip (checked as before). The app never switches by itself, because the player agreed to the small size. A restart goes back to the small download.
- If `engine_files.json` is for another tag or zip hash than `pin.toml`, it is not used: the size shown and the download are the whole zip's.
- Engines installed from the whole zip stay valid; nothing is downloaded again.

## Licences (for NOTICE)

From the release's `LICENSE.md` and the repo:
- Path of Building Community / PoB2: MIT (Copyright (c) 2016 David Gowor and contributors)
- LuaJIT 2.1 (in `lua51.dll`): MIT (Mike Pall), includes Lua 5.1 (MIT) and dlmalloc (public domain/CC0 style)
- lua-utf8: MIT (starwing)
- dkjson, sha1, sha2, xml.lua: MIT or similar permissive (see `LICENSE.md`)
- **base64.lua: LGPL 2.0 text** is in `LICENSE.md` under `base64.lua:`. It is a Lua source file that stays unmodified inside PoB's own folder; we download it from GitHub on the user's machine and do not redistribute it, so we do not relink or bundle it. Keep `LICENSE.md` next to the engine and name it in NOTICE. If we ever bundled the engine in an installer, re-check this.
- Not loaded by us but present in the zip, so listed in `LICENSE.md`: libcurl, Lua-cURL, luasocket, fmtlib, re2, abseil, ANGLE, stb, libjpeg-turbo, GIFLIB, libsodium, Bitstream Vera and Liberation fonts, Khronos headers. The minimal set contains none of them.

## SmartScreen / antivirus

- Checked with `Get-AuthenticodeSignature`: `lua51.dll`, `lua-utf8.dll` and `Path of Building-PoE2.exe` are **all unsigned**. No publisher reputation exists.
- Our minimal set has **no exe**, only two DLLs loaded in-process by our own Python worker. SmartScreen warns on downloaded executables and installers carrying the Mark of the Web. Python's `urllib` does not write a Zone.Identifier stream, so extracted DLLs have no MOTW and SmartScreen does not prompt. (Observed here with curl: no prompt; not tested on a clean VM with Defender cloud protection.)
- Residual risk: Defender heuristics could flag an unsigned JIT-compiling DLL, or flag the 400 MB download. The same engine is what every PoB2 user runs, so detections are unlikely, but this is **untested on a clean machine**. Step 2.1 must handle a quarantined or deleted file as a "files missing" failure (re-download offer) and the app falls back to rough verdicts. The Phase 6 VM checklist should cover it.
- Do not unpack `Path of Building-PoE2.exe` or `Update.exe`: not needed, and they are the likelier AV targets.

## Measured results (spike, Windows 11, Python 3.11.3 64-bit, minimal set, real output)

Command: `py -3.11 spike_engine.py --pob min` (the PoB engine prints `minionTypes: N` noise to stdout; those lines are removed here).

```
Loading main script...
Unicode support detected
Loading passive tree data for version '1_0'...
Loading passive tree assets...
Processing tree...
Startup time: 2351 ms
version: {'jit': 'LuaJIT 2.1.1784580905', 'pob': '0.26.0'}
cold: boot 2.37s, +load build 0.68s, total 3.05s
stat                   GUI    headless    diff%
Life              585.0000    585.0000   0.000%
EnergyShield      704.0000    704.0000   0.000%
TotalDPS          665.9169    665.9169   0.000%
CombinedDPS       665.9169    665.9169   0.000%
TotalEHP         1112.6207   1112.6207   0.000%
Mana              507.0000    507.0000   0.000%
Spirit            100.0000    100.0000   0.000%
FullDPS: GUI 0.0 headless 0 (GUI XML saved 0 = Full DPS not enabled)
worst diff (Life/ES/TotalDPS/CombinedDPS): 0.000%  -> PASS (<=1%)
swap Ring 1: first 10 ms, warm median 6 ms, max 11 ms (n=19)
  Life 585->659  ES 704->774  CombinedDPS 665.9->665.9  EHP 1113->1268
swap Ring 2: first 6 ms, warm median 4 ms, max 5 ms (n=19)
  Life 585->659  ES 704->774  CombinedDPS 665.9->665.9  EHP 1113->1391
```

| Target | Result |
|---|---|
| Life / ES / main skill DPS within 1% of the GUI numbers | 0.000% on all (Life 585, ES 704, TotalDPS = CombinedDPS 665.917, EHP 1112.62, exact) |
| Warm item swap < 300 ms | 4-6 ms median (first swap 6-29 ms; across 4 runs the worst single swap was 29 ms) |
| Cold start | 2.0-2.4 s boot + 0.7-0.8 s build load = 2.7-3.1 s (three runs) |

Notes on the numbers:
- "Full DPS" in the XML is 0 because the GUI had the Full DPS option off; the main skill number is `CombinedDPS` (= TotalDPS here). Real Full DPS is untested. `calcFunc(override, true)` is the PoB hook for it (`ItemsTab.lua:116`); step 2.2 must test it on a build with Full DPS enabled.
- The swap uses a made-up Ruby Ring (+70 life, +25 ES, +30 Int, +38% fire res) in slot `Ring 1` and `Ring 2`. Only one build (low level, a single spell) was tested; the accuracy claim covers that build only.
- CombinedDPS did not change when the ring was swapped. This is plausible (the ring has no damage mods) but it was not compared against the GUI for the swap result. Step 2.2 should check one swap in the GUI.
- The user's Jane_Lich build XML had mostly magic items and a level-40 character. The user's real PoB2 install was never loaded or modified. User data went to `spike/user/Path of Building (PoE2)/`, never the user's own PoB2 folder.

## IPC design recommendation

- One persistent worker subprocess per engine version: `python -m poecoach.calc.worker`, JSON lines (one request, one response per line, UTF-8). Ops: `version`, `load(xml)`, `stats`, `eval_item(slot, text)` (and later a `full_dps` flag). Every response is `{ok, res}` or `{ok:false, err}`; errors are caught by `pcall` in Lua so a bad item does not kill the worker.
- **Protect stdout.** PoB prints debug text (`minionTypes: N`, "Loading passive tree...") through the C stdout. In the worker, `os.dup` the real stdout to a private handle for IPC, then `os.dup2` stderr onto fd 1 before loading Lua. Otherwise the JSON stream is corrupted. (The spike used in-process calls, so it did not hit this.)
- The Python side calls `luaL_loadbuffer` and `lua_pcall` on a global `__rpc(json)` function. About 8 ctypes functions are enough; no `lua_State` beyond the one.
- Cache `GetMiscCalculator()` per `load` (done in the spike; the first swap pays for it). Reload (`SetMode("BUILD")`) on a new snapshot.
- Timeouts: 60 s boot, 10 s per op. Kill and restart with backoff (the idea from Path of Assistant, `pob_engine/__init__.py:30-45`) on timeout or crash.
- Set `GetUserPath` to our own folder (`%LOCALAPPDATA%/poe-coach/engine-user/`) so PoB never writes to the user's PoB2 `Settings.xml`. Set `GetScriptPath != GetRuntimePath`, or PoB uses the script path as user path (`Main.lua:82`).

## Known failure modes

1. Missing `_SimpleGraphic.def.lua` or `UpdateCheck.lua` (they are outside the "obvious" file set); missing `lua-utf8.dll`.
2. `arg` global is nil (`Main.lua:64`); define `arg = {}`.
3. `package.path` must include `lua/?/init.lua` for `sha1`.
4. Wrong cwd: PoB loads `Data/`, `Modules/` relative to cwd. The worker must `chdir` into the engine folder, and the engine path must not need non-ASCII handling (untested; the worker's `os.add_dll_directory` + a short path are the Path of Assistant fix).
5. `new("Item", text)` raises "Extra argument"; the API is `new("Item"):Item(text)`. PoB internals change between releases, so the smoke test at start (Life within 1% on a fixture build) is the guard.
6. Item text with an unknown base gives `item.base == nil`; we turn that into an error, not a zero delta.
7. 64-bit Python only (the DLL is x86-64).
8. Old build XMLs may need `TreeData/0_x` (see above).
9. Antivirus quarantine of the DLLs (see above).

## What steps 2.1 and 2.2 should do

**2.1 (engine manager):**
- Read `pin.toml` (draft in `0001-pin.draft.toml`). Download the zip to a temp dir, verify SHA-256 and size before touching `engine/`, extract only the allow-list above, add `_SimpleGraphic.def.lua` from the repo (hash-checked), write to `engine/<version>/`, then atomically switch the active version.
- Delete the zip after extraction. Show the download size before it starts (since 2026-12-23: only the needed parts, see above).
- Keep `LICENSE.md`.
- After extraction, check that `lua51.dll`, `lua-utf8.dll`, `Launch.lua` and `Data/` exist; a missing file means "re-download" and the heuristic mode continues.

**2.2 (worker):**
- Write our own `headless.lua` (not copied from Path of Assistant; the spike's `BOOT` is a starting point) and `worker.py` with the stdout protection above.
- Smoke test on the fixture XML (`tests/fixtures/pob/jane_lich.xml`): Life 585, ES 704, CombinedDPS 665.917 within 1%. Mark with `-m pob`.
- Test `calcFunc(..., true)` for Full DPS, a two-handed weapon swap, and rings in both slots.
- Fallback "Rough" badge and reason on any failure.
