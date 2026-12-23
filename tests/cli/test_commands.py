import io
import json
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

import pytest

from poecoach.cli import main as cli
from poecoach.cli.main import main
from poecoach.core.models import (
    SCHEMA,
    Answer,
    BuildStats,
    Certainty,
    Lead,
    LiveState,
    NextAction,
    Outcome,
    SlotView,
    Verdict,
)
from poecoach.core.services import NO_STAGE, BackupError, PageData, Services
from poecoach.core.skillspage import SkillChange, SkillsPage
from poecoach.core.treepage import TreePage, TreeRun
from poecoach.storage import db

FIX = Path(__file__).parents[1] / "fixtures"


def _item_path(n: str) -> Path:
    return next((FIX / "items").glob(f"{n}_*.txt"))


def _run_json(capsys, argv):
    code = main(argv)
    return code, json.loads(capsys.readouterr().out)


def test_status_json(capsys, opts):
    code, data = _run_json(capsys, ["status", "--json", *opts])
    assert code == 0
    assert data["schema"] == SCHEMA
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


@pytest.mark.parametrize(
    "answer, words",
    [
        (None, "no answer, try again"),
        (Answer(Outcome.BETTER, certainty=Certainty.SURE, checks_done=True), "better, sure"),
        (Answer(Outcome.BETTER, certainty=Certainty.SURE), "better, likely"),  # still checking
        (Answer(Outcome.CANT_TELL), "can't tell"),
        (
            Answer(Outcome.WORSE, Lead.GUIDE_PICK, Certainty.LIKELY),
            "guide pick; for your build: worse, likely",
        ),
    ],
)
def test_item_human_words_are_the_answer(answer, words):
    verdict = {"kind": "upgrade", "answer": answer and answer.to_dict()}
    assert cli._answer(verdict) == words


def test_item_without_verdict_exits_1(capsys, opts):
    code, data = _run_json(capsys, ["item", "--json", str(_item_path("25")), *opts])
    assert code == 1
    assert data["schema"] == SCHEMA and data["status"] == "not_gear" and data["verdict"] is None


def test_item_without_a_guide_or_a_build_cannot_be_told(capsys, opts):
    Path(opts[5]).write_text("[UI]\nactive_builds=[]\n", encoding="utf-8")
    code, data = _run_json(capsys, ["item", "--json", str(_item_path("20")), *opts])
    assert code == 0 and data["status"] == "verdict"
    answer = Verdict.from_dict(data["verdict"]).answer
    assert answer.outcome is Outcome.CANT_TELL and answer.findings[0].code == "no_build"


def test_item_already_worn_says_where(capsys, opts):
    svc = Services(*opts[1::2])
    svc.mark_equipped("Ring 1", _item_path("20").read_text(encoding="utf-8"))
    svc.close()
    code, data = _run_json(capsys, ["item", "--json", str(_item_path("20")), *opts])
    assert code == 1 and data["status"] == "worn" and data["worn_slot"] == "Ring 1"
    assert main(["item", str(_item_path("20")), *opts]) == 1
    assert "Ring 1" in capsys.readouterr().out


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
        (["item", str(_item_path("20"))], 0),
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


def test_gear_json(capsys, opts, with_build):
    code, data = _run_json(capsys, ["gear", "--json", *opts])
    assert code == 0 and data["schema"] == SCHEMA
    slots = {v.slot: v for v in map(SlotView.from_dict, data["slots"])}
    assert slots["Helmet"].name and slots["Helmet"].source == "pob"


def test_gear_human(capsys, opts, with_build):
    assert main(["gear", *opts]) == 0
    assert "Helmet: " in capsys.readouterr().out


def test_gear_with_nothing_known_exits_1(capsys, opts):
    code, data = _run_json(capsys, ["gear", "--json", *opts])
    assert code == 1 and {v["source"] for v in data["slots"]} == {"unknown"}
    assert main(["gear", *opts]) == 1
    assert "No gear or PoB build saved" in capsys.readouterr().out


def test_stats_without_a_build_or_an_engine_say_why(capsys, opts):
    code, data = _run_json(capsys, ["stats", "--json", *opts])
    assert code == 1
    assert data == {"schema": SCHEMA, "stats": None, "error": cli.tools.NO_BUILD}


def test_stats_without_an_engine_say_why(capsys, opts, with_build):
    assert main(["stats", *opts]) == 1
    assert "isn't installed" in capsys.readouterr().out


def _with_stats(monkeypatch):
    found = BuildStats(level=21, life=900, ehp=1234.5, res={"fire": 45.0}, res_missing={"fire": 30})
    monkeypatch.setattr(cli.Services, "refresh_build_stats", lambda self: True)
    monkeypatch.setattr(cli.Services, "build_stats", lambda self: found)
    return found


def test_stats_from_pob(capsys, monkeypatch, opts):
    found = _with_stats(monkeypatch)
    code, data = _run_json(capsys, ["stats", "--json", *opts])
    assert code == 0 and data["error"] is None
    assert BuildStats.from_dict(data["stats"]) == found
    assert main(["stats", *opts]) == 0
    out = capsys.readouterr().out
    assert "DPS unknown, effective hit pool 1,23" in out and "fire 45% (30% under cap)" in out
    monkeypatch.setattr(cli.Services, "build_stats", lambda self: BuildStats(life=900))
    assert main(["stats", *opts]) == 0
    assert "effective hit pool unknown" in capsys.readouterr().out


def test_steps_json(capsys, opts):
    code, data = _run_json(capsys, ["steps", "--json", *opts])
    assert code == 0 and data["schema"] == SCHEMA
    assert [s["kind"] for s in data["steps"]] == ["unread"]
    assert data["skills"] == {"missing": "no_build", "changes": []}
    assert data["tree"]["next"] == [] and data["error"] == cli.tools.NO_BUILD


def test_steps_human(capsys, monkeypatch, opts):
    _with_stats(monkeypatch)
    assert main(["steps", *opts]) == 0
    out = capsys.readouterr().out
    assert "- -30% fire resist. Fire resist is 30% under the cap (PoB)" in out


@pytest.mark.parametrize("argv", [["item", str(_item_path("20"))], ["stats"], ["steps"]])
def test_human_output_fits_a_windows_pipe(monkeypatch, opts, with_build, argv):
    # "Settings → Engine" is in all three: the code page of a pipe has no arrow
    pipe = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr("sys.stdout", pipe)
    main([*argv, *opts])
    pipe.flush()
    assert b"(Settings > Engine)" in pipe.buffer.getvalue()


def test_steps_name_the_gem_changes(capsys, opts, with_build):
    code, data = _run_json(capsys, ["steps", "--json", *opts])
    assert code == 0 and data["skills"]["changes"]
    assert main(["steps", *opts]) == 0
    out = capsys.readouterr().out
    assert data["skills"]["changes"][0]["gem"] in out
    assert "Resistances and attributes not checked" in out


def test_steps_say_when_a_gem_or_passive_is_for(capsys, monkeypatch, opts):
    page = PageData(
        skills=SkillsPage(changes=(SkillChange("upgrade_support", "Bolt", "B II", "B I", 30),)),
        tree=TreePage(next=(TreeRun((1, 2), "Big Node", stage="ACT 2", points=2),), left=1),
    )
    monkeypatch.setattr(cli.Services, "page_data", lambda self: page)
    code, data = _run_json(capsys, ["steps", "--json", *opts])
    assert code == 0 and data["tree"]["left"] == 1
    assert data["tree"]["next"][0]["target"] == "Big Node"
    assert main(["steps", *opts]) == 0
    out = capsys.readouterr().out
    assert "- Swap B I for B II in Bolt (from level 30)\n" in out
    assert "- Passive: Big Node, points: 2 (stage ACT 2)\n" in out


def test_steps_with_no_pair_exit_1(capsys, opts, tmp_path):
    opts = ["--db", str(tmp_path / "empty.db"), *opts[2:]]
    code, data = _run_json(capsys, ["steps", "--json", *opts])
    assert code == 1 and data["steps"] == [] and data["skills"] is None and data["tree"] is None
    assert main(["steps", *opts]) == 1
    assert "No character chosen yet" in capsys.readouterr().out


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
@pytest.mark.parametrize("where", ["Services", "Services.live_state"])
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

    monkeypatch.setattr(cli.Services, "live_state", boom)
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
