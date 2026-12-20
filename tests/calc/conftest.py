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
def load_fixture(pob_client):
    def load(name: str) -> dict[str, float]:
        path = FIXTURES / name
        if not path.exists():
            pytest.skip(f"fixture {name} is missing")
        return pob_client.load(path.read_text(encoding="utf-8"))

    return load
