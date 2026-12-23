"""Every comparison is a swap the game would allow (decision-engine plan, steps 2 and 4)."""

import xml.etree.ElementTree as ET

import pytest
from calc.pobhelpers import FIXTURES, item_text, without_spare

from poecoach.calc.compare import compare
from poecoach.calc.compose import compose_xml
from poecoach.calc.engine import ILLEGAL_SLOT, WORN_UNKNOWN, EngineError
from poecoach.core.services import _refusal_code
from poecoach.ingest.pobxml import apply_overrides

pytestmark = pytest.mark.pob

ITEMS = FIXTURES.parent / "items"
SCEPTRE = (ITEMS / "22_sceptre_rare_advanced.txt").read_text(encoding="utf-8")
BOW = (ITEMS / "24_bow_rare_copy_runes.txt").read_text(encoding="utf-8")

SHIELD = "Item Class: Shields\nRarity: Normal\nSplintered Tower Shield\n--------\nItem Level: 1\n"
QUIVER = "Item Class: Quivers\nRarity: Normal\nBroadhead Quiver\n--------\nItem Level: 1\n"
FOCUS = "Item Class: Foci\nRarity: Normal\nTwig Focus\n--------\nItem Level: 1\n"


def _worn(fixture: str) -> dict[str, str]:
    """{slot: item text} of the fixture's active item set."""
    items = ET.parse(FIXTURES / fixture).getroot().find("Items")
    active = items.get("activeItemSet")
    (chosen,) = [s for s in items.findall("ItemSet") if s.get("id") == active]
    return {
        slot.get("name"): item_text(fixture, slot.get("itemId"))
        for slot in chosen.findall("Slot")
        if slot.get("itemId") != "0"
    }


@pytest.fixture
def load(pob_client):
    def _load(fixture: str):
        return pob_client.load((FIXTURES / fixture).read_text(encoding="utf-8"))

    return _load


def _unchanged(res: dict) -> None:
    moved = {k: v for k, v in res["delta"].items() if abs(v) > 1e-6}
    assert not moved, moved


@pytest.mark.parametrize("fixture", ["jane_lich.xml", "minion_skeletons.xml", "titan_2h.xml"])
def test_every_worn_item_put_back_changes_nothing(pob_client, load, fixture):
    load(fixture)
    read = []
    for slot, text in _worn(fixture).items():
        try:
            res = pob_client.eval_item(slot, text, full_dps=True)
        except EngineError as e:
            assert str(e) == "unknown item base", (slot, e)
            continue
        read.append(slot)
        _unchanged(res)
    assert len(read) >= 8, read


def test_the_worn_sceptre_is_no_loss(pob_client, load):
    """PoB's own override read it as two-handed and dropped the shield (-44% EHP)."""
    load("minion_skeletons.xml")
    (delta,) = compare(pob_client, _worn("minion_skeletons.xml")["Weapon 1"], ["Weapon 1"])
    assert (delta.dps_pct, delta.ehp_pct) == (0.0, 0.0)


def test_a_bow_on_titan_stops_the_skill(pob_client):
    titan = (FIXTURES / "titan_2h.xml").read_text(encoding="utf-8")
    pob_client.load(without_spare(titan))
    (delta,) = compare(pob_client, BOW, ["Weapon 1"])
    assert delta.dps_pct is None
    assert delta.stops == ("Earthshatter",) and delta.falls_back is None


def test_a_skill_the_other_weapon_set_can_use_falls_back_to_it(pob_client, load):
    """Titan's spare mace: a fresh load runs Earthshatter from set 2, so nothing stops. What the
    bow asks for still counts, and nothing of the check stays behind."""
    load("titan_2h.xml")
    before = pob_client.stats(recalc=True)
    rows = {r["name"]: (r["group"], r["index"]) for r in pob_client.skills()["skills"]}
    (delta,) = compare(pob_client, BOW, ["Weapon 1"], [rows["Boneshatter"]])
    assert delta.falls_back == ("Earthshatter", 2) and delta.stops == ()
    assert delta.dps_pct == pytest.approx(-45.4, abs=0.1)
    assert delta.extras[0] is not None and delta.extra_stops == ()  # a mace skill too
    assert delta.attributes["dex"] == (7, 135)
    assert pob_client.stats(recalc=True) == before
    for slot, text in _worn("titan_2h.xml").items():
        _unchanged(pob_client.eval_item(slot, text, full_dps=True))


@pytest.mark.parametrize(
    ("main_hand", "offhand"),
    [("08", FOCUS), ("08", SHIELD), ("24", SHIELD)],
    ids=["staff-focus", "staff-shield", "bow-shield"],
)
def test_off_hand_against_a_two_hander_is_refused_and_nothing_stays(
    pob_client, load, main_hand, offhand
):
    load("jane_lich.xml")
    (path,) = ITEMS.glob(f"{main_hand}_*.txt")
    two_hander = path.read_text(encoding="utf-8")
    before = pob_client.stats(recalc=True)
    with pytest.raises(EngineError, match="needs a one-hand weapon") as e:
        pob_client.eval_item(
            "Weapon 1", "", swaps=[("Weapon 1", two_hander), ("Weapon 2", offhand)]
        )
    assert e.value.code == ILLEGAL_SLOT
    assert pob_client.stats(recalc=True) == before
    for slot, text in _worn("jane_lich.xml").items():
        if slot.startswith("Weapon"):
            _unchanged(pob_client.eval_item(slot, text))


def test_a_quiver_beside_a_staff_needs_a_bow(pob_client, load):
    """Not "a one-hand weapon": a wand would not help."""
    load("jane_lich.xml")
    swaps = [("Weapon 1", _item("08")), ("Weapon 2", QUIVER)]
    with pytest.raises(EngineError, match="needs a bow") as e:
        pob_client.eval_item("Weapon 1", "", swaps=swaps)
    assert e.value.code == ILLEGAL_SLOT and _refusal_code(e.value) == "needs_bow"


def test_an_illegal_slot_is_left_out_and_refused_when_it_is_the_only_one(pob_client, load):
    load("minion_skeletons.xml")
    wand = (ITEMS / "06_wand_rare_copy.txt").read_text(encoding="utf-8")
    assert [d.slot for d in compare(pob_client, wand, ["Weapon 1", "Weapon 2"])] == ["Weapon 1"]
    with pytest.raises(EngineError) as e:
        compare(pob_client, wand, ["Weapon 2"])
    assert e.value.code == ILLEGAL_SLOT


def test_emptying_a_slot(pob_client, load):
    load("jane_lich.xml")
    res = pob_client.eval_item("Ring 1", "", swaps=[("Ring 1", None)])
    assert res["after"]["TotalEHP"] != res["before"]["TotalEHP"]
    assert res["item"]["new"]["level"] == 0
    _unchanged(pob_client.eval_item("Ring 1", _worn("jane_lich.xml")["Ring 1"]))


def test_new_facts_arrive(pob_client, load):
    load("jane_lich.xml")
    strength_body = item_text("titan_2h.xml", "7")
    (delta,) = compare(pob_client, strength_body, ["Body Armour"])
    print("attributes", delta.attributes, "spirit", delta.spirit, "level", delta.required_level)
    assert delta.attributes["str"][1] - delta.attributes["str"][0] > 0
    assert delta.spirit[1] > delta.spirit[0]
    assert delta.movement_pct is not None
    assert all(None not in v for v in delta.measured.values()), delta.measured
    assert delta.new_unread is not None and delta.worn_conditions is not None


def test_conditions_unread_lines_and_level(pob_client, load):
    load("jane_lich.xml")
    ring = (
        "Item Class: Rings\nRarity: Rare\nDoom Loop\nIron Ring\n--------\n"
        "Requires: Level 60\n--------\nItem Level: 70\n--------\n"
        "20% increased Damage while on Low Life\n"
        "Your Skills hum a little tune\n"
    )
    (delta,) = compare(pob_client, ring, ["Ring 1"])
    assert delta.new_conditions == ("LowLife",)
    assert delta.new_unread == ("Your Skills hum a little tune",)
    assert delta.required_level == 60
    assert delta.stops == ()


def test_minion_limit(pob_client, load):
    load("minion_skeletons.xml")
    (delta,) = compare(pob_client, _worn("minion_skeletons.xml")["Ring 1"], ["Ring 1"])
    print("minion_limit", delta.minion_limit, "measured", delta.measured)
    assert delta.minion_limit is None  # skeletons: Spirit limits them, PoB says 0


# -- the decision-engine review's cases -------------------------------------------------------


def _with(fixture: str, items: dict[str, str]) -> str:
    return apply_overrides((FIXTURES / fixture).read_text(encoding="utf-8"), items)


def _item(number: str) -> str:
    (path,) = ITEMS.glob(f"{number}_*.txt")
    return path.read_text(encoding="utf-8")


NUMBERS = ("TotalEHP", "Life", "EnergyShield", "LightningResist", "ColdResist", "dps")


@pytest.mark.parametrize(
    ("fixture", "slot"),
    [("jane_lich.xml", "Weapon 1"), ("jane_lich.xml", "Weapon 2"),
     ("minion_skeletons.xml", "Weapon 2")],
)  # fmt: skip
def test_a_granted_skill_is_in_the_swap_and_gone_afterwards(pob_client, load, fixture, slot):
    fresh = pob_client.load(_with(fixture, {slot: SCEPTRE}))
    load(fixture)
    before = pob_client.stats(recalc=True)
    after = pob_client.eval_item(slot, SCEPTRE)["after"]
    for key in NUMBERS:
        assert after[key] == pytest.approx(fresh[key], rel=1e-9), key
    assert pob_client.stats(recalc=True) == before  # the groups too: nothing left behind
    _unchanged(pob_client.eval_item("Ring 1", _worn(fixture)["Ring 1"], full_dps=True))


def test_a_granted_skill_the_swap_takes_away_is_named(pob_client, load):
    load("jane_lich.xml")
    (delta,) = compare(pob_client, _item("07"), ["Weapon 1"])
    assert delta.lost_grants == ("Mana Drain",)
    assert delta.emptied == ("Weapon 2",)


def test_both_readings_of_a_strength_shortfall(pob_client, load):
    load("jane_lich.xml")
    (delta,) = compare(pob_client, item_text("titan_2h.xml", "7"), ["Body Armour"])
    assert delta.attributes["str"] == (0, 71)
    assert delta.attributes_unaided["str"] == (0, 102)


def test_the_weapon_set_is_the_main_skills(pob_client, load):
    assert load("jane_lich.xml")["weapon_set"] == 1
    jane = (FIXTURES / "jane_lich.xml").read_text(encoding="utf-8")
    second = jane.replace('set1="true"', 'set1="false"')
    assert pob_client.load(second)["weapon_set"] == 2


def test_a_copied_staff_leaves_the_saved_off_hand_out(pob_client, load):
    jane = (FIXTURES / "jane_lich.xml").read_text(encoding="utf-8")
    xml = compose_xml(base_xml=jane, items={"Weapon 1": _item("08")})
    res = pob_client.load(xml)
    assert res["ignored"] == ["Weapon 2"]
    with pytest.raises(EngineError) as e:
        pob_client.eval_item("Weapon 2", _item("09"))
    assert e.value.code == ILLEGAL_SLOT
    delta = pob_client.eval_item("Ring 1", _worn("jane_lich.xml")["Ring 1"])
    assert delta["ignored"] == ["Weapon 2"]


def test_a_copied_maul_keeps_the_titans_shield(pob_client, load):
    titan = (FIXTURES / "titan_2h.xml").read_text(encoding="utf-8")
    xml = compose_xml(base_xml=titan, items={"Weapon 1": _item("21")})
    res = pob_client.load(xml)
    assert "ignored" not in res
    (delta,) = compare(pob_client, _item("21"), ["Weapon 1"])
    assert delta.emptied == () and delta.ehp_pct == 0.0


def test_cached_extra_numbers_die_with_the_loaded_build(pob_client, load):
    jane = (FIXTURES / "jane_lich.xml").read_text(encoding="utf-8")
    ring = _worn("jane_lich.xml")["Ring 1"]

    def put_back(slot: str, text: str) -> list:
        """Soul Extraction's change with `text`, already worn, put back into `slot`."""
        (row,) = [r for r in pob_client.skills()["skills"] if r["name"] == "Soul Extraction"]
        res = pob_client.eval_item(slot, text, extras=[(row["group"], row["index"])])
        return [x["dps_pct"] for x in res["extras"]]

    load("jane_lich.xml")
    assert put_back("Ring 1", ring) == [0]
    # other gear: a number kept from the build above would not give 0 %
    pob_client.load(apply_overrides(jane, {"Weapon 1": _item("06")}))
    assert put_back("Weapon 1", _item("06")) == [0]


# -- skills a weapon grants, and what PoB left out (review of 2026-12-23) ----------------------

SUPPORTS = (
    '<Gem enableGlobal1="true" enableGlobal2="true" enabled="true" level="1" quality="0" count="1"'
    ' gemId="Metadata/Items/Gems/SupportGemControlledDestruction" nameSpec="Controlled Destruction"'
    ' skillId="SupportControlledDestructionPlayer" variantId="ControlledDestructionSupport"/>'
)
UNKNOWN_RING = (
    "Item Class: Rings\nRarity: Rare\nDoom Loop\nZorbium Ring\n--------\nItem Level: 70\n"
    "--------\n+80 to maximum Life\n"
)


def _wand(level: int, spell: int, name: str) -> str:
    return (
        f"Item Class: Wands\nRarity: Rare\n{name}\nWithered Wand\n--------\nRequires: Level 20\n"
        f"--------\nItem Level: 41\n--------\nGrants Skill: Level {level} Chaos Bolt\n--------\n"
        f"{spell}% increased Spell Damage"
    )


WEAK, GOOD = _wand(5, 10, "Weak Song"), _wand(14, 90, "Good Song")
STRONG = _wand(14, 140, "Strong Song")


def _chaos_bolt(client, items: dict[str, str], gems: str = "") -> str:
    """Jane with those wands and the Chaos Bolt of the one in Weapon 1 as her main skill."""
    xml = _with("jane_lich.xml", items)
    client.load(xml)
    groups = []
    for slot in items:
        source = next(
            g.split("|")[0]
            for g in client.stats(recalc=True)["groups"]
            if g.endswith("|WeaponGrantedChaosboltPlayer")
            and items[slot].splitlines()[2] in g.split("|")[0]
        )
        first = slot == "Weapon 1"
        groups.append(
            f'<Skill enabled="true" label="" mainActiveSkill="1" mainActiveSkillCalcs="1"'
            f' set1="{str(first).lower()}" set2="{str(not first).lower()}" set3="false"'
            f' slot="{slot}" source="{source}"><Gem enableGlobal1="true" enableGlobal2="true"'
            f' enabled="true" level="12" nameSpec="Chaos Bolt" quality="0" count="1"'
            f' skillId="WeaponGrantedChaosboltPlayer"/>{gems if first else ""}</Skill>'
        )
    head, found, tail = xml.partition("<SkillSet")
    tag, _, rest = tail.partition(">")
    assert found
    xml = head + found + tag + ">" + "".join(groups) + rest
    out = xml.replace('mainSocketGroup="3"', 'mainSocketGroup="1"')
    assert out != xml
    return out


def test_a_granted_main_skill_keeps_its_supports_across_wands(pob_client):
    xml = _chaos_bolt(pob_client, {"Weapon 1": GOOD}, SUPPORTS)
    worn = pob_client.load(xml)
    before = pob_client.stats(recalc=True)
    _unchanged(pob_client.eval_item("Weapon 1", GOOD))  # was -28.7% DPS
    (better,) = compare(pob_client, STRONG, ["Weapon 1"])
    assert better.dps_pct > 5 and better.falls_back is None
    assert pob_client.stats(recalc=True) == before
    # "I'm wearing this": the group and its supports follow to the new wand
    fresh = pob_client.load(compose_xml(base_xml=xml, items={"Weapon 1": STRONG}))
    change = (fresh["dps"] / worn["dps"] - 1) * 100
    assert change == pytest.approx(better.dps_pct, abs=0.01)


@pytest.mark.parametrize(("first", "second"), [(WEAK, GOOD), (GOOD, WEAK)])
def test_a_wand_that_grants_the_main_skill_too_is_measured_itself(pob_client, first, second):
    xml = _chaos_bolt(pob_client, {"Weapon 1": first, "Weapon 1 Swap": second})
    pob_client.load(xml)
    (delta,) = compare(pob_client, STRONG, ["Weapon 1"])
    assert delta.falls_back is None and delta.dps_pct > 0
    (bow,) = compare(pob_client, BOW, ["Weapon 1"])  # only the other set grants it now
    assert bow.falls_back == ("Chaos Bolt", 2)
    assert bow.attributes["dex"][1] > 100  # what the bow asks for still shows


def _titan_default_attack() -> str:
    """Titan hitting with the weapon itself: a weak mace in set 1, his own in set 2."""
    titan = (FIXTURES / "titan_2h.xml").read_text(encoding="utf-8")
    out = titan.replace('mainSocketGroup="3"', 'mainSocketGroup="1"').replace(
        '<Slot itemId="5" itemPbURL="" name="Weapon 2"/>', ""
    )
    assert out.count("mainSocketGroup") == titan.count("mainSocketGroup") and out != titan
    mace = _worn("titan_2h.xml")["Weapon 1"]
    return apply_overrides(out, {"Weapon 1": _item("21"), "Weapon 1 Swap": mace})


@pytest.mark.parametrize(
    "number", ["23", "24", "06", "22"], ids=["crossbow", "bow", "wand", "sceptre"]
)
def test_a_weapon_that_loses_the_default_attack_falls_back_to_the_other_set(pob_client, number):
    """Was "+706% DPS over your Weapon 1": the other set's mace, credited to the new weapon."""
    pob_client.load(_titan_default_attack())
    before = pob_client.stats(recalc=True)
    (delta,) = compare(pob_client, _item(number), ["Weapon 1"])
    assert delta.falls_back == ("Mace Strike", 2) and delta.stops == ()
    assert pob_client.stats(recalc=True) == before


def test_the_fallback_number_is_the_same_skills(pob_client):
    """Was Earthshatter's number under Mace Strike's name."""
    titan = (FIXTURES / "titan_2h.xml").read_text(encoding="utf-8")
    titan = titan.replace('mainSocketGroup="3"', 'mainSocketGroup="1"')
    pob_client.load(titan)
    (delta,) = compare(pob_client, BOW, ["Weapon 1"])
    assert delta.falls_back == ("Mace Strike", 2)
    assert delta.dps_pct == pytest.approx(-70.2, abs=0.1)


def test_an_extra_skill_that_moves_to_the_other_set_is_marked(pob_client):
    """Was Boneshatter +3380% from a wand."""
    pob_client.load(_titan_default_attack())
    rows = {r["name"]: (r["group"], r["index"]) for r in pob_client.skills()["skills"]}
    (delta,) = compare(pob_client, _item("06"), ["Weapon 1"], [rows["Boneshatter"]])
    assert delta.extra_falls_back == (2,)
    (ring,) = compare(pob_client, _item("02"), ["Ring 1"], [rows["Boneshatter"]])
    assert ring.extra_falls_back == (None,)


def test_an_off_hand_pob_drops_while_loading_is_reported(pob_client):
    """A saved bow and quiver, then a copied wand: a shield is compared with an empty hand."""
    quiver = (
        "Item Class: Quivers\nRarity: Rare\nOld Quiver\nBroadhead Quiver\n--------\n"
        "Item Level: 20\n--------\n+50 to maximum Life"
    )
    save = _with("jane_lich.xml", {"Weapon 1": BOW, "Weapon 2": quiver})
    res = pob_client.load(compose_xml(base_xml=save, items={"Weapon 1": _item("06")}))
    assert res["ignored"] == ["Weapon 2"]
    (delta,) = compare(pob_client, SHIELD, ["Weapon 2"])
    assert delta.ignored == ("Weapon 2",)


def test_a_worn_item_pob_does_not_know_is_never_compared_with(pob_client):
    """PoB counts it as an empty slot, so anything would look better."""
    res = pob_client.load(_with("jane_lich.xml", {"Ring 1": UNKNOWN_RING}))
    assert res["ignored"] == ["Ring 1"]
    (only,) = compare(pob_client, _item("02"), ["Ring 1", "Ring 2"])
    assert only.slot == "Ring 2" and only.ignored == ("Ring 1",)
    with pytest.raises(EngineError) as e:
        compare(pob_client, _item("02"), ["Ring 1"])
    assert e.value.code == WORN_UNKNOWN
