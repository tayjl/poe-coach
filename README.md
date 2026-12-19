# poe-coach

poe-coach is a Windows desktop tool that helps you plan and check Path of Exile 2 builds.
It uses Path of Building Community (PoE2) as its calculation engine, so the numbers come
from PoB and not from guesses.

**Status:** early development, Phase 0. Nothing is usable yet beyond `poecoach --version`.

## Safety

poe-coach never interacts with the game client. It does not read game memory, capture
packets, inject code, or send keys or mouse input. Its only inputs are:

- the clipboard, after you copy something yourself while PoE2 is focused
- `Client.txt` and the PoE2 `Config.ini`
- BuildPlanner `.build` files
- PoB codes and XML
- public price APIs, called with an honest User-Agent and their rate limits followed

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
- Decisions: [docs/adr/](docs/adr/)

## Licence

MIT, see [LICENSE](LICENSE). Third-party notices are in [NOTICE](NOTICE).
poe-coach is not affiliated with or endorsed by Grinding Gear Games.
