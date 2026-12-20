"""Engine-backed tests (`-m pob`): the real PoB2 worker. They skip when the engine is missing."""

import statistics
import time
from pathlib import Path
from xml.etree import ElementTree

import pytest
from pobhelpers import FIXTURES, item_text

pytestmark = pytest.mark.pob

RING = """Rarity: RARE
Test Coil
Prismatic Ring
Item Level: 79
+400 to maximum Life
+60 to maximum Energy Shield
+30% to Lightning Resistance"""


def test_jane_lich_smoke(load_fixture):
    """Guard against PoB internals changing between releases (ADR 0001, failure mode 5)."""
    stats = load_fixture("jane_lich.xml")
    # Targets: the user's PoB2 0.26.0 GUI screenshot of this exact build.
    assert stats["Life"] == pytest.approx(693, rel=0.01)
    assert stats["EnergyShield"] == pytest.approx(778, rel=0.01)
    assert stats["TotalEHP"] == pytest.approx(1307, rel=0.01)
    assert stats["Mana"] == pytest.approx(547, rel=0.01)
    assert stats["Spirit"] == pytest.approx(100, rel=0.01)
    assert stats["TotalDotDPS"] == pytest.approx(1846.1, rel=0.01)
    # Soul Extraction has showAverage: CombinedDPS excludes the DoT, so dps is TotalDotDPS.
    assert stats["showAverage"] == 1
    assert stats["dps"] == stats["TotalDotDPS"]
    assert (stats["Str"], stats["Dex"], stats["Int"]) == (19, 24, 165)


def test_jane_lich_matches_the_stats_saved_by_the_gui(load_fixture):
    """The fixture's own PlayerStat values were written by the PoB2 GUI at export time."""
    stats = load_fixture("jane_lich.xml")
    saved = {
        el.get("stat"): float(el.get("value", 0))
        for el in ElementTree.parse(FIXTURES / "jane_lich.xml").getroot().iter("PlayerStat")
    }
    for key in (
        "Life",
        "EnergyShield",
        "Mana",
        "Spirit",
        "TotalEHP",
        "TotalDotDPS",
        "Str",
        "Dex",
        "Int",
    ):
        assert stats[key] == pytest.approx(saved[key], rel=0.01), key


def test_titan_loads_with_real_numbers(pob_client, load_fixture):
    stats = load_fixture("titan_2h.xml")
    assert pob_client.version["pob"]
    assert stats["Life"] > 1000
    assert stats["TotalEHP"] > stats["Life"]
    assert stats["CombinedDPS"] > 0
    assert stats["showAverage"] == 0
    assert stats["dps"] == stats["CombinedDPS"]
    assert pob_client.stats() == {k: v for k, v in stats.items() if k != "loaded"}


def test_full_dps_via_calc_func(pob_client, load_fixture):
    base = load_fixture("titan_2h.xml")
    res = pob_client.eval_item("Ring 1", item_text("titan_2h.xml", "4"), full_dps=True)
    assert res["full_dps_enabled"] is True
    assert res["before"]["FullDPS"] > 0
    # Two flagged skills (Earthshatter, Boneshatter) each add to the roll-up.
    assert res["before"]["FullDPS"] >= base["CombinedDPS"] * 0.5
    # Same ring back in its own slot: nothing changes.
    assert res["after"]["FullDPS"] == pytest.approx(res["before"]["FullDPS"], rel=1e-6)
    assert res["delta"]["Life"] == pytest.approx(0, abs=1e-6)


def test_full_dps_flag_off_leaves_it_out_of_the_swap(pob_client, load_fixture):
    load_fixture("titan_2h.xml")
    res = pob_client.eval_item("Ring 1", RING, full_dps=False)
    assert res["delta"]["Life"] > 0


def test_two_handed_swap_replaces_the_shield(pob_client, load_fixture):
    base = load_fixture("titan_2h.xml")
    hammer = item_text("titan_2h.xml", "9")  # The Hammer of Faith, a Giant Maul
    res = pob_client.eval_item("Weapon 1", hammer)
    assert res["before"]["Life"] == base["Life"]
    # Weapon 2 (tower shield) is dropped by the two-hander swap, so the numbers must move.
    assert res["delta"]["CombinedDPS"] != 0
    assert res["delta"]["TotalEHP"] != 0
    full = pob_client.eval_item("Weapon 1", hammer, full_dps=True)
    assert full["after"]["FullDPS"] > 0


@pytest.mark.parametrize("slot", ["Ring 1", "Ring 2"])
def test_ring_swap_in_both_slots(pob_client, load_fixture, slot):
    load_fixture("titan_2h.xml")
    res = pob_client.eval_item(slot, RING)
    assert res["delta"]["EnergyShield"] > 0
    assert res["delta"]["Life"] != 0


def test_ring_slots_are_independent(pob_client, load_fixture):
    load_fixture("titan_2h.xml")
    one = pob_client.eval_item("Ring 1", RING)["delta"]
    two = pob_client.eval_item("Ring 2", RING)["delta"]
    # Different rings are replaced, so the two deltas differ (unless the rings were identical).
    assert one != two


def test_unknown_base_is_an_error_not_a_zero_delta(pob_client, load_fixture):
    from poecoach.calc.engine import EngineError

    load_fixture("titan_2h.xml")
    bogus = "Rarity: RARE\nNope Coil\nNot A Real Base Ring\nItem Level: 80\n+10 to maximum Life"
    with pytest.raises(EngineError, match="unknown item base"):
        pob_client.eval_item("Ring 1", bogus)


def test_lua_errors_do_not_kill_the_worker(pob_client, load_fixture):
    from poecoach.calc.engine import EngineError

    load_fixture("titan_2h.xml")
    proc = pob_client._proc
    with pytest.raises(EngineError):
        pob_client.eval_item("Ring 1", "")  # Lua error() inside the op
    with pytest.raises(EngineError):
        pob_client.load("this is not a PoB build")
    assert pob_client._proc is proc and proc.poll() is None
    assert pob_client.load((FIXTURES / "titan_2h.xml").read_text(encoding="utf-8"))["Life"] > 1000


def test_warm_swap_is_fast(pob_client, load_fixture, capsys):
    load_fixture("titan_2h.xml")
    pob_client.eval_item("Ring 1", RING)  # first swap pays for caches
    times = []
    for _ in range(10):
        t = time.perf_counter()
        pob_client.eval_item("Ring 1", RING)
        times.append((time.perf_counter() - t) * 1000)
    with capsys.disabled():
        print(f"\nwarm swap: median {statistics.median(times):.0f} ms, max {max(times):.0f} ms")
    assert statistics.median(times) < 300


def _snapshot(root: Path) -> dict[str, int]:
    return {str(p): p.stat().st_mtime_ns for p in root.rglob("*")} if root.exists() else {}


def test_old_passive_tree_without_the_addon_is_a_clear_error(engine_copy):
    from poecoach.calc.engine import EngineClient, EngineError

    manager = engine_copy
    assert manager.legacy_tree_status() == "not_installed"
    xml = (FIXTURES / "titan_2h_tree05.xml").read_text(encoding="utf-8")
    client = EngineClient(manager.version_dir(manager.status().active_version), manager.root / "u")
    try:
        with pytest.raises(EngineError, match="^legacy tree 0_5 not installed"):
            client.load(xml)
        with pytest.raises(EngineError, match="passive tree version 0_9, which"):
            client.load(xml.replace('treeVersion="0_5"', 'treeVersion="0_9"'))
    finally:
        client.close()


def test_legacy_tree_addon_installs_and_loads_a_0_5_build(engine_copy):
    from poecoach.calc.engine import EngineClient
    from poecoach.engine.manager import LegacyTreeError

    manager = engine_copy
    try:
        manager.install_legacy_tree()  # one real Range request against the pinned release
    except LegacyTreeError as e:
        pytest.skip(f"cannot reach the release asset: {e}")
    assert manager.legacy_tree_status() == "installed"
    xml = (FIXTURES / "titan_2h_tree05.xml").read_text(encoding="utf-8")
    client = EngineClient(manager.version_dir(manager.status().active_version), manager.root / "u")
    try:
        stats = client.load(xml)
        assert stats["Life"] == 3616  # the build's saved value
        assert stats["legacy_tree"] == "0_5"
        assert stats["CombinedDPS"] > 0  # saved 12109.9; 0.26.0 gives ~12340 (+1.9%), not asserted
        assert client.stats()["legacy_tree"] == "0_5"
        current = client.load((FIXTURES / "titan_2h.xml").read_text(encoding="utf-8"))
        assert "legacy_tree" not in current  # absent (nil in Lua) on the current tree
    finally:
        client.close()


def test_pob_writes_only_into_the_engine_user_dir(tmp_path):
    from poecoach.calc.engine import EngineClient
    from poecoach.engine.manager import EngineManager

    manager = EngineManager()
    status = manager.status()
    if status.state not in ("ready", "update_available") or not status.active_version:
        pytest.skip(f"PoB engine not installed (state: {status.state})")
    if not (FIXTURES / "titan_2h.xml").exists():
        pytest.skip("fixture titan_2h.xml is missing")
    engine_dir = manager.version_dir(status.active_version)
    docs = Path.home() / "Documents" / "Path of Building (PoE2)"
    watched = (docs, engine_dir)
    before = [_snapshot(d) for d in watched]
    user_dir = tmp_path / "user"
    client = EngineClient(engine_dir, user_dir)
    try:
        client.load((FIXTURES / "titan_2h.xml").read_text(encoding="utf-8"))
        client.eval_item("Ring 1", RING)
    finally:
        client.close()
    assert [_snapshot(d) for d in watched] == before
    assert any(user_dir.iterdir())  # whatever PoB writes landed here
