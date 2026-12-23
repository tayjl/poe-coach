"""The commands the shipped agent skill teaches, run as written against the fixtures."""

import json
import re
import shutil
from pathlib import Path

import pytest

from poecoach import tools
from poecoach.cli import main as cli
from poecoach.core.models import SCHEMA
from poecoach.core.services import Services

ROOT = Path(__file__).parents[2]
FIX = ROOT / "tests" / "fixtures"
ITEM = next((FIX / "items").glob("20_*.txt"))
TEXT = (ROOT / "integrations/opencode/skills/poe-coach/SKILL.md").read_text(encoding="utf-8")
_, FRONT, BODY = TEXT.split("---\n", 2)
EXAMPLES = [
    line
    for block in re.findall(r"^```sh\n(.*?)^```", BODY, re.M | re.S)
    for line in block.splitlines()
]


@pytest.fixture
def opts(tmp_path, monkeypatch):
    # The engine and the tree layout have no option of their own: keep off the machine's real ones.
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    shutil.copy(FIX / "clientlog" / "campaign.txt", tmp_path / "Client.txt")
    shutil.copytree(FIX / "build", tmp_path / "BuildPlanner")
    (tmp_path / "Config.ini").write_text(
        '[UI]\nactive_builds=[{"character":"TestLich","path":"file:C:/Elsewhere/BuildPlanner/'
        'ACT 2 - [1.0] Fake Guide League.build"}]\n',
        encoding="utf-8",
    )
    names = ("coach.db", "Client.txt", "Config.ini", "BuildPlanner")
    paths = [str(tmp_path / name) for name in names]
    svc = Services(*paths)
    svc.create_pair("TestLich", activate=True)
    svc.close()
    flags = ("--db", "--client-log", "--config-ini", "--buildplanner")
    return [x for pair in zip(flags, paths, strict=True) for x in pair]


def test_frontmatter_has_a_name_and_a_description():
    keys = dict(line.split(": ", 1) for line in FRONT.splitlines())
    assert keys["name"] == "poe-coach" and keys["description"]


def test_every_command_has_an_example():
    shown = [e.removeprefix("poecoach ") for e in EXAMPLES]
    for tool in tools.TOOLS:
        assert any(s.startswith(f"{tool.command} --json") for s in shown), tool.command


@pytest.mark.parametrize("example", EXAMPLES)
def test_example_runs_and_carries_the_schema(capsys, monkeypatch, tmp_path, opts, example):
    program, *argv = example.split()
    assert program == "poecoach"
    shutil.copy(ITEM, tmp_path / "item.txt")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "_read_clipboard", lambda: ITEM.read_text(encoding="utf-8"))
    code = cli.main([*argv, *opts])
    data = json.loads(capsys.readouterr().out)
    assert data["schema"] == SCHEMA
    # the fixtures have no build, so gear and stats have nothing to show
    assert code == (1 if argv[0] in ("gear", "stats") else 0)
