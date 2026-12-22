"""Command line: status / item / guide next. Works with the app closed (see README)."""

import argparse
import json
import sqlite3
import sys
from collections.abc import Callable, Sequence
from typing import Any

from poecoach import __version__, tools
from poecoach.core.services import NO_STAGE, BackupError, Services

EXIT_OK, EXIT_NO_DATA, EXIT_USAGE, EXIT_DB_BUSY, EXIT_DB_BACKUP, EXIT_DB_OPEN = range(6)


def _common() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("--json", action="store_true", help="print one poecoach/4 JSON object")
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
    common = _common()
    sub.add_parser("status", parents=[common], help="current character, zone and guide stage")
    item = sub.add_parser("item", parents=[common], help="judge an item against the guide")
    item.add_argument(
        "file", nargs="?", help="item text file, or - for stdin (default: the clipboard)"
    )
    guide = sub.add_parser("guide", help="guide commands").add_subparsers(
        dest="guide_command", required=True
    )
    guide.add_parser("next", parents=[common], help="current/next stage and what to look for")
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
    print(json.dumps(data, sort_keys=True) if args.json else "\n".join(human))


def _status(args: argparse.Namespace, svc: Services) -> int:
    d = tools.status(svc)
    if d["character"] is None:
        _emit(args, d, ["No character chosen yet. Pick one in the poe-coach app."])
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
    d = tools.evaluate_item(svc, text)
    name = " ".join(x for x in (d["item_name"], d["item_base"]) if x) or "item"
    if v := d["verdict"]:
        lines = [f"{name}: {v['kind']}" + (f" ({v['slot']})" if v["slot"] else ""), v["reason"]]
        lines += [f"Warning: {w}" for w in v["warnings"]]
    else:
        why = d["lines"][0] if d["status"] == "no_guide" and d["lines"] else d["status"]
        lines = [f"{name}: no verdict ({why})"]
    _emit(args, d, lines)
    return EXIT_OK if tools.has_verdict(d) else EXIT_NO_DATA


def _guide_next(args: argparse.Namespace, svc: Services) -> int:
    d = tools.guide_next(svc)
    if d["stage"] is None:
        why = NO_STAGE if svc.no_stage() else "No guide for the current character."
        _emit(args, d, [why])
        return EXIT_NO_DATA
    lines = [f"Stage: {d['stage']}", f"Next: {d['next_stage'] or 'none (last stage)'}"]
    lines += [f"- {a['text']}" for a in d["actions"]]
    _emit(args, d, lines)
    return EXIT_OK


_HANDLERS: dict[str, Callable[[argparse.Namespace, Services], int]] = {
    "status": _status,
    "item": _item,
    "guide": _guide_next,
}


def _in_use(e: Exception) -> bool:
    # The primary result code is the low byte; OSError has none.
    code = getattr(e, "sqlite_errorcode", 0) & 0xFF
    return code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return EXIT_OK
    # tick() once so the log is caught up without the app. The DB is shared (WAL) with the
    # app: writes here are short autocommit statements or one small guide-table transaction.
    try:
        try:
            svc = Services(args.db, args.client_log, args.config_ini, args.buildplanner)
        except (sqlite3.DatabaseError, OSError) as e:
            if _in_use(e):
                raise
            print(f"poecoach: could not open the database: {e}", file=sys.stderr)
            return EXIT_DB_OPEN
        try:
            svc.tick()
            return _HANDLERS[args.command](args, svc)
        finally:
            svc.close()
    except BackupError as e:  # nothing was opened or migrated
        print(f"poecoach: {e}", file=sys.stderr)
        return EXIT_DB_BACKUP
    except sqlite3.OperationalError as e:
        if not _in_use(e):
            raise
        print(f"poecoach: database is busy, try again ({e})", file=sys.stderr)
        return EXIT_DB_BUSY
