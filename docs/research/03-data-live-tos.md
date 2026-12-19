# poe-coach: live data and ToS limits (research, 2026-12-19)

Safety rule applied: no memory reading, packet sniffing, private APIs, Cloudflare bypass or UA spoofing. Anything below that touches those is marked RED and excluded.

## 1. GGG official API (the only sanctioned character source)
Source: https://www.pathofexile.com/developer/docs (and /reference, /authorization, fetched today).
- **Registration is closed:** "We are currently unable to process new applications." A new poe-coach cannot get a client_id today. Re-check the page at build time. Fallback: a user who already owns a registered app (not realistic).
- **Public client (desktop) is the supported shape:** executables are "not encouraged, but permitted" and "must use a public OAuth client". Public clients must use Authorization Code + PKCE with a local redirect such as `http://127.0.0.1:8080/callback`. They cannot use `service:*` scopes. Access tokens last 10 h and refresh tokens 7 days, so the user must re-consent about weekly. Rate limits are **shared with all other public clients**. The user sees an "authenticity unverifiable" warning.
- **Character endpoints:** `GET /character/poe2` lists characters. `GET /character/poe2/<name>` returns equipment, inventory and passives. Scope: `account:characters`. `GET /profile` (scope `account:profile`) gives the account name. The docs note "limited APIs that return PoE2 game information", so test the response shape before building on it.
- **Rate limits:** read the `X-Rate-Limit-*` headers and `Retry-After`. Repeated 4xx responses (401/403/429) get the app restricted, and access can be revoked "without notice".
- **Required conditions:** a User-Agent of the form `OAuth {clientId}/{ver} (contact: …)` (honest, not spoofed). Credentials must not be embedded in a binary. Include the notice "This product isn't affiliated with or endorsed by Grinding Gear Games in any way."
- **Verdict:** best live source, but blocked on registration. Design the pipeline so it works without it and slots in later.
- **Currency Exchange (public, no auth):** `GET https://web.poecdn.com/api/currency-exchange/poe2[/<hour_ts>]`. It gives hourly digests of volume and ratios per pair. It is **purely historical, with no current-hour data**, so expect 1–2 h of lag. If `next_change_id` equals the one you sent, wait for the next hour boundary.

## 2. Local files (read-only, user's own machine)
Checked on this PC:
- **Install:** Steam library is at `<SteamLibrary>\steamapps\common\Path of Exile 2\` (not necessarily the default Steam folder). Detect it by parsing `<Steam>\steamapps\libraryfolders.vdf` (default `C:\Program Files (x86)\Steam`) and looking for `appmanifest_2694490.acf` in each library. For a standalone install, try `C:\Program Files (x86)\Grinding Gear Games\Path of Exile 2\logs`. Fallback: the running `PathOfExileSteam.exe` path, as poe2overlay does (https://github.com/maluramichael/poe2overlay).
- **Config:** `Documents\My Games\Path of Exile 2\poe2_production_Config.ini` has `account_name=` **empty**, so the account name is not available locally. It does hold `active_builds=[{"character":"Jane_Lich","path":"file:…BuildPlanner/….build"},…]`. That maps each character to its build file, a no-input link between character and guide.
- **Client.txt events seen** (2.7 MB file, counts over the whole file):
  - `[INFO] : <Name> (<Class>) is now level N`: 118 lines, level-ups. The log shows the class, and the Witch → Lich change shows the ascendancy.
  - `: <Name> has been slain.`: 57 lines, deaths. Other players' deaths in the area also appear.
  - `Generating level N area "G3_14" with seed …`: 555 lines. This gives area level and area id. It is the zone-change signal.
  - `[SCENE] Set Source [Zone name]`: zone names.
  - `Successfully allocated passive skill id: strength12, name: Attribute`: 154 lines. Only some passive allocations are logged, and the skill-point grant lines (`You have received N Passive Skill Points`, `…Weapon Set Passive Skill Points`) are also logged. It is not a full tree.
  - `[BuildPlanner] Successfully loaded build 'file:…/X.build'`: the active build file name.
  - `@From` and `@To` whispers (rare), guild join, `[ETrade]` requests, `Failed to apply item…`, `[WINDOW] Lost/Gained focus`, `Connecting to instance server …`.
  - **Not seen:** item names, gear, DPS, gold, or the account name.
  - Language: the patterns match English only (https://github.com/triinkaz/speedkalandra).
  - Active character = the last `is now level` or `has been slain` name that is not a party member. A name that appears on `Jane_Lich (Lich)` level-ups and as the owner of deaths is reliable. Cross-check against `active_builds`.
- **Build Planner `.build`** (https://www.pathofexile.com/developer/docs/game). Local file `ENDGAME (LOW LIFE) - [1.0] ED Contagion.build` has these top-level keys: `name, author, link, ascendancy` (`Witch3`), `passives` (175 entries, each an id like `witch_sorceress_notable1` or `cast_speed10`, optionally with `level_interval`, `weapon_set`, `additional_text`), `skills` (gem id `Metadata/Items/Gems/SkillGemEssenceDrain`, `level_interval [6,100]`, `support_skills[]` with ids), and `inventory_slots`. Each slot has `inventory_id` (`Weapon1`…), `level_interval`, optional `unique_name`, and `additional_text` holding a **free-text mod priority list** ("1. 28% increased Cast Speed 2. 55% increased Spell Damage…"). The text is markup (`<red>{…}`), so the mod priorities need text parsing. Editing and creating builds in-game is unsupported; the game file-watches the folder.
- **Important:** reading these files is a read-only log/config use, which falls under the overlay rules below (user must know what is read).

## 3. GGG third-party policy (official statements)
From the developer docs home page:
- **Allowed with conditions:** executables that run independently of the game. "While not encouraged, these are permitted."
- **Banned:** apps that "interact with the game or game files". This is Terms of Use 7b/7c/7i and means "immediate account termination". That covers memory reading, injection and packet capture.
- **Overlay rule:** apps using screen, clipboard or **game log** data may only read it "as long as the user is aware", and screen or clipboard reads may be done "only once per manual key press".
- **Macros:** must be invoked manually, with one set function and one game action each. Timers, reacting to file changes or reading the screen are not allowed.
- **Endpoints:** only documented endpoints; reverse-engineering others is ToS 7i.
- **Support's view** (forum, Jan 2024; https://www.pathofexile.com/forum/view-thread/3474232): one server-side action per button press, no automation on timers, and the website counts. GGG won't certify specific tools. ToS 7c bans bots against the Website and Services.
- **Interpretation (my reading, not an official clearance):** a passive Client.txt tailer that only displays the data to the user is the same pattern as Exile Exchange/poe2overlay and is widely used. GGG does not explicitly bless "reacting to log changes" for the display, and its macro wording prohibits triggering **actions** from file changes. So never send keystrokes or chat commands from log events. Make the app visibly tell the user it reads Client.txt (first-run consent text).

## 4. Price data
| Source | Access | Notes |
|---|---|---|
| GGG Currency Exchange CDN | public, documented | hourly, historical only; lag about 1–2 h |
| poe.ninja `/poe2/api/economy/exchange/current/overview?league=&type=` | documented as the supported public surface (https://poe.ninja/docs/api) | HTTP cache about 5 min, ETag; docs say not stable, heavy use gets blocked, and desktop apps "should proxy through their own backend". Third-party notes (not official) say about 12 req/5 min. Their builds/character/PoB/auth endpoints are **internal and not for third parties**, so `poe.ninja/poe2/api/profile/characters/...` is RED. |
| poe2scout (`https://api.poe2scout.com/swagger`, `poe2scout.com/api/openapi.json`) | public OpenAPI | currency and uniques, history. I found no published usage policy; ask the owner or keep requests light. |
| Official trade2 (`/api/trade2/search`, `/fetch`) | **undocumented**, behind Cloudflare, usually needs POESESSID | Not in GGG's API reference, so ToS 7i risk. Tools like Awakened PoE Trade use it, and GGG won't confirm. POESESSID is a login cookie: do not ask users for it. Sending it is the opposite of near-zero setup and raises account-risk. Fewer than 1 search per manual user click, honouring `X-Rate-Limit-*`, is the only defensible use. |

Rares can only be priced from trade2; aggregators don't price them.

## 5. Auto-detection (no user input)
1. Install path: Steam `libraryfolders.vdf` plus `appmanifest_2694490.acf`, then standalone default, then running process path.
2. Documents folder: `Documents\My Games\Path of Exile 2` (also via the shell known-folder, since OneDrive can move it).
3. Active character: tail Client.txt for `X (Class) is now level N` / `X has been slain`, and match against `active_builds` in the ini.
4. Active build: `[BuildPlanner] Successfully loaded build` line, or the `active_builds` entry, then parse that `.build`.
5. Account name: **not local.** Only from OAuth `/profile` (when available) or one optional prompt.
6. PoB2 code: not generatable from logs. From OAuth, `GET /character/poe2/<name>` (equipment and passives) could be turned into an import (items to PoB text, passive node hashes), but only if registration reopens. Until then, accept a pasted PoB code or share link.

## 6. Live-uptime tiers
- **Live (seconds):** Client.txt events (level, zone, area level, death, active build). This is the only truly live feed.
- **Near-live (about 5 min to 1 h):** poe.ninja exchange prices (5 min cache), poe2scout, GGG Currency Exchange (hourly, lagged).
- **Per-refresh, with OAuth if ever registered:** character equipment and passives. Refresh on a button press or when a zone event fires, within rate limits.
- **On-paste / manual:** gear and DPS (PoB2 code or item text copy via user's Ctrl+C), build guide (`.build` auto-read, link manual), trade valuation of a single item (user hotkey, one search).

## 7. Recommended pipeline (setup cost vs freshness)
1. **Client.txt tailer + ini + `.build` reader:** zero setup, truly live. Reads only the user's own files, with a consent line.
2. **Prices:** poe.ninja exchange overview (5 min) with a poe2scout fallback and the GGG CDN as a third source. All GETs, ETag-conditional, with a descriptive User-Agent (not spoofed). Cache them in SQLite.
3. **Gear and DPS:** PoB2 code paste (the user's own export), parsed locally. Offers a DPS estimate with no ToS exposure.
4. **GGG OAuth public client (PKCE):** one browser click, then automatic character and equipment snapshots. Blocked by closed registration; keep it behind an adapter.
5. **trade2 single-item lookup:** optional, off by default, one search per user click, and no cookie asked from the user.

## 8. ToS risk table
| Item | Rating |
|---|---|
| OAuth public client, documented endpoints, honest UA | GREEN (but unavailable until registration reopens) |
| GGG Currency Exchange CDN | GREEN |
| poe.ninja documented economy endpoints (cache respected, proxied) | GREEN/AMBER (allowed but "incidental", may block heavy use) |
| poe2scout API | AMBER (no usage policy found) |
| Reading Client.txt / ini / `.build` passively, shown to the user | AMBER (the overlay rule needs user awareness; common practice) |
| Sending keys/chat from log events or on timers | RED (macro rules) |
| trade2 API with a per-click search | AMBER (undocumented, ToS 7i) |
| trade2 automated polling, or asking for POESESSID | RED |
| poe.ninja character/builds/profile endpoints, Cloudflare-gated | RED (internal; avoid) |
| Memory reading, packet sniffing, injection | RED (immediate termination, and banned by the user's rule) |
