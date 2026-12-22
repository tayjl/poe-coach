"""S5c item glance: grouped number chips (core/glance.py)."""

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from poecoach.core.glance import DETAIL_OTHER, GLANCE_CHIPS, glance
from poecoach.core.services import Glance, SlotView, item_glance_text, item_stats
from poecoach.core.services import glance as services_glance
from poecoach.ingest.itemtext import Mod, ParsedItem, parse_item
from poecoach.ingest.pobitem import normalise_pob_item

FIX = Path(__file__).parent.parent / "fixtures"
COLOURS = {"fire", "cold", "lightning", "chaos", "life", "es", "neutral"}


def _titan() -> dict[str, ParsedItem]:
    root = ET.parse(FIX / "pob" / "titan_2h.xml").getroot()
    items = {i.get("id"): i.text or "" for i in root.iter("Item")}
    out: dict[str, ParsedItem] = {}
    for s in root.iter("Slot"):
        iid = s.get("itemId")
        if iid and iid != "0":
            p = parse_item(normalise_pob_item(items[iid].strip()))
            assert isinstance(p, ParsedItem)
            out[s.get("name") or ""] = p
    return out


def _item(*lines: str, slot: str | None = "body") -> ParsedItem:
    return ParsedItem(
        None, "Rare", "x", None, slot, explicits=tuple(Mod(t, None, ()) for t in lines)
    )


def _fixture(prefix: str) -> ParsedItem:
    path = next((FIX / "items").glob(f"{prefix}*.txt"))
    p = parse_item(path.read_text(encoding="utf-8"))
    assert isinstance(p, ParsedItem)
    return p


def _gear(items: dict[str, ParsedItem]) -> dict[str, ParsedItem]:
    return {k: v for k, v in items.items() if not k.startswith(("Flask", "Charm"))}


def test_services_reexports_glance():
    assert services_glance is glance and Glance is type(glance(_item()))


@pytest.mark.parametrize("slot", sorted(_titan()))
def test_titan_slot_glance_budget(slot):
    g = glance(_titan()[slot])
    assert len(g.shown) <= GLANCE_CHIPS
    assert g.more == len(g.chips) - len(g.shown) + len(g.other) + len(g.bonded)
    assert len(g.chips) + len(g.detail_other) <= 14
    for c in g.chips:
        assert len(c.label.split()) <= 2, c
        assert c.colour in COLOURS and c.full_label and c.value[0] in "+\u2212"


def test_titan_slots_known_chips():
    t = _titan()
    body = [c.text for c in glance(t["Body Armour"]).shown]
    assert body == [
        "+178 life",
        "+28% fire",
        "+22% chaos",
        "+268 armour",
        "+110% armour",
        "+31 str",
    ]
    c = glance(t["Body Armour"]).chips[1]
    assert (c.colour, c.category, c.full_label, c.sign) == ("fire", "res", "fire resistance", 1)
    assert [c.colour for c in glance(t["Body Armour"]).shown[:3]] == ["life", "fire", "chaos"]
    assert [c.text for c in glance(t["Belt"]).shown][-1] == "+66 mana"
    assert glance(t["Flask 1"]).chips == ()  # flasks have no chip categories


def test_reduced_attack_speed_is_minus():
    hammer = _titan()["Weapon 1 Swap"]
    g = glance(hammer)
    c = next(c for c in g.chips if c.label == "atk speed")
    assert (c.value, c.sign, c.full_label) == ("\u221210%", -1, "attack speed")
    assert c.accessible == "\u221210% attack speed"
    assert [x.category for x in g.chips[:3]] == [
        "dmg",
        "dmg",
        "speed",
    ]  # weapon: damage, then speed


def test_same_stat_lines_are_summed():
    g = glance(
        _item(
            "+40 to maximum Life",
            "+38 to maximum Life",
            "+10% to Fire Resistance",
            "+20% to Fire and Cold Resistances",
            "+10 to Strength",
            "+5 to Strength",
            "Adds 3 to 5 Fire Damage",
            "Adds 1 to 2 Fire Damage",
            "10% increased Attack Speed",
            "4% reduced Attack Speed",
        )
    )
    assert [c.text for c in g.chips] == [
        "+78 life",
        "+30% fire",
        "+20% cold",
        "+15 str",
        "+6% atk speed",
        "+4\u20137 fire dmg",
    ]
    assert g.other == ()


def test_negative_resist_and_zero_sum():
    g = glance(
        _item(
            "-15% to Fire Resistance",
            "+10% to maximum Life",
            "10% increased Attack Speed",
            "10% reduced Attack Speed",
        )
    )
    assert [(c.value, c.sign) for c in g.chips] == [
        ("\u221215%", -1)
    ]  # life% not matched ("maximum Life" pct needs 'increased')
    assert g.other == ("+10% to maximum Life",)


def test_bonded_never_summed_or_chipped():
    g = glance(_item("+10 to Strength", "Bonded: +10 to Strength"))
    assert [c.text for c in g.chips] == ["+10 str"]
    assert g.bonded == ("Bonded: +10 to Strength",) and g.more == 1
    assert g.detail_other[-1].startswith("Bonded")


def test_detail_other_cap():
    g = glance(_item(*[f"Unknown thing {i}" for i in range(9)]))
    assert len(g.detail_other) == DETAIL_OTHER and g.detail_more == 3 and g.more == 9


@pytest.mark.parametrize("prefix", ["01", "11", "14", "15", "18", "07"])
def test_designer_fixtures(prefix):
    p = _fixture(prefix)
    g = glance(p)
    assert len(g.shown) <= GLANCE_CHIPS and len(g.chips) + len(g.detail_other) <= 14
    assert g.mod_lines >= len(g.other) + len(g.bonded)
    for c in g.chips:
        assert len(c.label.split()) <= 2


def test_designer_fixture_numbers():
    assert [c.text for c in glance(_fixture("18")).shown] == [
        "+52 life",
        "+34 ES",
        "+23% lightning",
        "+31 str",
    ]
    lich = glance(_fixture("07"))
    assert [c.text for c in lich.shown] == ["+104% chaos dmg", "+43 spirit"]
    assert lich.more == 3


def test_titan_coverage(capsys):
    lines = chipped = bonded = 0
    unchipped = []
    for slot, p in _gear(_titan()).items():
        g = glance(p)
        lines += g.mod_lines
        bonded += len(g.bonded)
        chipped += g.mod_lines - len(g.other) - len(g.bonded)
        unchipped += [f"{slot}: {t}" for t in (*g.other, *g.bonded)]
    pct = chipped / lines
    unconditional = chipped / (lines - bonded)
    with capsys.disabled():
        print(
            f"\nglance coverage on titan gear: {chipped}/{lines} = {pct:.1%} "
            f"({unconditional:.1%} without the {bonded} bonded lines)"
        )
        print("\n".join(unchipped))
    assert pct >= 0.727  # the designer's probe: 64 of 88 lines, "73%"
    assert unconditional >= 0.73


# -- the item's own stats ---------------------------------------------------------------------


def test_pob_text_shows_its_mods():
    """PoB gear has no "--------" lines: it used to read as a bare name."""
    root = ET.parse(FIX / "pob" / "titan_2h.xml").getroot()
    body = next(i.text for i in root.iter("Item") if "Dire Curtain" in (i.text or ""))
    assert item_glance_text(body.strip()).chips


def test_in_game_rare_weapon_with_elemental_damage():
    text = (FIX / "items" / "24_bow_rare_copy_runes.txt").read_text(encoding="utf-8")
    got = [c.text for c in item_stats(SlotView("Weapon 1", "Weapon 1", item_text=text)).chips]
    # ((288+534)/2 + (47+92)/2) * 1.27 = 610.2
    assert got == [
        "610 weapon DPS",
        "288\u2013534 phys",
        "47\u201392 fire",
        "8.45% crit",
        "1.27 attacks/s",
        "+20% quality",
    ]


SWORD = "Item Class: One Hand Swords\nRarity: Normal\nBroadsword\n--------\n"
SWORD += "Physical Damage: 6-11\nCritical Hit Chance: 5.00%\nAttacks per Second: 1.55\n"
SWORD += "--------\nRequires: Level 5\n--------\nItem Level: 3"
POB_SWORD = "Rarity: NORMAL\nBroadsword\nQuality: 0\nImplicits: 0"


def _view(text, source="pob", slot="Weapon 1"):
    return SlotView(slot, slot, name="Broadsword", item_text=text, source=source)


def _texts(stats):
    return [c.text for c in stats.chips]


def test_a_normal_sword_from_the_game_is_not_just_a_name():
    got = item_stats(_view(SWORD, "captured"))
    assert _texts(got) == ["13 weapon DPS", "6\u201311 phys", "5% crit", "1.55 attacks/s"]
    assert got.level == 5 and not got.waiting


def test_a_normal_sword_from_pob():
    values = {"level": 5, "weapon": {"TotalDPS": 13.175, "PhysicalMin": 6, "PhysicalMax": 11,
                                     "CritChance": 5, "AttackRate": 1.55}}  # fmt: skip
    got = item_stats(_view(POB_SWORD), values)
    assert _texts(got) == ["13 weapon DPS", "6\u201311 phys", "5% crit", "1.55 attacks/s"]
    assert got.level == 5 and not got.waiting


def test_without_pob_only_what_is_known_is_shown():
    got = item_stats(_view(POB_SWORD.replace("Quality: 0", "Quality: 20")))
    assert got.waiting and _texts(got) == ["+20% quality"] and got.level is None
    # jewellery has no numbers to wait for
    assert not item_stats(_view("Rarity: NORMAL\nGold Ring\nImplicits: 0", slot="Ring 1")).waiting


def test_the_printed_defences_size_the_chips_to_come():
    text = POB_SWORD.replace("Quality: 0", "Armour: 107\nEnergy Shield: 30\nQuality: 20")
    got = item_stats(_view(text, slot="Gloves"))
    assert [c.text for c in got.coming] == ["107 total armour", "30 total ES"]
    assert _texts(got) == ["+20% quality"] and got.expected == 3  # none of them is shown
    assert not item_stats(_view(text, slot="Gloves"), {"armour": {"Armour": 107}}).coming


def test_armour_with_two_defences_and_a_weapon_without_damage():
    body = item_stats(_view(POB_SWORD, slot="Body Armour"), {"armour": {"Armour": 950,
                      "Evasion": 0, "EnergyShield": 210}})  # fmt: skip
    assert _texts(body) == ["950 total armour", "210 total ES"]
    text = "Item Class: Wands\nRarity: Normal\nBone Wand\n--------\nQuality: +10% (augmented)"
    assert _texts(item_stats(_view(text, "captured"))) == ["+10% quality"]
    assert _texts(item_stats(_view(POB_SWORD), {"weapon": {"AttackRate": 1.2}})) == [
        "1.20 attacks/s"
    ]


def test_no_dps_without_attack_speed_and_nothing_for_an_empty_slot():
    text = SWORD.replace("Attacks per Second: 1.55\n", "")
    assert _texts(item_stats(_view(text, "captured"))) == ["6\u201311 phys", "5% crit"]
    assert item_stats(SlotView("Ring 1", "Ring 1")) is None


def _item_fixture(name):
    return (FIX / "items" / name).read_text(encoding="utf-8")


def test_a_sceptre_shows_its_spirit_from_the_game_and_from_pob():
    copied = item_stats(_view(_item_fixture("22_sceptre_rare_advanced.txt"), "captured"))
    assert _texts(copied) == ["152 Spirit"]
    pob = "Rarity: RARE\nChimeric Star\nOmen Sceptre\nSpirit: 183\nQuality: 19\nImplicits: 0"
    assert _texts(item_stats(_view(pob), {"level": 78})) == ["183 Spirit", "+19% quality"]
    assert _texts(item_stats(_view(pob))) == ["183 Spirit", "+19% quality"]


def test_a_crossbow_says_its_reload_time():
    text = _item_fixture("23_crossbow_rare_advanced_runes_corrupted.txt")
    assert "0.93s reload" in _texts(item_stats(_view(text, "captured")))
    values = {"weapon": {"AttackRate": 1.89, "ReloadTime": 0.8512}}
    assert _texts(item_stats(_view(POB_SWORD), values))[-1] == "0.85s reload"
    assert not any("reload" in t for t in _texts(item_stats(_view(SWORD, "captured"))))


def test_pob_with_nothing_for_an_item_says_so_instead_of_waiting():
    got = item_stats(_view(POB_SWORD), {})
    assert got.missing and not got.waiting
    assert not item_stats(_view(POB_SWORD), {"level": 5}).missing
    assert not item_stats(_view("Rarity: NORMAL\nGold Ring", slot="Ring 1"), {}).missing
