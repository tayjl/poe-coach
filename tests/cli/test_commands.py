import io
import json
import shutil
import sqlite3
from pathlib import Path

import pytest

from poecoach.cli import main as cli
from poecoach.cli.main import main
from poecoach.core.models import SCHEMA, LiveState, NextAction, Verdict
from poecoach.platform.paths import config_ini_path, find_client_log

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
    assert data["schema"] == SCHEMA == "poecoach/2"
    assert data["log_found"] is True
    live = LiveState.from_dict(data)
    assert (live.character, live.class_, live.level) == ("TestLich", "Lich", 21)
    assert live.stage_label == "ACT 1"


def test_status_human(capsys, opts):
    assert main(["status", *opts]) == 0
    out = capsys.readouterr().out
    assert "Character: TestLich (Lich) level 21" in out
    assert "Guide stage: ACT 1" in out


def test_status_without_log_has_no_data(capsys, opts):
    (Path(opts[3])).unlink()
    code, data = _run_json(capsys, ["status", "--json", *opts])
    assert code == 1
    assert data["schema"] == SCHEMA and data["character"] is None and data["log_found"] is False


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


@pytest.mark.skipif(
    find_client_log() is None or not (config_ini_path() or Path("?")).exists(),
    reason="needs a local PoE2 Client.txt and Config.ini",
)
def test_status_json_on_real_local_files(capsys, tmp_path):
    code, data = _run_json(capsys, ["status", "--json", "--db", str(tmp_path / "coach.db")])
    assert code == 0
    assert data["schema"] == SCHEMA and data["character"]


def test_locked_database_exits_3(capsys, monkeypatch, opts):
    def boom(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(cli, "Services", boom)
    assert main(["status", *opts]) == 3
    err = capsys.readouterr().err
    assert "database is busy, try again" in err
    assert "database is locked" in err
