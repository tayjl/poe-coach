"""The decision engine's proof that needs no people (decision-engine plan, section 8 and step 3).

Cases whose answer is known from logic or from Path of Building itself, on the three build
fixtures that load with gear and a DPS number. The cases are in tests/fixtures/verdicts/
(logic_*.json, s10_*.json). "Today" is compare -> best -> decide, what the app runs now;
"answer" is verdict/answer.py, not wired into the app yet. Run with -s to see the table of
plan 8.2. Nothing here says how often the answers are right for players.
"""

import dataclasses
import hashlib
import json
import math
import random
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from xml.sax.saxutils import escape

import pytest
from calc.pobhelpers import FIXTURES, item_text

from poecoach.calc.compare import THRESHOLD_PCT, best, candidate_slots, compare, weigh
from poecoach.calc.engine import EngineClient, EngineError
from poecoach.calc.worker import worker
from poecoach.core.models import Certainty, GuideRef, Method, Outcome, Verdict, VerdictKind
from poecoach.engine.manager import EngineManager
from poecoach.ingest.itemtext import parse_item
from poecoach.verdict.answer import TUNING, Facts, Resist, SlotFacts, answer
from poecoach.verdict.decide import decide
from poecoach.verdict.worn import match_worn

pytestmark = pytest.mark.pob

ITEMS = FIXTURES.parent / "items"
CASES = FIXTURES.parent / "verdicts"

# (level, plan 1.2 stage) of each usable build. Not usable: bare_jane_lich and guide_two_sets are
# copies of Jane; custom_mods, bare_no_nodes and guide_stage_sets don't load; timeless_kalguur has
# no DPS number; titan_2h_tree05 needs the optional old tree.
BUILDS = {
    "jane_lich": (50, "levelling"),
    "titan_2h": (96, "endgame"),
    "minion_skeletons": (100, "endgame"),
}
SAFE = "jane_lich"  # plan 8.3: the other two are unsafe, logic cases only
GEAR_SLOTS = (
    "Weapon 1",
    "Weapon 2",
    "Helmet",
    "Body Armour",
    "Gloves",
    "Boots",
    "Amulet",
    "Ring 1",
    "Ring 2",
    "Belt",
)
TWO_HANDED = ("Staves", "Quarterstaves", "Bows", "Crossbows", "Two Hand Maces", "Two Hand Swords")
ROUGH = Verdict(kind=VerdictKind.UNKNOWN, method=Method.ROUGH)

SEED = 7
PER_CLASS = 40  # made-up rares per item class


def case(name: str) -> dict:
    return json.loads((CASES / f"{name}.json").read_text(encoding="utf-8"))


def build_xml(name: str) -> str:
    return (FIXTURES / f"{name}.xml").read_text(encoding="utf-8")


def worn_items(name: str) -> dict[str, str]:
    """{slot: item text} of the build's active item set."""
    items = ET.fromstring(build_xml(name)).find("Items")
    (active,) = [s for s in items.findall("ItemSet") if s.get("id") == items.get("activeItemSet")]
    return {
        s.get("name"): item_text(f"{name}.xml", s.get("itemId"))
        for s in active.findall("Slot")
        if s.get("itemId") != "0"
    }


def slots_of(text: str) -> tuple[str, ...]:
    """The slots the app would try, as Services does."""
    return candidate_slots(parse_item(text).item_class) or match_worn(text, {}).candidate_slots[:1]


def gear_files() -> list[str]:
    """Every gear fixture, unidentified ones included."""
    return sorted(p.stem for p in ITEMS.glob("[0-2]*.txt") if int(p.name[:2]) <= 24)


def text_of(name: str) -> str:
    return (ITEMS / f"{name}.txt").read_text(encoding="utf-8")


# -- engine ------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def engine_dir():
    manager = EngineManager()
    status = manager.status()
    if status.state not in ("ready", "update_available") or not status.active_version:
        pytest.skip(f"PoB engine not installed (state: {status.state})")
    return manager.version_dir(status.active_version)


@pytest.fixture(scope="module")
def client(engine_dir, tmp_path_factory):
    client = EngineClient(engine_dir, tmp_path_factory.mktemp("engine-user"))
    yield client
    client.close()


@pytest.fixture(scope="module")
def tally():
    """What the tests counted; printed as the 'no people' rows when the module is done."""
    t: dict = {"logic": Counter(), "slow": Counter()}
    yield t
    out = ["", "=== plan 8.2, rows that need no people (not a claim about accuracy) ==="]
    for label, key in (("logic cases", "logic"), ("slow path = fast path", "slow")):
        passed, total = t[key]["pass"], t[key]["pass"] + t[key]["fail"]
        out.append(f"{label} (bar 100%): {passed}/{total}")
    out += t.get("rows", [])
    print("\n".join(out))


def count(tally: dict, key: str, ok: bool) -> None:
    tally[key]["pass" if ok else "fail"] += 1


# -- the two paths -----------------------------------------------------------------------------


def today(client, text, level, *, guide=None, replaces=None):
    """What the app does now: (verdict or None without PoB numbers, the slot's delta, all)."""
    deltas = compare(client, text, slots_of(text))
    delta = best(deltas)
    verdict = decide(
        parse_item(text),
        ROUGH,
        guide=guide,
        unique=None,
        delta=delta,
        level=level,
        replaces=replaces,
    )
    return verdict, delta, deltas


def slot_facts(d, worn_pick=None) -> SlotFacts:
    return SlotFacts(
        d.slot,
        d.dps_pct,
        d.ehp_pct,
        movement_pct=d.movement_pct,
        stops=d.stops,
        attributes=d.attributes,
        spirit=d.spirit,
        resists={
            e.lower(): Resist(d.resists_before[e], v, d.resists_before[e] + d.resist_gap_before[e])
            for e, v in d.resists.items()
        },
        measured=d.measured,
        extras={},
        worn_unread=d.worn_unread,
        worn_conditions=d.worn_conditions,
        worn_guide_pick=worn_pick,
        lost_grants=(),
    )


def facts_for(character, text, deltas, *, guide=None, worn_pick=None) -> Facts:
    """The inputs step 5 will gather. Assumed here: gear is current, runes and quality are even,
    calibration matches and no extra skill is chosen (all of these only ever rule out Sure)."""
    level, stage = BUILDS[character]
    item = parse_item(text)
    first = deltas[0] if deltas else None
    return Facts(
        tuple(slot_facts(d, worn_pick) for d in deltas),
        stage=stage,
        main_skill=next((d.stops[0] for d in deltas if d.stops), "main skill"),
        base_has_dps=True,
        level=level,
        required_level=item.requirements.get("level") or (first and first.required_level) or 0,
        gear_level=level,
        calibration_mismatch=False,
        unidentified=item.unidentified,
        unique=item.rarity.upper() == "UNIQUE",
        corrupted=item.corrupted,
        guide=guide,
        new_unread=first and first.new_unread,
        new_conditions=first and first.new_conditions,
        empty_sockets=False,
        lower_quality=False,
        grants=first and first.grants,
    )


# -- logic: the same item ----------------------------------------------------------------------


def put_back(client, character) -> tuple[dict[str, tuple], list[str]]:
    """({slot: (dps%, ehp%)} of each worn item put back, slots PoB cannot read)."""
    client.load(build_xml(character))
    numbers, unknown = {}, []
    for slot, text in worn_items(character).items():
        try:
            (d,) = compare(client, text, [slot])
        except EngineError as e:
            assert str(e) == "unknown item base", (slot, e)
            unknown.append(slot)
            continue
        numbers[slot] = (d.dps_pct, d.ehp_pct)
    return numbers, unknown


def moved(numbers: dict[str, tuple]) -> dict[str, tuple]:
    return {s: n for s, n in numbers.items() if n != (0.0, 0.0)}


@pytest.mark.parametrize("character", BUILDS)
def test_same_item_changes_nothing(client, tally, character):
    expected = case("logic_same_item")["expected"]
    numbers, unknown = put_back(client, character)
    for n in numbers.values():
        count(tally, "logic", n == (0.0, 0.0))
    print(f"\n{character}: {len(numbers)} worn items put back, PoB cannot read {unknown}")
    assert len(numbers) >= expected["min_read"][character]
    if character == "minion_skeletons":
        assert sorted(unknown) == ["Body Armour", "Boots", "Gloves", "Helmet"]
    assert not moved(numbers)


# The behaviour before plan step 2: PoB's own one-slot override instead of the real swap.
OLD_SWAP = """
withSwaps = function(swaps, fn)
    local real = calcFunc
    calcFunc = function(_, full)
        return real({ repSlotName = swaps[1].slot, repItem = swaps[1].item }, full)
    end
    local ok, err = pcall(fn)
    calcFunc = real
    if not ok then error(err, 0) end
    return {}
end
"""


def test_same_sceptre_case_fails_with_the_old_swap(engine_dir, tmp_path):
    source = worker.HEADLESS_LUA.read_text(encoding="utf-8")
    at = source.index("function __rpc(line)")
    lua = tmp_path / "headless_old.lua"
    lua.write_text(source[:at] + OLD_SWAP + source[at:], encoding="utf-8")
    script = tmp_path / "old_worker.py"
    script.write_text(
        "import sys\nfrom pathlib import Path\nfrom poecoach.calc.worker import worker\n"
        f"worker.HEADLESS_LUA = Path({str(lua)!r})\nsys.exit(worker.main())\n",
        encoding="utf-8",
    )
    old = EngineClient(
        command=[sys.executable, str(script), "--engine", str(engine_dir), "--user", str(tmp_path)]
    )
    try:
        numbers, _ = put_back(old, "minion_skeletons")
    finally:
        old.close()
    print(f"\nold swap, worn sceptre put back (DPS%, EHP%): {numbers['Weapon 1']}")
    assert moved(numbers), "the same-item check would not notice step 2 being undone"
    assert numbers["Weapon 1"][1] == pytest.approx(-44.2, abs=0.1)


# -- logic: one line less, one line more -------------------------------------------------------


def lines_removed(text: str):
    """(removed line, item text without it) for every mod line that can only help."""
    lines = text.splitlines()
    head = next(i for i, ln in enumerate(lines) if ln.startswith("Implicits:"))
    implicits = int(lines[head].split(":")[1])
    for i in range(head + 1, len(lines)):
        if re.search(r"reduced|Charm Slot|^\{rune\}", lines[i]):
            continue
        out = lines[:i] + lines[i + 1 :]
        if i <= head + implicits:
            out[head] = f"Implicits: {implicits - 1}"
        yield lines[i], "\n".join(out)


def rewrite(name: str, slot: str, text: str, clear_off_hand: bool) -> str:
    """The build XML with `text` worn in `slot`. Edited as text: re-serialising with ElementTree
    changes attribute line breaks, which alone moves titan_2h's EHP.

    For a weapon slot the weapon swap set is emptied too: PoB, loading afresh, moves a skill the
    new weapon can't use onto that set (titan_2h: Earthshatter at 2142 DPS with a wand in hand),
    while a swap judges the active set only."""
    xml = build_xml(name)
    active = ET.fromstring(xml).find("Items").get("activeItemSet")
    found = re.search(rf'<ItemSet\b[^>]*\bid="{active}"[^>]*>.*?</ItemSet>', xml, re.S)
    block = found[0]
    wanted = {slot: "9999"} | ({"Weapon 2": "0"} if clear_off_hand else {})
    if slot.startswith("Weapon"):
        wanted |= {s: "0" for s in ("Weapon 1 Swap", "Weapon 2 Swap") if f'"{s}"' in block}
    for slot_name, item_id in wanted.items():
        tag = re.search(rf'<Slot\b[^>]*\bname="{slot_name}"[^>]*>', block)
        if tag:
            block = block.replace(tag[0], re.sub(r'itemId="\d+"', f'itemId="{item_id}"', tag[0]))
        else:
            add = f'<Slot name="{slot_name}" itemId="{item_id}"/></ItemSet>'
            block = block.replace("</ItemSet>", add)
    xml = xml[: found.start()] + block + xml[found.end() :]
    item = f'<Item id="9999">\n{escape(text)}\n</Item>\n'
    return xml.replace("<ItemSet ", item + "<ItemSet ", 1)


def outcome_of(deltas) -> str:
    d = deltas[0]
    return "worse" if d.dps_pct is None else weigh(d.dps_pct, d.ehp_pct)[0].value


KIND_WORD = {"upgrade": "better", "skip": "worse", "sidegrade": "sidegrade"}


def both_views(client, character, text, slot) -> tuple[str, str, object]:
    """(today's word, answer()'s word, the delta) for `text` against the loaded build."""
    level, _ = BUILDS[character]
    deltas = compare(client, text, [slot])
    verdict = decide(parse_item(text), ROUGH, guide=None, unique=None, delta=deltas[0], level=level)
    word = KIND_WORD.get(verdict.kind.value, verdict.kind.value)
    if verdict.reason_code == "trade_off":
        word = "trade_off"
    return word, answer(facts_for(character, text, deltas)).outcome.value, deltas[0]


@pytest.mark.parametrize("character", BUILDS)
def test_a_line_removed_is_never_better_nor_the_original_worse(client, tally, character):
    expected = case("logic_line_removed")["expected"]
    wrong, seen = [], Counter()
    for slot, text in worn_items(character).items():
        if slot not in GEAR_SLOTS:
            continue
        for line, poorer in lines_removed(text):
            client.load(build_xml(character))
            try:
                now, new, d = both_views(client, character, poorer, slot)
            except EngineError as e:
                assert str(e) == "unknown item base", (slot, e)
                continue
            gained = (d.dps_pct or 0) > 0.5 or d.ehp_pct > 0.5
            bad = now in expected["never"] or new in expected["never"] or gained
            count(tally, "logic", not bad)
            seen[f"removed:{new}"] += 1
            if bad:
                wrong.append((slot, line, "removed", now, new, d.dps_pct, d.ehp_pct))
            if d.dps_pct is None:  # nothing to compare back against
                continue
            client.load(rewrite(character, slot, poorer, False))
            now, new, d = both_views(client, character, text, slot)
            bad = now in expected["reverse_never"] or new in expected["reverse_never"]
            count(tally, "logic", not bad)
            seen[f"put back:{new}"] += 1
            if bad:
                wrong.append((slot, line, "put back", now, new, d.dps_pct, d.ehp_pct))
    print(f"\n{character}: {dict(sorted(seen.items()))}")
    assert seen
    assert not wrong, wrong


@pytest.mark.parametrize("character", BUILDS)
def test_a_line_added_is_never_worse(client, tally, character):
    spec = case("logic_line_added")
    expected = spec["expected"]
    client.load(build_xml(character))
    wrong, seen = [], Counter()
    for slot, text in worn_items(character).items():
        if slot not in GEAR_SLOTS:
            continue
        for line in spec["lines"]:
            try:
                now, new, d = both_views(client, character, f"{text}\n{line}", slot)
            except EngineError as e:
                assert str(e) == "unknown item base", (slot, e)
                continue
            if new == "cant_tell" and "Rarity: UNIQUE" in text:  # unread line, plan 6.2 item 7
                seen["refused unique"] += 1
                continue
            gain = max(d.dps_pct, d.ehp_pct)
            lost = min(d.dps_pct, d.ehp_pct) < -0.5
            bad = lost or now in expected["never"] or new in expected["never"]
            # a gate (Not yet) is not a comparison of the numbers
            if gain >= expected["better_from_pct"]:
                bad = bad or now != "better" or new not in ("better", "not_yet")
            count(tally, "logic", not bad)
            seen[new] += 1
            if bad:
                wrong.append((slot, line, now, new, d.dps_pct, d.ehp_pct))
    print(f"\n{character}: {dict(sorted(seen.items()))}")
    assert seen["better"]
    assert not wrong, wrong


# -- logic: wrong weapon -----------------------------------------------------------------------

WEAPONS = case("logic_wrong_weapon")


@pytest.mark.parametrize("name", WEAPONS["item"])
def test_wrong_weapon_stops_the_skill(client, tally, name):
    expected, character = WEAPONS["expected"], WEAPONS["character"]
    client.load(build_xml(character))
    text = text_of(name)
    deltas = compare(client, text, [WEAPONS["slot"]])
    verdict = decide(
        parse_item(text),
        ROUGH,
        guide=None,
        unique=None,
        delta=deltas[0],
        level=BUILDS[character][0],
    )
    got = answer(facts_for(character, text, deltas))
    ok = (
        deltas[0].stops == (expected["stops"],)
        and verdict.kind.value == expected["kind"]
        and got.outcome.value == expected["outcome"]
    )
    count(tally, "logic", ok)
    assert deltas[0].stops == (expected["stops"],)
    assert verdict.kind.value == expected["kind"], verdict.reason
    assert got.outcome.value == expected["outcome"]


def test_the_right_weapon_class_does_not_stop_the_skill(client, tally):
    client.load(build_xml(WEAPONS["character"]))
    (d,) = compare(client, text_of(WEAPONS["control"]), [WEAPONS["slot"]])
    count(tally, "logic", d.stops == ())
    assert d.stops == ()


# -- slow path = fast path, and swapping back --------------------------------------------------


@pytest.mark.parametrize("character", BUILDS)
def test_slow_path_equals_fast_path_and_swapping_back_mirrors(client, tally, character):
    """PoB by the long way: the item written into the XML and loaded fresh. From that build the
    worn item is put back, which must give the original numbers and never the same verdict."""
    tolerance = case("logic_slow_path")["expected"]["rel_tolerance"]
    worn = worn_items(character)
    level = BUILDS[character][0]
    differ, unmirrored, done = [], [], Counter()
    for name in gear_files():
        text = text_of(name)
        item = parse_item(text)
        if item.unidentified:
            continue
        for slot in slots_of(text):
            base = client.load(build_xml(character))
            try:
                fast = client.eval_item(slot, text, full_dps=True)["after"]
                forward = both_views(client, character, text, slot)
            except EngineError as e:
                assert e.code == "illegal_slot" or str(e) == "unknown item base", (name, slot, e)
                done["refused"] += 1
                continue
            two_handed = item.item_class in TWO_HANDED
            slow = client.load(rewrite(character, slot, text, two_handed))
            done["loaded"] += 1
            diff = {
                k: (v, slow.get(k))
                for k, v in fast.items()
                if not isinstance(v, list)
                and not math.isclose(v, slow.get(k, math.nan), rel_tol=tolerance, abs_tol=1e-6)
            }
            if ("dps" in fast) != bool(slow.get("dps")):
                diff["dps"] = (fast.get("dps"), slow.get("dps"))
            count(tally, "slow", not diff)
            if diff:
                if "Grants Skill:" in text:  # its own expected failure below
                    print(f"\n  granted skill not in the swap: {name} {slot} {diff}")
                    continue
                differ.append((name, slot, diff))

            # swapping back: only where one swap restores the build
            if slot not in worn or "dps" not in fast or (two_handed and "Weapon 2" in worn):
                continue
            try:
                back = client.eval_item(slot, worn[slot])["after"]
                backward = both_views(client, character, worn[slot], slot)
            except EngineError as e:
                assert str(e) == "unknown item base", (name, slot, e)
                continue
            done["mirrored"] += 1
            restored = all(
                math.isclose(back[k], base[k], rel_tol=1e-9, abs_tol=1e-6)
                for k in ("TotalEHP", "Life", "EnergyShield", "dps")
            )
            same_way = any(
                a == b and a in ("better", "worse")
                for a, b in zip(forward[:2], backward[:2], strict=True)
            )
            # the weighing alone, with no gate, must mirror exactly
            flip = {"better": "worse", "worse": "better"}
            f = outcome_of([forward[2]])
            exact = outcome_of([backward[2]]) == flip.get(f, f)
            ok = restored and not same_way and exact
            count(tally, "logic", ok)
            straddles = any(  # its own expected failure below
                (abs(getattr(forward[2], k) or 0) >= THRESHOLD_PCT)
                != (abs(getattr(backward[2], k) or 0) >= THRESHOLD_PCT)
                for k in ("dps_pct", "ehp_pct")
            )
            if not ok and not (restored and not same_way and straddles):
                unmirrored.append((name, slot, restored, forward[:2], backward[:2]))
    print(f"\n{character} (character level {level}): {dict(done)}")
    assert done["loaded"] >= 20
    assert not differ, differ
    assert not unmirrored, unmirrored


@pytest.mark.parametrize("character", BUILDS)
def test_the_long_way_itself_changes_nothing(client, character):
    base = client.load(build_xml(character))
    again = client.load(rewrite(character, "Ring 1", worn_items(character)["Ring 1"], False))
    for key in ("TotalEHP", "Life", "EnergyShield", "dps"):
        assert again[key] == pytest.approx(base[key], rel=1e-9), key


def test_granted_skill_is_in_the_swap_numbers(client):
    text = text_of("22_sceptre_rare_advanced")
    client.load(build_xml(SAFE))
    fast = client.eval_item("Weapon 1", text, full_dps=True)["after"]
    slow = client.load(rewrite(SAFE, "Weapon 1", text, False))
    print(f"\nlightning resist: swap {fast['LightningResist']}, fresh {slow['LightningResist']}")
    assert fast["LightningResist"] == slow["LightningResist"]


@pytest.mark.xfail(
    strict=True,
    reason="the dead band is on the percentage, which is not symmetric: the minion build's "
    "mirrored belt reads EHP +3.09% (better) one way and -3.00% (same) the other",
)
def test_swapping_back_mirrors_at_the_dead_band(client):
    client.load(build_xml("minion_skeletons"))
    new = text_of("19_belt_unique_advanced_mirrored")
    forward = compare(client, new, ["Belt"])
    client.load(rewrite("minion_skeletons", "Belt", new, False))
    backward = compare(client, worn_items("minion_skeletons")["Belt"], ["Belt"])
    print(f"\nEHP {forward[0].ehp_pct:.3f}% and back {backward[0].ehp_pct:.3f}%")
    assert {outcome_of(forward), outcome_of(backward)} in ({"better", "worse"}, {"same"})


# -- the plan's worked examples (section 10) ---------------------------------------------------

# Strict: each must start passing (and be unmarked) when the code changes.
TODAY_XFAIL = {
    "s10_02": "today's gap guard says Sidegrade, not Better (plan step 5)",
    "s10_11": "today says Keep for later, not Worse with the guide's line (plan step 5, row 6)",
}
ANSWER_XFAIL: dict[str, str] = {}
CERTAINTY_XFAIL = {
    "s10_05": "plan 10 says Sure, but plan 6.1 and answer._solid_ground forbid Sure when the "
    "base build is already short, and PoB reads Titan 7 Dex and 27 Int short",
}

EXAMPLES = sorted(p.stem for p in CASES.glob("s10_*.json"))


def marked(xfails: dict[str, str], names=EXAMPLES):
    return [
        pytest.param(n, marks=pytest.mark.xfail(reason=xfails[n], strict=True))
        if n in xfails
        else n
        for n in names
    ]


def example(client, name):
    c = case(name)
    client.load(build_xml(c["character"]))
    spec = c["item"]
    if "worn" in spec:
        return c, worn_items(c["character"])[spec["worn"]]
    if "file" in spec:
        text = text_of(spec["file"])
        if "level" in spec:
            text = re.sub(r"Requires: Level \d+", f"Requires: Level {spec['level']}", text)
        if "rarity" in spec:
            text = text.replace("Rarity: Rare", f"Rarity: {spec['rarity']}")
        return c, text
    return c, (
        f"Item Class: {spec['class']}\nRarity: Rare\nTest Loop\n{spec['base']}\n--------\n"
        f"Requires: Level {spec['level']}\n--------\nItem Level: 80\n--------\n"
        + "\n".join(spec["lines"])
    )


def guide_ref(c) -> GuideRef | None:
    return GuideRef(**c["guide"]) if "guide" in c else None


@pytest.mark.parametrize("name", EXAMPLES)
def test_s10_numbers(client, name):
    c, text = example(client, name)
    expected = c["expected"]
    slots = (c["slot"],) if "worn" in c["item"] else slots_of(text)
    deltas = compare(client, text, slots)
    delta = best(deltas)
    if c["slot"]:
        delta = next(d for d in deltas if d.slot == c["slot"])
    print(f"\n{name} {delta.slot}: DPS {delta.dps_pct} EHP {delta.ehp_pct} stops {delta.stops}")
    for field in ("dps_pct", "ehp_pct"):
        if expected[field] is None:
            continue
        assert getattr(delta, field) == pytest.approx(expected[field], abs=0.1), field
    if other := c.get("other_slot"):
        d = next(d for d in deltas if d.slot == other["slot"])
        assert (d.dps_pct, d.ehp_pct) == pytest.approx((other["dps_pct"], other["ehp_pct"]), 0.01)


@pytest.mark.parametrize("name", marked(TODAY_XFAIL))
def test_s10_today(client, name):
    c, text = example(client, name)
    want = c["expected"]["today"]
    if want.get("card") == "worn":
        assert match_worn(text, worn_items(c["character"])).kind != "new"
        return
    verdict, delta, _ = today(
        client,
        text,
        BUILDS[c["character"]][0],
        guide=guide_ref(c),
        replaces=c.get("worn_guide_pick"),
    )
    print(f"\n{name}: {verdict.kind.value} {verdict.reason_code} {verdict.reason!r}")
    print(f"  slot {verdict.slot} warnings {verdict.warnings} res {verdict.res_deltas}")
    assert verdict.kind.value == want["kind"]
    if c["slot"]:
        assert delta.slot == c["slot"]
    if "code" in want:
        assert verdict.reason_code == want["code"]
    if "reason" in want:
        assert verdict.reason == want["reason"]
    if "warning" in want:
        assert want["warning"] in verdict.warnings
    if want.get("warned"):
        assert verdict.warnings
    for element, change in want.get("res_deltas", {}).items():
        assert verdict.res_deltas[element] == change


def example_answer(client, name):
    c, text = example(client, name)
    deltas = compare(client, text, slots_of(text))
    facts = facts_for(
        c["character"],
        text,
        deltas,
        guide=c.get("guide", {}).get("status"),
        worn_pick=None,
    )
    if pick := c.get("worn_guide_pick"):
        facts = dataclasses.replace(
            facts,
            slots=tuple(dataclasses.replace(s, worn_guide_pick=pick) for s in facts.slots),
        )
    return c["expected"]["answer"], c, answer(facts)


WITH_ANSWER = [n for n in EXAMPLES if case(n)["expected"]["answer"]]


@pytest.mark.parametrize("name", marked(ANSWER_XFAIL, WITH_ANSWER))
def test_s10_answer(client, name):
    want, c, got = example_answer(client, name)
    gates = [
        [f.code, f.subject, f.need if f.code == "level" else f.after]
        for f in got.findings
        if f.role == "gate"
    ]
    print(
        f"\n{name}: {got.outcome.value} lead {got.lead.value} {got.certainty} slot {got.slot} "
        f"then {got.then} findings {[(f.code, f.subject) for f in got.findings[:4]]} gates {gates}"
    )
    assert got.outcome == Outcome(want["outcome"])
    if c["slot"] and got.slot:
        assert got.slot == c["slot"]
    for field in ("lead", "then", "guide"):
        if field in want:
            assert getattr(got, field) == want[field], field
    if "gates" in want:
        assert all(g in gates for g in want["gates"]), gates


@pytest.mark.parametrize(
    "name",
    marked(
        CERTAINTY_XFAIL, [n for n in WITH_ANSWER if "certainty" in case(n)["expected"]["answer"]]
    ),
)
def test_s10_certainty(client, name):
    want, _, got = example_answer(client, name)
    assert got.certainty == Certainty(want["certainty"])


# -- shares on the fixtures and seeded made-up rares (plan 8.2) --------------------------------

# class -> (caster base, strength base, caster tags, strength tags), as the plan's experiment E6
BASES = {
    "Rings": ("Prismatic Ring", "Prismatic Ring", "ring", "ring"),
    "Amulets": ("Lunar Amulet", "Jade Amulet", "amulet", "amulet"),
    "Belts": ("Linen Belt", "Heavy Belt", "belt", "belt"),
    "Gloves": (
        "Jewelled Gloves",
        "Bound Cuffs",
        "gloves int_armour armour",
        "gloves str_int_armour armour",
    ),
    "Boots": (
        "Silk Slippers",
        "Ornate Greaves",
        "boots int_armour armour",
        "boots str_armour armour",
    ),
    "Helmets": (
        "Gold Circlet",
        "Paragon Greathelm",
        "helmet int_armour armour",
        "helmet str_int_armour armour",
    ),
    "Body Armours": (
        "Pilgrim Vestments",
        "Ornate Plate",
        "body_armour str_int_armour armour",
        "body_armour str_armour armour",
    ),
}
IMPLICITS = {
    "Prismatic Ring": "+9% to all Elemental Resistances",
    "Lunar Amulet": "+25 to maximum Energy Shield",
    "Jade Amulet": "+13 to Dexterity",
    "Linen Belt": "25% increased Mana Recovery from Flasks",
    "Heavy Belt": "25% increased Stun Threshold",
}
ONE_SLOT = {
    "Amulets": "Amulet",
    "Belts": "Belt",
    "Gloves": "Gloves",
    "Boots": "Boots",
    "Helmets": "Helmet",
    "Body Armours": "Body Armour",
}
_MOD = re.compile(
    r'^\t\["[^"]+"\] = \{ type = "(Prefix|Suffix)", affix = "[^"]*", (.*?), statOrder.*?'
    r'level = (\d+), group = "([^"]+)", weightKey = \{(.*?)\}, weightVal = \{(.*?)\}',
    re.M,
)


def made_up_rares(engine_dir, caster: bool, level: int) -> list[tuple[str, str]]:
    """(item class, PoB item text): mods, tiers and weights from PoB's ModItem.lua, rolled with
    a fixed seed."""
    mods = [
        (
            m[1],
            re.findall(r'"((?:[^"\\]|\\.)*)"', m[2]),
            int(m[3]),
            m[4],
            list(
                zip(
                    re.findall(r'"([^"]+)"', m[5]),
                    map(int, re.findall(r"\d+", m[6])),
                    strict=True,
                )
            ),
        )
        for m in _MOD.finditer((engine_dir / "Data" / "ModItem.lua").read_text(encoding="utf-8"))
    ]
    rng = random.Random(SEED)

    def roll(line: str) -> str:
        def number(q):
            low, high = float(q[1]), float(q[2])
            if "." in q[0]:
                return f"{rng.uniform(low, high):.1f}"
            return str(rng.randint(int(low), int(high)))

        return re.sub(r"\((-?[\d.]+)-(-?[\d.]+)\)", number, line)

    out = []
    for item_class, (base_int, base_str, tags_int, tags_str) in BASES.items():
        base = base_int if caster else base_str
        tags = (tags_int if caster else tags_str).split()
        pool = []
        for mod in mods:
            weight = next((w for k, w in mod[4] if k in tags or k == "default"), 0)
            if mod[2] <= level and weight:
                pool.append((mod, weight))
        for _ in range(PER_CLASS):
            counts = rng.choice([(2, 2), (3, 2), (2, 3), (3, 3)])
            lines, groups = [], set()
            for kind, n in zip(("Prefix", "Suffix"), counts, strict=True):
                for _ in range(n):
                    free = [(m, w) for m, w in pool if m[0] == kind and m[3] not in groups]
                    if not free:
                        break
                    mod = rng.choices([m for m, _ in free], [w for _, w in free])[0]
                    groups.add(mod[3])
                    lines += [roll(ln) for ln in mod[1]]
            implicit = [IMPLICITS[base]] if base in IMPLICITS else []
            head = (
                f"Rarity: RARE\nMade Up\n{base}\nItem Level: {level}\nQuality: 0\n"
                f"LevelReq: {min(level, 60)}\nImplicits: {len(implicit)}\n"
            )
            out.append((item_class, head + "\n".join(implicit + lines)))
    return out


def judged(client, engine_dir, character) -> list[dict]:
    """One row per gear fixture and made-up rare: what answer() and today's path say."""
    level, _ = BUILDS[character]
    client.load(build_xml(character))
    caster = character == SAFE
    items = [("fixture", name, text_of(name), None) for name in gear_files()]
    rares = made_up_rares(engine_dir, caster, level if caster else 82)
    for i, (item_class, text) in enumerate(rares):
        slots = ("Ring 1", "Ring 2") if item_class == "Rings" else (ONE_SLOT[item_class],)
        items.append(("made-up", f"{item_class} #{i}", text, slots))
    rows = []
    for source, name, text, slots in items:
        slots = slots or slots_of(text)
        try:
            deltas = compare(client, text, slots)
            why = None
        except EngineError as e:
            deltas, why = [], str(e)
        facts = facts_for(character, text, deltas)
        if why:
            facts = dataclasses.replace(facts, refusal="no_engine")
        got = answer(facts)
        now = None
        if deltas and not parse_item(text).unidentified:
            now = decide(
                parse_item(text),
                ROUGH,
                guide=None,
                unique=None,
                delta=best(deltas),
                level=level,
            ).reason_code
        rows.append(
            {
                "source": source,
                "name": name,
                "facts": facts,
                "answer": got,
                "today": now,
                "why": why or (got.findings[0].code if got.outcome is Outcome.CANT_TELL else None),
            }
        )
    return rows


def changes_with_the_weights(rows: list[dict], monkeypatch) -> list[tuple]:
    """Sure answers that differ with DPS:EHP weights 1:3 to 3:1 or ratio 2 to 4."""
    sure = [r for r in rows if r["answer"].certainty is Certainty.SURE]
    changed = []
    for weight in (1 / 3, 1 / 2, 1, 2, 3):
        for ratio in (2.0, 3.0, 4.0):
            with monkeypatch.context() as m:
                m.setitem(TUNING, "dps_weight", dict.fromkeys(TUNING["dps_weight"], weight))
                m.setitem(TUNING, "ehp_weight", dict.fromkeys(TUNING["ehp_weight"], 1.0))
                m.setitem(TUNING, "clear_ratio", ratio)
                changed += [
                    (r["name"], weight, ratio, r["answer"].outcome, a.outcome)
                    for r in sure
                    if (a := answer(r["facts"])).outcome is not r["answer"].outcome
                ]
    return changed


def as_if_not_short(row: dict) -> dict:
    """Stress only: the same swap on a build with no shortfall of its own, so that Sure can
    occur at all (all three fixtures are already short of Spirit or attributes in PoB)."""
    slots = tuple(
        dataclasses.replace(
            s,
            attributes=s.attributes
            and {k: (0, max(0, b - a)) for k, (a, b) in s.attributes.items()},
            spirit=s.spirit and (0, max(0, s.spirit[1] - s.spirit[0])),
        )
        for s in row["facts"].slots
    )
    facts = dataclasses.replace(row["facts"], slots=slots)
    return row | {"facts": facts, "answer": answer(facts)}


def share(n: int, total: int) -> str:
    return f"{n}/{total} ({100 * n / total:.1f}%)"


@pytest.fixture(scope="module")
def shares(client, engine_dir, tally):
    out = {c: judged(client, engine_dir, c) for c in (SAFE, "titan_2h")}
    lines = []
    for character, rows in out.items():
        note = "counted" if character == SAFE else "unsafe fixture, NOT counted"
        for source in ("fixture", "made-up", None):
            part = [r for r in rows if source in (None, r["source"])]
            n = len(part)
            outcomes = Counter(r["answer"].outcome.value for r in part)
            trade = share(outcomes["trade_off"], n)
            cant = share(outcomes["cant_tell"], n)
            old = share(sum(r["today"] == "trade_off" for r in part), n)
            sure = sum(r["answer"].certainty is Certainty.SURE for r in part)
            lines.append(
                f"{character} {source or 'all'} [{note}]: trade-off {trade} (bar 25%; today's "
                f"path {old}); can't tell {cant} (bar 10%); Sure {sure}; {dict(outcomes)}"
            )
        refusals = Counter(r["why"] for r in rows if r["why"])
        lines.append(f"{character} can't tell because: {dict(refusals)}")
    digest = hashlib.sha256(
        repr(
            [
                (
                    r["name"],
                    r["answer"].outcome,
                    r["answer"].certainty,
                    r["answer"].slot,
                    r["today"],
                )
                for rows in out.values()
                for r in rows
            ]
        ).encode()
    ).hexdigest()[:16]
    lines.append(f"seed {SEED}, {PER_CLASS} rares per class; digest of every answer: {digest}")
    tally["rows"] = lines
    return out


def test_made_up_rares_are_the_same_on_every_run(engine_dir):
    first = made_up_rares(engine_dir, True, 50)
    assert len(first) == PER_CLASS * len(BASES)
    assert first == made_up_rares(engine_dir, True, 50)


def test_sure_answers_do_not_depend_on_the_weights(shares, tally, monkeypatch):
    rows = shares[SAFE]
    sure = sum(r["answer"].certainty is Certainty.SURE for r in rows)
    changed = changes_with_the_weights(rows, monkeypatch)
    stress = [as_if_not_short(r) for rows in shares.values() for r in rows]
    stress_sure = sum(r["answer"].certainty is Certainty.SURE for r in stress)
    stress_changed = changes_with_the_weights(stress, monkeypatch)
    tally["rows"] += [
        f"Sure answers that change with the weights (bar 0): {len(changed)} of {sure} Sure",
        f"  stress, base shortfalls ignored: {len(stress_changed)} changes of {stress_sure} Sure",
    ]
    assert stress_sure, "the stress set has no Sure answer: this check would prove nothing"
    assert not changed, changed
    assert not stress_changed, stress_changed


@pytest.mark.parametrize(("outcome", "bar"), [("trade_off", 0.25), ("cant_tell", 0.10)])
def test_shares_are_within_the_bars(shares, outcome, bar):
    rows = shares[SAFE]
    n = sum(r["answer"].outcome.value == outcome for r in rows)
    assert n / len(rows) <= bar, share(n, len(rows))
