import shutil
from pathlib import Path

import pytest

from poecoach.core.services import Services, SourceChoice

FIX = Path(__file__).parents[1] / "fixtures"


@pytest.fixture
def opts(tmp_path, monkeypatch):
    """CLI overrides pointing at private copies of the synthetic fixtures."""
    # The engine and the tree layout have no option of their own: keep off the machine's real ones.
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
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
    svc = Services(tmp_path / "coach.db", log, ini, bp)
    svc.create_pair("TestLich", activate=True)
    svc.close()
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


@pytest.fixture
def with_build(opts, tmp_path):
    """TestLich also has a PoB build, so there is worn gear and there are gems to compare."""
    save = tmp_path / "TestLich.xml"
    shutil.copy(FIX / "pob" / "jane_lich.xml", save)
    svc = Services(opts[1], opts[3], opts[5], opts[7])
    svc.set_pair_build(svc.pair_state().pair.id, SourceChoice("save", path=save))
    svc.close()
