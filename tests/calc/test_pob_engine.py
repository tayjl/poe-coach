"""Engine-backed tests (`-m pob`): the real PoB2 worker. They skip when the engine is missing."""

import re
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


def _saved(name: str) -> dict[str, float]:
    root = ElementTree.parse(FIXTURES / name).getroot()
    return {el.get("stat"): float(el.get("value", 0)) for el in root.iter("PlayerStat")}


def test_extra_stats_match_the_gui_on_a_build_with_requirements(engine_copy):
    """titan_2h.xml was moved to tree 1_0, so only the unedited 0_5 build matches its saved
    values."""
    from poecoach.calc.engine import EngineClient
    from poecoach.engine.manager import LegacyTreeError

    manager = engine_copy
    try:
        manager.install_legacy_tree()
    except LegacyTreeError as e:
        pytest.skip(f"cannot reach the release asset: {e}")
    xml = (FIXTURES / "titan_2h_tree05.xml").read_text(encoding="utf-8")
    client = EngineClient(manager.version_dir(manager.status().active_version), manager.root / "u")
    try:
        stats = client.load(xml)
    finally:
        client.close()
    saved = _saved("titan_2h_tree05.xml")
    assert (stats["ReqDex"], stats["Dex"]) == (35, 33)
    for key in (
        "PhysicalMaximumHitTaken",
        "FireMaximumHitTaken",
        "ColdMaximumHitTaken",
        "LightningMaximumHitTaken",
        "ChaosMaximumHitTaken",
        "Armour",
        "Evasion",
        "EffectiveBlockChance",
        "PhysicalDamageReduction",
        "HitChance",
        "ReqStr",
        "ReqInt",
    ):
        assert stats[key] == pytest.approx(saved[key], rel=0.02), key
    # An attack: AverageHit comes from the one weapon hand. With PoB's HitSpeed it gives TotalDPS.
    per_second = stats["AverageHit"] * stats["HitChance"] / 100 * stats["HitRate"]
    assert per_second == pytest.approx(stats["TotalDPS"], rel=0.001)


def test_extra_stats_of_a_spell_build(load_fixture):
    stats = load_fixture("jane_lich.xml")
    saved = _saved("jane_lich.xml")
    for key in ("FireMaximumHitTaken", "Armour", "Evasion", "ReqDex", "ReqInt"):
        assert stats[key] == pytest.approx(saved[key], rel=0.01), key
    # Soul Extraction is damage over time only: no hit, so no average, rate or chance.
    assert not {"AverageHit", "HitRate", "HitChance"} & stats.keys()
    assert "unlimited" not in stats


def _only_skill(xml: str, name: str, skill_id: str, gem: str, variant: str) -> str:
    """The build with its first skill group replaced by one gem and made the main skill."""
    group = (
        '<Skill mainActiveSkill="1" mainActiveSkillCalcs="1" enabled="true">'
        f'<Gem nameSpec="{name}" level="19" skillId="{skill_id}" '
        f'gemId="Metadata/Items/Gems/{gem}" variantId="{variant}" quality="0" count="1" '
        'enableGlobal1="true" enableGlobal2="true" enabled="true"/></Skill>'
    )
    xml = re.sub(r"<Skill .*</Skill>", lambda _: group, xml, count=1, flags=re.S)
    return xml.replace('mainSocketGroup="3"', 'mainSocketGroup="1"', 1)


@pytest.mark.parametrize("skill", ["Skeletal Warrior", "Skeletal Sniper", "Berserk"])
def test_a_skill_that_does_not_hit_has_no_average_hit(pob_client, skill):
    xml = (FIXTURES / "titan_2h.xml").read_text(encoding="utf-8")
    if skill == "Berserk":
        xml = xml.replace('mainSocketGroup="3"', 'mainSocketGroup="4"', 1)
    elif skill == "Skeletal Warrior":
        xml = _only_skill(
            xml,
            skill,
            "SummonSkeletalWarriorsPlayer",
            "SkillGemSkeletalWarriorWeaponSkill",
            "SkeletalWarrior",
        )
    else:
        xml = _only_skill(
            xml,
            skill,
            "SummonSkeletalSnipersPlayer",
            "SkillGemSkeletalWarrior",
            "SkeletalSniper",
        )
    stats = pob_client.load(xml)
    assert not {"AverageHit", "HitRate", "HitChance"} & stats.keys()


def test_titan_loads_with_real_numbers(pob_client, load_fixture):
    stats = load_fixture("titan_2h.xml")
    assert pob_client.version["pob"]
    assert stats["Life"] > 1000
    assert stats["TotalEHP"] > stats["Life"]
    assert stats["CombinedDPS"] > 0
    assert stats["showAverage"] == 0
    assert stats["dps"] == stats["CombinedDPS"]
    again = pob_client.stats()
    skip = ("loaded", "items", "weapon_set")  # only load answers with these
    kept = {k: v for k, v in stats.items() if k not in skip}
    assert again == kept | {"groups": again["groups"]}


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
    # A bow is not a kind of weapon this build holds its tower shield with: the shield goes.
    load_fixture("titan_2h.xml")
    bow = "Rarity: NORMAL\nCrude Bow\nItem Level: 1"
    res = pob_client.eval_item("Weapon 1", bow)
    both = pob_client.eval_item("Weapon 1", "", swaps=[("Weapon 1", bow), ("Weapon 2", None)])
    assert res["after"]["TotalEHP"] == both["after"]["TotalEHP"] < res["before"]["TotalEHP"]


def test_another_maul_keeps_the_shield_the_build_holds_with_one(pob_client, load_fixture):
    # The save pairs a two-hand mace with a shield, so another maul is compared like for like.
    base = load_fixture("titan_2h.xml")
    hammer = item_text("titan_2h.xml", "9")  # The Hammer of Faith, a Giant Maul
    res = pob_client.eval_item("Weapon 1", hammer)
    assert res["before"]["Life"] == base["Life"]
    assert res["delta"]["CombinedDPS"] != 0
    bare = pob_client.eval_item("Weapon 1", "", swaps=[("Weapon 1", hammer), ("Weapon 2", None)])
    assert res["after"]["TotalEHP"] > bare["after"]["TotalEHP"]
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
    assert pob_client._proc is proc and proc.poll() is None
    with pytest.raises(EngineError):
        pob_client.load("this is not a PoB build")
    assert proc.poll() is not None  # a failed load may poison the worker, so it is replaced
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


def test_build_with_a_kalguur_timeless_jewel_loads(load_fixture):
    """PoB's tree view has no ring art for this jewel on tree 1_0 and errors when drawn."""
    stats = load_fixture("timeless_kalguur.xml")
    assert stats["Life"] > 0
    assert stats.get("dps") is None  # no skills in the trimmed build: unknown, not 0


def test_load_gives_each_worn_items_own_numbers(load_fixture):
    items = load_fixture("titan_2h.xml")["items"]
    weapon, body = items["Weapon 1"]["weapon"], items["Body Armour"]["armour"]
    assert weapon["TotalDPS"] > 0 and weapon["PhysicalMax"] > weapon["PhysicalMin"] > 0
    assert weapon["AttackRate"] > 0 and weapon["CritChance"] > 0
    assert items["Weapon 1"]["level"] > 0
    assert body["Armour"] > 1000
