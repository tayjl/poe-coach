import io
import json
import shutil
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

import pytest

from poecoach.cli import main as cli
from poecoach.cli.main import main
from poecoach.core.models import SCHEMA, LiveState, NextAction, Verdict
from poecoach.core.services import NO_STAGE, BackupError, Services
from poecoach.storage import db

FIX = Path(__file__).parents[1] / "fixtures"


def _item_path(n: str) -> Path:
    return next((FIX / "items").glob(f"{n}_*.txt"))


@pytest.fixture
def opts(tmp_path):
    """CLI overrides pointing at private copies of the synthetic fixtures."""
    log = tmp_path / "Client.txt"
    shutil.copy(FIX / "clientlog" / "campaign.txt", log)
    bp = tmp_path / "BuildPlanner"
    shutil.copytree(FIX / "build", bp)
    ini = tmp_path / "Config.ini"
    ini.write_text(
        '[UI]\nactive_builds=[{"character":"TestLich","path":"file:C:/Elsewhere/BuildPlanner/'
        'ACT 2 - [1.0] Fake Guide League.build"}]\n',
        encoding="utf-8",
    )
    Services(
        db_path=tmp_path / "coach.db",
        client_log=log,
        config_ini=ini,
        buildplanner=bp,
        engine_root=tmp_path / "engine",
    ).create_pair("TestLich", activate=True)
    return [
        "--db",
        str(tmp_path / "coach.db"),
        "--client-log",
        str(log),
        "--config-ini",
        str(ini),
        "--buildplanner",
        str(bp),
    ]


def _run_json(capsys, argv):
    code = main(argv)
    return code, json.loads(capsys.readouterr().out)


def test_status_json(capsys, opts):
    code, data = _run_json(capsys, ["status", "--json", *opts])
    assert code == 0
    assert data["schema"] == SCHEMA == "poecoach/4"
    assert data["log_found"] is True
    live = LiveState.from_dict(data)
    assert (live.character, live.class_, live.level) == ("TestLich", "Lich", 21)
    assert live.stage_label == "ACT 1"


def test_status_human(capsys, opts):
    assert main(["status", *opts]) == 0
    out = capsys.readouterr().out
    assert "Character: TestLich (Lich) level 21" in out
    assert "Guide stage: ACT 1" in out


def test_status_without_log_still_names_the_chosen_character(capsys, opts):
    (Path(opts[3])).unlink()
    code, data = _run_json(capsys, ["status", "--json", *opts])
    assert code == 0 and data["character"] == "TestLich" and data["log_found"] is False


def test_status_with_no_pair_has_no_data(capsys, opts, tmp_path):
    opts = ["--db", str(tmp_path / "empty.db"), *opts[2:]]
    code, data = _run_json(capsys, ["status", "--json", *opts])
    assert code == 1
    assert data["schema"] == SCHEMA and data["character"] is None and data["log_found"] is True
    assert main(["status", *opts]) == 1
    assert "No character chosen yet" in capsys.readouterr().out


def test_item_from_file_gives_a_verdict(capsys, opts):
    code, data = _run_json(capsys, ["item", "--json", str(_item_path("20")), *opts])
    assert code == 0
    assert data["schema"] == SCHEMA and data["status"] == "verdict"
    verdict = Verdict.from_dict(data["verdict"])
    assert verdict.reason


def test_item_from_stdin(capsys, monkeypatch, opts):
    text = _item_path("20").read_text(encoding="utf-8")
    monkeypatch.setattr("sys.stdin", io.StringIO(text))
    code, data = _run_json(capsys, ["item", "-", "--json", *opts])
    assert code == 0 and data["status"] == "verdict"


def test_item_human_output(capsys, opts):
    assert main(["item", str(_item_path("20")), *opts]) == 0
    assert capsys.readouterr().out.strip()


def test_item_without_verdict_exits_1(capsys, opts):
    code, data = _run_json(capsys, ["item", "--json", str(_item_path("25")), *opts])
    assert code == 1
    assert data["schema"] == SCHEMA and data["status"] == "not_gear" and data["verdict"] is None


def test_item_without_guide_exits_1(capsys, opts):
    Path(opts[5]).write_text("[UI]\nactive_builds=[]\n", encoding="utf-8")
    code, data = _run_json(capsys, ["item", "--json", str(_item_path("20")), *opts])
    assert code == 1 and data["status"] == "no_guide"


def test_a_guide_with_no_stage_for_the_level_says_so(capsys, opts):
    early = "EARLY ENDGAME - [1.0] Fake Guide.build"
    for path in Path(opts[7]).glob("*.build"):
        if path.name != early:
            path.unlink()
    Path(opts[5]).write_text(
        '[UI]\nactive_builds=[{"character":"TestLich","path":"file:C:/x/BuildPlanner/'
        + early
        + '"}]\n',
        encoding="utf-8",
    )
    for argv, code in (
        (["status"], 0),
        (["guide", "next"], 1),
        (["item", str(_item_path("20"))], 1),
    ):
        assert main([*argv, *opts]) == code
        assert NO_STAGE in capsys.readouterr().out


def test_item_missing_file_is_a_usage_error(capsys, opts, tmp_path):
    assert main(["item", str(tmp_path / "nope.txt"), *opts]) == 2
    assert "cannot read item" in capsys.readouterr().err


def test_item_clipboard_unavailable_is_a_usage_error(capsys, monkeypatch, opts):
    monkeypatch.setattr(cli, "_read_clipboard", lambda: None)
    assert main(["item", *opts]) == 2
    assert "no item text" in capsys.readouterr().err


def test_item_from_clipboard(capsys, monkeypatch, opts):
    text = _item_path("20").read_text(encoding="utf-8")
    monkeypatch.setattr(cli, "_read_clipboard", lambda: text)
    code, data = _run_json(capsys, ["item", "--json", *opts])
    assert code == 0 and data["status"] == "verdict"


def test_guide_next_json(capsys, opts):
    code, data = _run_json(capsys, ["guide", "next", "--json", *opts])
    assert code == 0
    assert data["schema"] == SCHEMA
    assert data["stage"] == "ACT 1"
    assert data["next_stage"] == "ACT 2"
    assert data["actions"]
    for a in data["actions"]:
        action = NextAction.from_dict(a)
        assert action.kind == "look_for" and action.source.value == "guide"
        assert ": " in action.text


def test_guide_next_human(capsys, opts):
    assert main(["guide", "next", *opts]) == 0
    out = capsys.readouterr().out
    assert "Stage: ACT 1" in out and "Next: ACT 2" in out


def test_guide_next_without_guide_exits_1(capsys, opts):
    Path(opts[5]).write_text("[UI]\nactive_builds=[]\n", encoding="utf-8")
    code, data = _run_json(capsys, ["guide", "next", "--json", *opts])
    assert code == 1
    assert data == {"schema": SCHEMA, "stage": None, "next_stage": None, "actions": []}


def test_second_run_on_the_same_db_works(capsys, opts):
    # The app (or an earlier CLI run) may already own the database.
    assert main(["status", "--json", *opts]) == 0
    assert main(["status", "--json", *opts]) == 0


def test_usage_errors_exit_2(capsys):
    for argv in (["bogus"], ["guide"], ["status", "--nope"]):
        with pytest.raises(SystemExit) as exc:
            main(argv)
        assert exc.value.code == 2


def test_locked_database_exits_3(capsys, opts):
    with closing(sqlite3.connect(opts[1], isolation_level=None)) as rival:
        rival.execute("BEGIN IMMEDIATE")
        rival.execute("UPDATE schema_version SET name = name")
        assert main(["status", "--json", *opts]) == 3  # waits out the 5 s busy timeout
    out, err = capsys.readouterr()
    assert out == ""
    assert err == "poecoach: database is busy, try again (database is locked)\n"


def _coded(code, text="some text"):
    error = sqlite3.OperationalError(text)
    error.sqlite_errorcode = code
    return error


# SQLITE_BUSY, SQLITE_LOCKED and one extended code of each.
@pytest.mark.parametrize("code", [5, 6, 261, 262])
@pytest.mark.parametrize("where", ["Services", "tools.status"])
def test_busy_and_locked_codes_exit_3(capsys, monkeypatch, opts, code, where):
    def boom(*_a, **_k):
        raise _coded(code)

    monkeypatch.setattr(f"poecoach.cli.main.{where}", boom)
    assert main(["status", *opts]) == 3
    assert capsys.readouterr().err == "poecoach: database is busy, try again (some text)\n"


def _not_a_database(path, monkeypatch):
    path.write_bytes(b"garbage " * 1000)
    return "file is not a database"


def _broken_migration(path, monkeypatch):
    bad = (9999, "9999_bad.sql", "INSERT INTO nope VALUES (1);")
    migrations = db._migrations()
    monkeypatch.setattr(db, "_migrations", lambda: [*migrations, bad])
    return "no such table: nope"


def _read_only(path, monkeypatch):
    path.chmod(stat.S_IREAD)
    return "attempt to write a readonly database"


def _folder_is_a_file(path, monkeypatch):
    path.parent.write_bytes(b"")
    return str(path.parent.name)


@pytest.mark.parametrize("flags", [[], ["--json"]])
@pytest.mark.parametrize(
    "damage", [_not_a_database, _broken_migration, _read_only, _folder_is_a_file]
)
def test_a_database_that_cannot_be_opened_says_why(
    capsys, monkeypatch, opts, tmp_path, damage, flags
):
    path = Path(opts[1])
    if damage is _not_a_database:
        path = tmp_path / "damaged.db"
    elif damage is _folder_is_a_file:
        path = tmp_path / "blocker" / "coach.db"
    cause = damage(path, monkeypatch)
    try:
        code = main(["status", *flags, "--db", str(path), *opts[2:]])
    finally:
        if damage is _read_only:
            path.chmod(stat.S_IWRITE | stat.S_IREAD)
    out, err = capsys.readouterr()
    assert code == 5 and out == ""
    assert err.startswith("poecoach: could not open the database: ")
    assert cause in err and err.count("\n") == 1


def test_a_later_database_error_is_not_hidden(monkeypatch, opts):
    def boom(*_a, **_k):
        raise _coded(10, "disk I/O error")

    monkeypatch.setattr(cli.tools, "status", boom)
    with pytest.raises(sqlite3.OperationalError, match="disk I/O error"):
        main(["status", *opts])


@pytest.mark.parametrize("flags", [[], ["--json"]])
def test_a_failed_backup_says_why_without_a_traceback(capsys, monkeypatch, opts, flags):
    text = "Could not back up x.db before updating it, so it was not changed: disk full"

    def boom(*_a, **_k):
        raise BackupError(text)

    monkeypatch.setattr(cli, "Services", boom)
    assert main(["status", *flags, *opts]) == 4
    out, err = capsys.readouterr()
    assert out == "" and err == f"poecoach: {text}\n"
