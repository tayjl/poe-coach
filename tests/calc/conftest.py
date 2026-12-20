import json
import shutil

import pytest
from pobhelpers import FIXTURES

from poecoach.calc.engine import EngineClient
from poecoach.engine.manager import EngineManager


@pytest.fixture(scope="session")
def pob_client(tmp_path_factory):
    """A worker on the managed engine. Skips (never fails) when the engine is not installed."""
    manager = EngineManager()
    status = manager.status()
    if status.state not in ("ready", "update_available") or not status.active_version:
        pytest.skip(f"PoB engine not installed (state: {status.state})")
    user_dir = tmp_path_factory.mktemp("engine-user")  # keep test runs out of the real data
    client = EngineClient(manager.version_dir(status.active_version), user_dir)
    yield client
    client.close()


@pytest.fixture
def engine_copy(tmp_path):
    """The installed engine copied into a temp root (never the real one), without the 0_5 add-on."""
    manager = EngineManager()
    status = manager.status()
    if status.state not in ("ready", "update_available") or not status.active_version:
        pytest.skip(f"PoB engine not installed (state: {status.state})")
    tag = status.active_version
    root = tmp_path / "engine"
    shutil.copytree(manager.version_dir(tag), root / tag)
    (root / tag / "TreeData" / "0_5" / "tree.lua").unlink(missing_ok=True)
    (root / "active.json").write_text(json.dumps({"active": tag, "previous": None}))
    return EngineManager(root)


@pytest.fixture
def load_fixture(pob_client):
    def load(name: str) -> dict[str, float]:
        path = FIXTURES / name
        if not path.exists():
            pytest.skip(f"fixture {name} is missing")
        return pob_client.load(path.read_text(encoding="utf-8"))

    return load
