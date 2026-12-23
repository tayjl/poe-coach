# poe-coach

poe-coach is a Windows desktop tool that helps you plan and check Path of Exile 2 builds.
It uses Path of Building Community (PoE2) as its calculation engine, so the numbers come
from PoB and not from guesses.

**Status:** early development, not released. The desktop app has Character, Progress and Loot tabs; Skills and Tree are planned.

## Safety

poe-coach never interacts with the game client. It does not read game memory, capture
packets, inject code, or send keys or mouse input. Its only inputs are:

- the clipboard, after you copy something yourself while PoE2 is focused
- `Client.txt` and the PoE2 `Config.ini`
- BuildPlanner `.build` files
- PoB codes and XML
- public price APIs, called with an honest User-Agent and their rate limits followed

## Command line

The CLI works with the app closed: it reads `Client.txt`, the PoE2 `Config.ini` and your
BuildPlanner folder itself and shares the app's SQLite database (WAL). `--json` prints one
JSON object with `"schema": "poecoach/4"` (keys are stable; new keys may be added).

```
poecoach status [--json]            # character, level, zone, guide stage
poecoach item [--json] [FILE|-]     # judge item text from FILE, stdin (-) or the clipboard
poecoach guide next [--json]        # current/next guide stage and what to look for
```

Every command also takes `--db`, `--client-log`, `--config-ini` and `--buildplanner`
(default: auto-detect). Exit codes: `0` ok, `1` no data (no character yet, no guide, or an
item that gets no verdict; the JSON still prints), `2` usage error (bad arguments,
unreadable file, no item text), `3` database busy (locked by the app; try again),
`4` backup before an update failed (nothing changed), `5` database could not be opened. The clipboard is read through PySide6 when no FILE is given.

`character` is the character you chose in the app (a saved character and build pair), not the
last one in the log. It is `null` until you choose one; `status` then exits `1`. The CLI cannot
switch pairs.

`status --json` (a LiveState plus `log_found`; `class`, `level`, `act`, `zone` and
`stage_label` are `null` when unknown):

```json
{"act": 1, "character": "TestLich", "class": "Lich", "deaths_session": 0,
 "engine": {"schema": "poecoach/4", "status": "off", "version": null}, "level": 21,
 "log_found": true, "schema": "poecoach/4", "snapshot_age_s": null, "stage_id": 1,
 "stage_label": "ACT 1", "zone": "Shoreline Hideout"}
```

`item --json`: `status` is one of `verdict`, `not_item`, `unreadable`, `not_gear`,
`no_guide`; `verdict` is a Verdict object only when `status` is `verdict`.

```json
{"item_base": "Emerald Ring", "item_name": "Death Rush", "rarity": "Unique",
 "schema": "poecoach/4", "status": "verdict",
 "verdict": {"kind": "sidegrade", "method": "rough", "slot": "Ring1",
  "reason": "Matches +60 to maximum Life from your guide.",
  "warnings": ["Needs level 26; you are level 21."], "res_deltas": {}, "worth": null,
  "schema": "poecoach/4", "...": "other fields null"}}
```

`guide next --json`: `stage` and `next_stage` are labels (`null` when there is no guide or no
later stage); `actions` has one NextAction per slot (`kind` `look_for`, `source` `guide`) whose
`text` is `"<slot>: <top 3 guide priorities>"`.

```json
{"schema": "poecoach/4", "stage": "ACT 1", "next_stage": "ACT 2",
 "actions": [{"schema": "poecoach/4", "kind": "look_for", "source": "guide", "fact_ids": [],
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
