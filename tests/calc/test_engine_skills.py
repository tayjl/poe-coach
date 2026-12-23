"""Per-skill DPS on the real PoB2 worker (`-m pob`): units, the skill list, and no-number cases."""

import re
import sys
from collections import defaultdict
from pathlib import Path

import pytest
from pobhelpers import FIXTURES, without_spare

from poecoach.calc.compare import compare
from poecoach.calc.engine import ILLEGAL_SLOT, NO_DPS, EngineClient, EngineError
from poecoach.calc.worker import worker
from poecoach.engine.manager import EngineManager
from poecoach.ingest.pobxml import write_build

pytestmark = pytest.mark.pob

WAND = """Rarity: NORMAL
Withered Wand
Item Level: 1"""

MACE = """Rarity: NORMAL
Wooden Club
Item Level: 1"""

# The repo's worker plus one op that returns PoB's own save of the loaded build.
PROBE = """
import sys
from pathlib import Path
from poecoach.calc.worker import worker

src = worker.HEADLESS_LUA.read_text(encoding="utf-8")
op = 'function ops.save() return { xml = main.modes.BUILD:SaveDB("code") } end\\n'
probe = Path(__file__).with_name("headless_probe.lua")
at = src.index("function __rpc(line)")
probe.write_text(src[:at] + op + src[at:], encoding="utf-8", newline="\\n")
worker.HEADLESS_LUA = probe
sys.exit(worker.main())
"""


def _xml(name: str, group: int | None = None, skill: int | None = None) -> str:
    """A fixture, optionally with another main skill."""
    xml = (FIXTURES / name).read_text(encoding="utf-8")
    if group is None:
        return xml
    return write_build(xml, level=None, main_socket_group=group, main_active_skill=skill)


def _by_group(listing: dict) -> dict:
    return {(s["group"], s["index"]): s for s in listing["skills"]}


def _last_node(name: str) -> int:
    return int(re.findall(r' nodes="([\d,]+)"', _xml(name))[0].split(",")[-1])


def test_minion_build_has_a_number_per_minion(pob_client):
    stats = pob_client.load(_xml("minion_skeletons.xml"))
    assert stats["dps_unit"] == "per_minion"
    assert stats["dps"] == pytest.approx(1027.1, rel=0.01)
    listing = pob_client.skills()
    skills = _by_group(listing)
    for key in ((2, 1), (3, 1), (17, 1)):
        assert skills[key]["unit"] == "per_minion"
        assert skills[key]["value"] > 0
    assert skills[(2, 1)]["name"] == "Skeletal Arsonist Minion"
    assert skills[(17, 1)]["granted"] is True
    assert skills[(15, 2)]["triggered"] is True
    assert skills[(4, 1)]["value"] is None and skills[(4, 1)]["unit"] is None
    assert listing["enemy"] == "Pinnacle"


def test_per_use_skill_shows_the_per_use_number(pob_client):
    stats = pob_client.load(_xml("titan_2h.xml", 8))  # Leap Slam
    assert stats["showAverage"] == 1
    assert stats["dps_unit"] == "per_use"
    assert stats["dps"] == stats["CombinedDPS"] == pytest.approx(5996, rel=0.01)


@pytest.mark.parametrize("name", ["minion_skeletons.xml", "titan_2h.xml"])
def test_each_listed_number_equals_the_number_after_switching(pob_client, name):
    pob_client.load(_xml(name))
    listed = pob_client.skills()["skills"]
    assert any(s["value"] for s in listed)
    for s in listed:
        stats = pob_client.load(_xml(name, s["group"], s["index"]))
        label = f"{s['group']},{s['index']} {s['name']}"
        if s["value"] is None:
            assert stats.get("dps") is None, label
        else:
            assert stats["dps_unit"] == s["unit"], label
            assert stats["dps"] == pytest.approx(s["value"], rel=1e-6), label


def test_listing_leaves_the_saved_xml_and_stats_alone(tmp_path):
    manager = EngineManager()
    status = manager.status()
    if status.state not in ("ready", "update_available") or not status.active_version:
        pytest.skip(f"PoB engine not installed (state: {status.state})")
    launcher = tmp_path / "probe_worker.py"
    launcher.write_text(PROBE, encoding="utf-8")
    command = [sys.executable, str(launcher)]
    command += ["--engine", str(manager.version_dir(status.active_version))]
    command += ["--user", str(tmp_path / "user")]
    assert worker.HEADLESS_LUA == Path(worker.__file__).with_name("headless.lua")
    client = EngineClient(command=command)
    try:
        client.load(_xml("titan_2h.xml"))
        stats = client.stats()
        saved = client._op({"op": "save"})["xml"]
        first = client.skills()
        assert client._op({"op": "save"})["xml"] == saved
        assert client.stats() == stats
        assert client.skills() == first
    finally:
        client.close()


def test_only_groups_of_the_save_are_listed(pob_client):
    xml = _xml("titan_2h.xml")
    pob_client.load(xml)
    listed = {s["group"] for s in pob_client.skills()["skills"]}
    groups = xml.count("<Skill ")
    assert listed and max(listed) <= groups

    # A wand grants its own skill in a new group, which the save does not have.
    start = xml.index("<Skill ")
    end = xml.rindex("</Skill>") + len("</Skill>")
    one = xml[:start] + xml[start:end].split("</Skill>")[0] + "</Skill>" + xml[end:]
    pob_client.load(write_build(one, level=None, main_socket_group=1))
    assert {s["group"] for s in pob_client.skills()["skills"]} <= {1}


def test_item_check_adds_extras_in_their_own_unit(pob_client):
    pob_client.load(_xml("titan_2h.xml"))
    res = pob_client.eval_item("Weapon 1", MACE, extras=[(8, 1), (4, 1)])
    leap, berserk = res["extras"]
    assert (leap["group"], leap["index"]) == (8, 1)
    assert leap["dps_pct"] < 0  # a level 1 mace in place of the great hammer
    assert berserk["dps_pct"] is None
    assert "extras" not in pob_client.eval_item("Weapon 1", MACE)


def test_compare_leaves_out_an_illegal_slot():
    class Client:
        def eval_item(self, slot, text):
            if slot == "Ring 1":
                raise EngineError("this item cannot go in Ring 1", ILLEGAL_SLOT)
            zero = defaultdict(float)
            return {"before": zero, "after": zero, "delta": zero}

    assert [d.slot for d in compare(Client(), "item", ["Ring 1", "Ring 2"])] == ["Ring 2"]
    with pytest.raises(EngineError, match="cannot go in"):
        compare(Client(), "item", ["Ring 1"])


def test_good_build_loads_after_a_bad_one(pob_client):
    with pytest.raises(EngineError):
        pob_client.load(_xml("guide_stage_sets.xml"))
    assert pob_client.load(_xml("jane_lich.xml"))["dps_unit"] == "dot"


def test_main_skill_without_a_number_raises_instead_of_zero_percent(pob_client):
    stats = pob_client.load(_xml("jane_lich.xml", 4))  # Blasphemy
    assert stats.get("dps") is None and stats.get("dps_unit") is None
    with pytest.raises(EngineError, match=NO_DPS):
        pob_client.eval_item("Ring 1", "Rarity: NORMAL\nIron Ring")
    with pytest.raises(EngineError, match=NO_DPS):
        pob_client.eval_nodes(remove=[_last_node("jane_lich.xml")])
    with pytest.raises(EngineError, match=NO_DPS):
        compare(pob_client, "Rarity: NORMAL\nIron Ring", ["Ring 1", "Ring 2"])


def test_number_lost_with_the_new_item_is_a_stop_not_a_zero(pob_client):
    pob_client.load(without_spare(_xml("titan_2h.xml")))  # Earthshatter needs a mace
    res = pob_client.eval_item("Weapon 1", WAND)
    assert "dps" not in res["delta"] and "dps" not in res["after"]
    assert res["stops"] == ["Earthshatter"]
