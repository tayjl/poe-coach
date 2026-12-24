# poe-coach

poe-coach is a free Windows app for Path of Exile 2. Copy an item in the game and it tells you
whether it is better or worse for your character. It follows your build guide with you, in an
overlay over the game. The numbers come from Path of Building Community (PoE2), not from guesses.

**Status:** in development. There is a first [test version](https://github.com/tayjl/poe-coach/releases)
for a few testers; read [Trying poe-coach](docs/testers.md) first. To run it from the source, see
[Development](#development).

## What it does

- **Better or worse?** Press Ctrl+C on an item. A small card compares it with what you wear, in your
  build: damage, survival, resistances, requirements, and what would stop working. When it can't
  know, it says "Can't tell" and why.
- **Your guide in the game.** Press Ctrl+G (or F6 if that is taken) for a panel with the next gear,
  gems and passives of your guide's current stage.
- **Your character.** Worn gear, skills, passive tree, quest rewards and what to fix first.
- **Loot.** Every item you checked, with its answer, a price where one is known, and a search on the
  trade site in your browser.
- **Ask (optional).** Questions answered by an AI you already use. It explains the app's numbers; it
  never makes them. The app works the same without it.

## First steps

1. Set the game to Windowed Fullscreen and start the app. It asks who you are playing and which
   guide you follow (a guide's zip or `.build` file, or a Path of Building code). Meanwhile it
   downloads its calculator, once, about 5 MB.
2. Copy the gear you wear with Ctrl+C in the game; the overlay shows what is left. Then tick your
   gems. Or paste a Path of Building code, which has all of it.
3. Play. Copy an item with Ctrl+C to check it.

## Safety

poe-coach never interacts with the game client. It does not read game memory, capture
packets, inject code, or send keys or mouse input. Its only inputs are:

- the clipboard, after you copy something yourself while PoE2 is focused
- `Client.txt` and the PoE2 `Config.ini`
- BuildPlanner `.build` files
- PoB codes and XML
- public price APIs, called with an honest User-Agent and their rate limits followed

It goes online only to download the engine during setup or from Settings, to fetch public price lists (you can
turn that off in Settings), and to send a question to the AI you set up, if you did. Your items and
characters are not sent with the price requests. Everything else stays on your PC. When an answer
looks wrong, "Wrong?" on the Loot page saves a file with the item, gear, gems and passives, without
names. The app never sends it; you do, if you want to.

## Command line

The CLI works with the app closed: it reads `Client.txt`, the PoE2 `Config.ini` and your
BuildPlanner folder itself and shares the app's SQLite database (WAL). `--json` prints one
JSON object with `"schema": "poecoach/N"`, N being the version (keys are stable; new keys may
be added).

```
poecoach status [--json]            # character, level, zone, guide stage
poecoach item [--json] [FILE|-]     # judge item text from FILE, stdin (-) or the clipboard
poecoach guide next [--json]        # current/next guide stage and what to look for
poecoach gear [--json]              # what the character is wearing
poecoach stats [--json]             # the build's numbers from Path of Building
poecoach steps [--json]             # what to fix next: gaps, then gems and passives
poecoach mcp                        # the same commands for AI apps, over MCP (stdio)
```

`poecoach mcp` needs the optional `mcp` package (`uv sync --extra mcp`). How to connect OpenCode,
Claude Desktop and Claude Code, and the agent skill: [docs/opencode.md](docs/opencode.md).

Every command also takes `--db`, `--client-log`, `--config-ini` and `--buildplanner`
(default: auto-detect). Exit codes: `0` ok, `1` no data (no character yet, no guide, no build, or
an item that gets no verdict; the JSON still prints), `2` usage error (bad arguments,
unreadable file, no item text, `mcp` not installed), `3` database busy (locked by the app; try again),
`4` backup before an update failed (nothing changed), `5` database could not be opened. The clipboard is read through PySide6 when no FILE is given.

`character` is the character you chose in the app (a saved character and build pair), not the
last one in the log. It is `null` until you choose one; `status` then exits `1`. The CLI cannot
switch pairs.

`status --json` (a LiveState plus `log_found`; `class`, `level`, `act`, `zone` and
`stage_label` are `null` when unknown):

```json
{"act": 1, "character": "TestLich", "class": "Lich", "deaths_session": 0,
 "engine": {"schema": "poecoach/N", "status": "off", "version": null}, "level": 21,
 "log_found": true, "schema": "poecoach/N", "snapshot_age_s": null, "stage_id": 1,
 "stage_label": "ACT 1", "zone": "Shoreline Hideout"}
```

`item --json`: `status` is one of `verdict`, `worn`, `not_item`, `unreadable`, `not_gear`;
`verdict` is a Verdict object only when `status` is `verdict`. Read its `answer` first:
`outcome` (`better`, `worse`, `same`, `trade_off`, `not_yet`, `cant_tell`), `certainty` (`sure`,
`likely`) and `findings`, most important first. `kind` is the older word for the same thing.

```json
{"item_base": "Emerald Ring", "item_name": "Death Rush", "rarity": "Unique",
 "schema": "poecoach/N", "status": "verdict",
 "verdict": {"answer": {"outcome": "cant_tell", "certainty": null, "lead": "build",
   "findings": [{"code": "no_engine", "role": "refuse", "...": "other fields null"}],
   "schema": "poecoach/N", "...": "other fields null"},
  "kind": "unknown", "method": "rough",
  "reason": "Path of Building isn't installed (Settings → Engine).",
  "schema": "poecoach/N", "...": "other fields null"}}
```

`guide next --json`: `stage` and `next_stage` are labels (`null` when there is no guide or no
later stage); `actions` has one NextAction per slot (`kind` `look_for`, `source` `guide`) whose
`text` is `"<slot>: <top 3 guide priorities>"`.

```json
{"schema": "poecoach/N", "stage": "ACT 1", "next_stage": "ACT 2",
 "actions": [{"schema": "poecoach/N", "kind": "look_for", "source": "guide", "fact_ids": [],
  "text": "Ring1: +60 to maximum Life; 3.1 Life Regeneration per second"}]}
```

## Development

Requires [uv](https://docs.astral.sh/uv/).

```
uv sync
uv run poecoach --version
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
```

## Docs

- Design and roadmap: [docs/design/architecture.md](docs/design/architecture.md)
- Verdict engine plan (replaces roadmap 2.3/2.4): [docs/design/verdict-engine.md](docs/design/verdict-engine.md)
- Decision engine plan ("better or worse?"): [docs/design/decision-engine-plan.md](docs/design/decision-engine-plan.md)
- Guide overlay plan (UI spec, build plan, mock v2): [docs/design/overlay/](docs/design/overlay/)
- Decisions: [docs/adr/](docs/adr/)
- Status, unverified items and next steps: [docs/STATUS.md](docs/STATUS.md)

## Licence

MIT, see [LICENSE](LICENSE). Third-party notices are in [NOTICE](NOTICE).
poe-coach is not affiliated with or endorsed by Grinding Gear Games.
