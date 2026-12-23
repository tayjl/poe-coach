"""Command line: the tools of tools.py, and `mcp`. Works with the app closed (see README)."""

import argparse
import importlib.util
import json
import sqlite3
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from typing import Any

from poecoach import __version__, tools
from poecoach.core.services import NO_STAGE, BackupError, Services

EXIT_OK, EXIT_NO_DATA, EXIT_USAGE, EXIT_DB_BUSY, EXIT_DB_BACKUP, EXIT_DB_OPEN = range(6)
NO_CHARACTER = "No character chosen yet. Pick one in the poe-coach app."


class CommandError(Exception):
    """The database can't be used: `code` is the exit code, the text is for the user."""

    def __init__(self, code: int, text: str) -> None:
        super().__init__(text)
        self.code = code


def _sources() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("--db", help="SQLite database (default: the app's)")
    p.add_argument("--client-log", help="Client.txt path (default: auto-detect)")
    p.add_argument("--config-ini", help="PoE2 Config.ini path (default: auto-detect)")
    p.add_argument("--buildplanner", help="BuildPlanner folder (default: auto-detect)")
    return p


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="poecoach",
        description="Path of Exile 2 build coach (early development).",
        epilog="exit codes: 0 ok, 1 no data, 2 usage error, 3 database busy (try again), "
        "4 database not backed up, so not updated, 5 database could not be opened",
    )
    parser.add_argument("--version", action="version", version=f"poecoach {__version__}")
    sub = parser.add_subparsers(dest="command")
    sources = _sources()
    groups: dict[str, Any] = {}
    for tool in tools.TOOLS:
        *group, name = tool.command.split()
        into = sub
        if group:
            if group[0] not in groups:
                groups[group[0]] = sub.add_parser(
                    group[0], help=f"{group[0]} commands"
                ).add_subparsers(dest="subcommand", required=True)
            into = groups[group[0]]
        p = into.add_parser(name, parents=[sources], help=tool.summary)
        p.add_argument("--json", action="store_true", help="print one JSON object")
        if tool.inputs:
            p.add_argument(
                "file", nargs="?", help="item text file, or - for stdin (default: the clipboard)"
            )
        p.set_defaults(tool=tool)
    sub.add_parser("mcp", parents=[sources], help="serve these commands to AI apps (MCP, stdio)")
    return parser


def _read_clipboard() -> str | None:
    """Clipboard text via Qt, or None when PySide6 or a clipboard is unavailable."""
    try:
        from PySide6.QtGui import QGuiApplication
    except ImportError:
        return None
    app = QGuiApplication.instance() or QGuiApplication(["poecoach"])
    return app.clipboard().text() or None


def _item_text(arg: str | None) -> str | None:
    if arg == "-":
        return sys.stdin.read()
    if arg is not None:
        with open(arg, encoding="utf-8", errors="replace") as f:
            return f.read()
    return _read_clipboard()


def _emit(args: argparse.Namespace, data: dict[str, Any], human: list[str]) -> None:
    if args.json:
        print(json.dumps(data, sort_keys=True))
        return
    # A Windows pipe's code page lacks the app's arrow and minus sign, and print() would crash.
    text = "\n".join(human).translate({0x2192: ">", 0x2212: "-"})
    encoding = sys.stdout.encoding or "utf-8"
    print(text.encode(encoding, "replace").decode(encoding))


def _status(args: argparse.Namespace, svc: Services) -> int:
    d = args.tool.call(svc)
    if d["character"] is None:
        _emit(args, d, [NO_CHARACTER])
        return EXIT_NO_DATA
    who = f"Character: {d['character']}"
    if d["class"]:
        who += f" ({d['class']})"
    if d["level"] is not None:
        who += f" level {d['level']}"
    lines = [who]
    lines.append(f"Zone: {d['zone'] or 'unknown'}" + (f" (act {d['act']})" if d["act"] else ""))
    lines.append(f"Guide stage: {d['stage_label'] or (NO_STAGE if svc.no_stage() else 'none')}")
    _emit(args, d, lines)
    return EXIT_OK


_LEADS = {"guide_pick": "guide pick", "guide_keep": "keep your guide pick"}


def _answer(verdict: dict[str, Any]) -> str:
    a = verdict.get("answer")
    if a is None:  # something changed while PoB was working on it
        return "no answer, try again"
    words = a["outcome"].replace("_", " ").replace("cant", "can't")
    if a["certainty"]:
        words += ", sure" if a["certainty"] == "sure" and a["checks_done"] else ", likely"
    lead = _LEADS.get(a["lead"])
    return f"{lead}; for your build: {words}" if lead else words


def _item(args: argparse.Namespace, svc: Services) -> int:
    try:
        text = _item_text(args.file)
    except OSError as e:
        print(f"poecoach: cannot read item: {e}", file=sys.stderr)
        return EXIT_USAGE
    if not text:
        print(
            "poecoach: no item text; pass a FILE, '-' for stdin, or copy an item first",
            file=sys.stderr,
        )
        return EXIT_USAGE
    d = args.tool.call(svc, text)
    name = " ".join(x for x in (d["item_name"], d["item_base"]) if x) or "item"
    if v := d["verdict"]:
        lines = [f"{name}: {_answer(v)}" + (f" ({v['slot']})" if v["slot"] else ""), v["reason"]]
        lines += [f"Warning: {w}" for w in v["warnings"]] + d["lines"]
    else:
        why = d["lines"][0] if d["lines"] else d["status"].replace("_", " ")
        lines = [f"{name}: no verdict ({why})"]
    _emit(args, d, lines)
    return EXIT_OK if tools.has_verdict(d) else EXIT_NO_DATA


def _guide_next(args: argparse.Namespace, svc: Services) -> int:
    d = args.tool.call(svc)
    if d["stage"] is None:
        why = NO_STAGE if svc.no_stage() else "No guide for the current character."
        _emit(args, d, [why])
        return EXIT_NO_DATA
    lines = [f"Stage: {d['stage']}", f"Next: {d['next_stage'] or 'none (last stage)'}"]
    lines += [f"- {a['text']}" for a in d["actions"]]
    _emit(args, d, lines)
    return EXIT_OK


def _gear(args: argparse.Namespace, svc: Services) -> int:
    d = args.tool.call(svc)
    known = [s for s in d["slots"] if s["source"] != "unknown"]
    if not known:
        _emit(args, d, [tools.NO_BUILD])
        return EXIT_NO_DATA
    lines = []
    for s in known:
        line = f"{s['label']}: {s['name'] or 'unreadable item'}"
        if total := len(s["mods_hit"]) + len(s["mods_missing"]):
            line += f" (guide stats {len(s['mods_hit'])}/{total})"
        lines.append(line)
        lines += [f"  lacks {m}" for m in s["mods_missing"]]
    if unread := [s["label"] for s in d["slots"] if s["source"] == "unknown"]:
        lines.append(f"Not read: {', '.join(unread)}")
    _emit(args, d, lines)
    return EXIT_OK


def _stats(args: argparse.Namespace, svc: Services) -> int:
    d = args.tool.call(svc)
    s = d["stats"]
    if s is None:
        _emit(args, d, [f"No numbers: {d['error']}"])
        return EXIT_NO_DATA
    dps = "unknown" if s["dps"] is None else f"{s['dps']:,.0f}"
    ehp = "unknown" if s["ehp"] is None else f"{s['ehp']:,.0f}"
    lines = [
        f"Life {s['life']}, ES {s['es']}, mana {s['mana']}, Spirit {s['spirit']}",
        f"{s['dps_label']} {dps}, effective hit pool {ehp}",
        "Resistances: "
        + ", ".join(
            f"{e} {v:g}%" + (f" ({gap:g}% under cap)" if (gap := s["res_missing"].get(e)) else "")
            for e, v in s["res"].items()
        ),
        f"Str {s['str']}, Dex {s['dex']}, Int {s['int']}",
    ]
    _emit(args, d, lines)
    return EXIT_OK


_CHANGE = {
    "add_skill": "Add {gem}",
    "add_support": "Add {gem} to {skill}",
    "upgrade_support": "Swap {replaces} for {gem} in {skill}",
}


def _when(change: dict[str, Any]) -> str:
    level, stage = change["from_level"], change["stage"]
    when = [f"from level {level}" if level else "", f"stage {stage}" if stage else ""]
    return f" ({', '.join(w for w in when if w)})" if any(when) else ""


def _steps(args: argparse.Namespace, svc: Services) -> int:
    d = args.tool.call(svc)
    if d["skills"] is None:  # the pages are only made for a chosen character
        _emit(args, d, [NO_CHARACTER])
        return EXIT_NO_DATA
    lines = []
    for s in d["steps"]:
        head, *rest = s["tooltip"].split("\n")
        lines.append(f"- {s['count']} {s['label']}. {head} {', '.join(rest)}".rstrip())
    changes = d["skills"]["changes"]
    lines += [f"- {_CHANGE[c['kind']].format(**c)}{_when(c)}" for c in changes]
    runs = d["tree"]["next"]
    lines += [f"- Passive: {r['target']}, points: {r['points']}{_when(r)}" for r in runs]
    if d["error"]:
        lines.append(f"Resistances and attributes not checked: {d['error']}")
    _emit(args, d, lines or ["Nothing to do."])
    return EXIT_OK


_HANDLERS: dict[str, Callable[[argparse.Namespace, Services], int]] = {
    "status": _status,
    "evaluate_item": _item,
    "guide_next": _guide_next,
    "gear": _gear,
    "stats": _stats,
    "next_steps": _steps,
}


def _mcp(args: argparse.Namespace) -> int:
    if importlib.util.find_spec("mcp") is None:
        print(
            "poecoach: 'poecoach mcp' needs the optional mcp package. "
            "In the poe-coach folder, run: uv sync --extra mcp",
            file=sys.stderr,
        )
        return EXIT_USAGE
    from poecoach.cli.mcp import serve  # here: slow to import, and optional

    serve(args)
    return EXIT_OK


def _in_use(e: Exception) -> bool:
    # The primary result code is the low byte; OSError has none.
    code = getattr(e, "sqlite_errorcode", 0) & 0xFF
    return code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


@contextmanager
def open_services(args: argparse.Namespace) -> Iterator[Services]:
    """The services for one command, closed after it. Raises CommandError when the database is
    busy, not backed up or can't be opened."""
    # tick() once so the log is caught up without the app. The DB is shared (WAL) with the
    # app: writes here are short autocommit statements or one small guide-table transaction.
    try:
        try:
            svc = Services(args.db, args.client_log, args.config_ini, args.buildplanner)
        except (sqlite3.DatabaseError, OSError) as e:
            if _in_use(e):
                raise
            raise CommandError(EXIT_DB_OPEN, f"could not open the database: {e}") from e
        try:
            svc.tick()
            yield svc
        finally:
            svc.close()
    except BackupError as e:  # nothing was opened or migrated
        raise CommandError(EXIT_DB_BACKUP, str(e)) from e
    except sqlite3.OperationalError as e:
        if not _in_use(e):
            raise
        raise CommandError(EXIT_DB_BUSY, f"database is busy, try again ({e})") from e


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return EXIT_OK
    if args.command == "mcp":
        return _mcp(args)
    try:
        with open_services(args) as svc:
            return _HANDLERS[args.tool.name](args, svc)
    except CommandError as e:
        print(f"poecoach: {e}", file=sys.stderr)
        return e.code
