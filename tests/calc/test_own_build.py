"""The app without a PoB build, end to end: log + guide + copied gear, judged by the real engine."""

import dataclasses
import json
from pathlib import Path

import pytest

from poecoach.calc.engine import EngineClient
from poecoach.calc.slots import POB_GEAR_SLOTS
from poecoach.core.models import Certainty, Outcome
from poecoach.core.services import CardStatus, PairError, Services
from poecoach.engine.manager import EngineManager
from poecoach.ingest.itemtext import parse_item
from poecoach.ingest.pobcode import decode_pob_code, encode_pob_code
from poecoach.ingest.pobxml import read_pob_xml, read_skills, read_spec
from poecoach.tree.advise import walk
from poecoach.tree.graph import TreeGraph
from poecoach.tree.layout import ensure_layout, load_layout

pytestmark = pytest.mark.pob
FIX = Path(__file__).parents[1] / "fixtures"
JANE = (FIX / "pob" / "jane_lich.xml").read_text(encoding="utf-8")
ITEMS = sorted(p for p in (FIX / "items").glob("[0-2]*.txt") if int(p.name[:2]) <= 24)
GEM = """Item Class: Skill Gems
Rarity: Gem
Contagion
--------
Level: 8
"""
STAMP = "2026/01/01 09:00:00 1000 3ef23181 [INFO Client 111] "


@pytest.fixture(scope="module")
def engine(tmp_path_factory):
    manager = EngineManager()
    status = manager.status()
    if status.state not in ("ready", "update_available") or not status.active_version:
        pytest.skip(f"PoB engine not installed (state: {status.state})")
    client = EngineClient(
        manager.version_dir(status.active_version), tmp_path_factory.mktemp("own-user")
    )
    folder = tmp_path_factory.mktemp("own-layout")
    layout = load_layout(ensure_layout(client, folder, status.active_version))
    yield manager, client, layout
    client.close()


def guide_file(layout, spec) -> dict:
    """The guide of a character that did just what it says."""
    in_set = {n: s for s, ns in spec.weapon_sets.items() for n in ns}
    passives = []
    for n in sorted({*spec.nodes, *in_set}):
        if n in layout.nodes:
            row = {"id": layout.nodes[n]["sid"]}
            passives.append(row | ({"weapon_set": in_set[n]} if n in in_set else {}))
    skills = []
    for group in read_skills(JANE):
        active = [g for g in group.gems if "SupportGem" not in g.gem_id]
        support = [{"id": g.gem_id} for g in group.gems if "SupportGem" in g.gem_id]
        skills += [{"id": g.gem_id, "support_skills": support} for g in active[:1]]
    name = "ACT 3 - Test"
    return {"name": name, "author": "T", "link": "x", "passives": passives, "skills": skills}


@pytest.fixture
def make(tmp_path, engine):
    manager, client, layout = engine
    spec = read_spec(JANE)
    taken = [n for n in (*spec.nodes, *(n for s in spec.weapon_sets.values() for n in s))]
    sids = [layout.nodes[n]["sid"] for n in dict.fromkeys(taken) if n in layout.nodes]
    opened = []

    graph = TreeGraph(layout)
    order = [n for n, _ in walk(graph, set(graph.roots("Witch", "Lich")), set(taken), "Lich")]
    outward = [layout.nodes[n]["sid"] for n in order]

    def open_(keep=1.0, first_level=2, lost=0.0):
        """A log that shows the first `keep` of the passives, or all but the `lost` part that is
        nearest to the start, where a character takes its first ones."""
        folder = tmp_path / str(len(opened))
        (folder / "BuildPlanner").mkdir(parents=True)
        guide = json.dumps(guide_file(layout, spec))
        (folder / "BuildPlanner" / "ACT 3 - Test.build").write_text(guide, encoding="utf-8")
        got = outward[int(len(outward) * lost) :] if lost else sids[: int(len(sids) * keep)]
        lines = [f": Jane (Witch) is now level {first_level}"]
        lines += [f"Successfully allocated passive skill id: {s}, name: x" for s in got]
        lines += [": Jane (Lich) is now level 50"]
        log = folder / "Client.txt"
        log.write_text("".join(f"{STAMP}{line}\n" for line in lines), encoding="utf-8")
        ini = folder / "poe2_production_Config.ini"
        path = (folder / "BuildPlanner" / "ACT 3 - Test.build").as_posix()
        ini.write_text(
            f'[UI]\nactive_builds=[{{"character":"Jane","path":"file:{path}"}}]\n', encoding="utf-8"
        )
        s = Services(
            db_path=folder / "coach.db",
            client_log=log,
            config_ini=ini,
            buildplanner=folder / "BuildPlanner",
            engine_root=folder / "engine",
            pob_builds=folder / "PobBuilds",
        )
        s._engine, s._client, s.tree_layout = manager, client, lambda: layout
        s.create_pair("Jane", activate=True)
        opened.append(s)
        return s

    yield open_
    for s in opened:
        s._client = None  # the module's worker stays up
        s.close()


def wear(s) -> None:
    for slot, text in read_pob_xml(JANE).slots.items():
        if slot in POB_GEAR_SLOTS:
            s._set_captured(slot, text)


def answers(s) -> dict:
    s._loaded = None  # the tests share one worker
    s._listing = {}
    out = {}
    for path in ITEMS:
        text = path.read_text(encoding="utf-8")
        card = s.evaluate_item_text(text)
        if card.status is CardStatus.VERDICT:
            out[path.stem] = s.check_item(text, card).verdict.answer
    return out


def pick_main(s, skill_id: str) -> None:
    s.refresh_build_stats()
    s.refresh_page_data()
    main = s.page_data().main_skill
    assert main.state == "ask"  # a guide doesn't say which skill does the damage
    option = next(o for o in main.options if o.id == skill_id)
    s.set_main_skill(((option.group, option.index),), pair_gen=s.pair_gen)


@pytest.fixture
def truth(make):
    """The answers with the whole PoB build, and its main skill."""
    s = make()
    s.paste_pob_code(encode_pob_code(JANE))
    return answers(s), s._main_now().main.id


def swapped(a, b) -> bool:
    return {a.outcome, b.outcome} == {Outcome.BETTER, Outcome.WORSE}


@pytest.mark.parametrize(
    ("log", "same"),
    [
        (dict(), 21),
        (dict(keep=0.85, first_level=30), 20),  # it started late
        (dict(keep=0.5, first_level=30), 16),
        (dict(keep=0.0, first_level=50), 16),  # only the guide knows of any passives
        (dict(lost=0.3, first_level=30), 19),  # and PoB would drop all that hangs on those
    ],
)
def test_answers_without_pob_never_swap(make, truth, log, same):
    expected, main = truth
    s = make(**log)
    wear(s)
    pick_main(s, main)
    got = answers(s)
    assert got.keys() == expected.keys() and len(got) >= 22
    assert not [n for n in got if swapped(got[n], expected[n])]
    assert sum(got[n].outcome is expected[n].outcome for n in got) >= same
    assert not any(a.certainty is Certainty.SURE for a in got.values())
    judged = [a for a in got.values() if a.outcome is not Outcome.CANT_TELL]
    assert all("gems" in {f.subject for f in a.findings if f.code == "assumed"} for a in judged)


def test_the_numbers_without_pob_are_those_of_the_build(make, truth):
    full = make()
    full.paste_pob_code(encode_pob_code(JANE))
    s = make()
    wear(s)
    pick_main(s, truth[1])
    for svc in (full, s):
        svc._loaded = None
        svc.refresh_build_stats()
    a, b = full.build_stats(), s.build_stats()
    assert (a.es, b.es) == (778, 778)
    assert b.life == pytest.approx(a.life, rel=0.06)  # the attribute picks are guessed
    assert b.dps == pytest.approx(a.dps, rel=0.03)


def test_a_report_has_the_build_with_and_without_the_guides_passives(make, truth):
    s = make(keep=0.5, first_level=30)
    wear(s)
    pick_main(s, truth[1])
    text = ITEMS[0].read_text(encoding="utf-8")
    verdict = one(s, text).verdict
    path = s.save_report(text, verdict, "worse", pair_gen=s.pair_gen)
    file = path.read_text(encoding="utf-8")
    both, logged = (decode_pob_code(c) for c in json.loads(file)["pob_codes"])
    assert "Jane" not in file + both + logged
    counts = [len(read_spec(xml).nodes) for xml in (both, logged)]
    assert counts[0] > counts[1] > 0


def rare(class_: str, base: str, name: str, *lines: str, asks: str = "Level 20") -> str:
    head = f"Item Class: {class_}\nRarity: Rare\n{name}\n{base}\n--------\nRequires: {asks}\n"
    return f"{head}--------\nItem Level: 60\n--------\n" + "\n".join(lines) + "\n"


RES = [f"+45% to {e} Resistance" for e in ("Fire", "Cold", "Lightning")]
RESISTS = {  # gear that makes a ring's resistances worthless
    "Boots": rare("Boots", "Silk Slippers", "Doom Step", *RES),
    "Gloves": rare("Gloves", "Jewelled Gloves", "Doom Grip", *RES),
    "Belt": rare("Belts", "Linen Belt", "Doom Belt", *RES),
    "Amulet": rare("Amulets", "Lunar Amulet", "Doom Charm", *RES),
    "Ring 1": rare("Rings", "Iron Ring", "Doom Loop", "+120 to maximum Life"),
    "Ring 2": rare("Rings", "Iron Ring", "Doom Band", "+119 to maximum Life"),
}
RES_RING = rare("Rings", "Iron Ring", "Doom Coil", *RES)


def _is_attribute(layout, sid: str) -> bool:
    return any(n.get("sid") == sid and n.get("attr") for n in layout.nodes.values())


def one(s, text: str):
    s._loaded = None  # the tests share one worker
    s._listing = {}
    return s.check_item(text, s.evaluate_item_text(text))


@pytest.fixture
def dressed(make, truth):
    s = make()
    wear(s)
    pick_main(s, truth[1])
    for slot, text in RESISTS.items():
        s._set_captured(slot, text)
    return s


@pytest.mark.parametrize("unseen", [("Ring 2",), ("Boots", "Gloves", "Belt", "Amulet"), ("Belt",)])
def test_no_answer_while_worn_gear_is_unseen(dressed, unseen):
    assert one(dressed, RES_RING).verdict.answer.outcome is Outcome.WORSE
    for slot in unseen:
        dressed.clear_captured(slot)
        dressed.capture_skip(slot)  # "not now" doesn't say the slot is empty
    a = one(dressed, RES_RING).verdict.answer
    assert a.outcome is Outcome.CANT_TELL
    assert (a.findings[0].code, a.findings[0].after) == ("not_copied", len(unseen))


def test_the_overlay_shows_the_answer(dressed):
    one(dressed, RES_RING)
    dressed.refresh_build_stats()
    dressed.refresh_page_data()
    panel = dressed.page_data().panel
    assert (panel.numbers, panel.own_numbers, panel.answers) == ("no_build", True, True)
    assert panel.last.current and panel.last.verdict.answer.outcome is Outcome.WORSE


def test_a_slot_the_player_calls_empty_is_empty(dressed):
    life = rare("Rings", "Iron Ring", "Doom Hoop", "+100 to maximum Life")
    assert one(dressed, life).verdict.answer.outcome is not Outcome.BETTER
    dressed.nothing_worn("Ring 2")
    a = one(dressed, life).verdict.answer
    assert (a.outcome, a.slot) == (Outcome.BETTER, "Ring 2")
    dressed._set_captured("Ring 2", RESISTS["Ring 2"])  # and wearing something ends that
    assert "Ring 2" not in dressed._not_copied(dressed._own_build())
    dressed.clear_captured("Ring 2")
    assert "Ring 2" in dressed._not_copied(dressed._own_build())


def test_a_staff_leaves_nothing_to_copy_for_the_off_hand(dressed):
    dressed.clear_captured("Weapon 2")
    dressed._set_captured("Weapon 1", rare("Staves", "Ashen Staff", "Doom Pole", "+30 to Spirit"))
    staff = rare("Staves", "Ashen Staff", "Doom Branch", "+150 to maximum Life")
    a = one(dressed, staff).verdict.answer
    assert (a.outcome, a.slot) == (Outcome.BETTER, "Weapon 1")
    dressed._set_captured("Weapon 1", rare("Bows", "Crude Bow", "Doom Arc", "+30 to Spirit"))
    a = one(dressed, staff).verdict.answer
    assert [(f.code, f.subject) for f in a.findings] == [("not_copied", "Weapon 2")]  # a quiver


def test_what_no_attribute_choice_can_cover_blocks_an_item(dressed):
    def plate(strength):
        life, asks = "+200 to maximum Life", f"Level 30, {strength} Str"
        return rare("Body Armours", "Full Plate", "Doom Shell", life, asks=asks)

    blocked = one(dressed, plate(400)).verdict.answer
    assert blocked.outcome is Outcome.NOT_YET
    assert blocked.findings[0].code == "attribute_at_least"
    maybe = one(dressed, plate(60)).verdict.answer
    assert maybe.outcome is Outcome.BETTER
    assert ("attribute_check", "str") in {(f.code, f.subject) for f in maybe.findings}


def test_a_respec_puts_the_card_out_of_date(dressed):
    card = one(dressed, RES_RING)
    assert dressed.last_card() is not None and card.basis == dressed.verdict_basis
    sid = next(iter(dressed._replay._chars["Jane"].nodes))
    dressed._replay.feed("passive_unalloc", {"id": sid}, "2026-01-01T10:00:00")
    assert card.basis != dressed.verdict_basis and dressed.last_card() is None


def test_a_respec_after_a_restart_counts_before_the_game_names_anyone(dressed):
    card = one(dressed, RES_RING)
    taken = list(dressed._replay._chars["Jane"].nodes)
    before = set(dressed._own_build().spec.nodes)
    dressed._replay.feed("log_opened", {}, "2026-01-02T10:00:00")
    dressed._replay.feed("passive_unalloc", {"id": taken[-1]}, "2026-01-02T10:01:00")
    after = dressed._own_build()
    assert len(before - set(after.spec.nodes)) >= 1 and after.assumed.passives == 0
    assert card.basis != dressed.verdict_basis


def test_a_remade_character_is_not_compared_in_the_old_ones_gear(dressed):
    assert one(dressed, RES_RING).verdict.answer.outcome is Outcome.WORSE
    dressed._db.execute("UPDATE captured_gear SET stale = 1")  # as a level that went down does
    a = one(dressed, RES_RING).verdict.answer
    assert (a.outcome, a.findings[0].code) == (Outcome.CANT_TELL, "not_copied")
    before = dressed.verdict_basis
    dressed.answer_remade(clear=False)
    assert dressed.verdict_basis != before  # "not copied" doesn't stay
    assert one(dressed, RES_RING).verdict.answer.outcome is Outcome.WORSE


def test_one_copied_gem_is_not_all_of_them(dressed):
    note = ("assumed", "gems")
    dressed._capture_gem(GEM, parse_item(GEM))
    a = one(dressed, RES_RING).verdict.answer
    assert note in {(f.code, f.subject) for f in a.findings}
    dressed.set_own_gems(dressed.own_gems().groups)
    a = one(dressed, RES_RING).verdict.answer
    assert note not in {(f.code, f.subject) for f in a.findings}


def test_passives_from_the_guide_are_checked_twice_at_two_loads(make, truth):
    s = make(keep=0.5, first_level=30)
    wear(s)
    pick_main(s, truth[1])
    text = ITEMS[0].read_text(encoding="utf-8")
    one(s, text)
    loads, load = [], s._client.load
    s._client.load = lambda xml: loads.append(1) or load(xml)
    try:
        s.check_item(text, s.evaluate_item_text(text))
    finally:
        del s._client.load
    assert len(loads) == 2


def test_three_numbers_settle_the_attribute_passives(dressed):
    dressed._loaded = None
    dressed.refresh_build_stats()
    stats = dressed.build_stats()
    shown = {"str": stats.str_ + 20, "dex": stats.dex + 10, "int": stats.int_ - 30}
    assert not dressed.set_attributes(shown | {"int": stats.int_})  # nothing explains that
    assert dressed._own_build().assumed.attributes == 22
    assert dressed.set_attributes(shown)
    assert dressed._own_build().assumed.attributes == 0
    dressed.refresh_build_stats()
    stats = dressed.build_stats()
    assert {"str": stats.str_, "dex": stats.dex, "int": stats.int_} == shown
    a = one(dressed, RES_RING).verdict.answer
    assert "attributes" not in {f.subject for f in a.findings if f.code == "assumed"}
    with pytest.raises(PairError):  # these numbers are about the gear of before
        dressed._set_captured("Ring 2", RESISTS["Ring 1"].replace("Loop", "Hoop"))
        dressed.set_attributes(shown)
    layout = dressed.tree_layout()
    sid = next(s for s in dressed._replay._chars["Jane"].nodes if _is_attribute(layout, s))
    for kind in ("passive_unalloc", "passive_alloc"):  # taken again, maybe for another one
        dressed._replay.feed(kind, {"id": sid}, "2026-01-02T10:00:00")
    assert dressed._own_build().assumed.attributes == 22


def test_setup_ends_with_the_three_numbers(dressed):
    """With all gear and gems told, the attributes are the last thing to ask."""
    assert dressed.setup_state().step == "gems"
    dressed.set_own_gems(dressed.own_gems().groups)
    assert dressed.setup_state().step == "attributes"
    dressed._loaded = None
    dressed.refresh_build_stats()
    stats = dressed.build_stats()
    assert dressed.set_attributes({"str": stats.str_, "dex": stats.dex, "int": stats.int_})
    assert dressed.setup_state().step == "check"
    with pytest.raises(PairError):  # life follows strength: not worked out yet
        dressed.numbers_match(dressed.panel_numbers() | {"life": 1})
    dressed.refresh_build_stats()
    dressed.numbers_match(dressed.panel_numbers())
    assert dressed.setup_state().step == "ready"


def test_the_players_own_gems_count(dressed):
    def dps():
        dressed._loaded, dressed._listing = None, {}
        dressed.refresh_build_stats()
        return dressed.build_stats().dps

    before, main = dps(), dressed._main_now().main
    gems = dressed.own_gems()
    assert not gems.mine
    dressed.set_own_gems(gems.groups)  # "these are right"
    assert dps() == pytest.approx(before) and dressed.own_gems().mine
    group = next(g for g in gems.groups if g[0].name == main.name)
    lower = (dataclasses.replace(group[0], level=1), *group[1:])
    dressed.set_own_gems([lower if g is group else g for g in gems.groups])
    assert dps() < before / 2
    # a copied gem has a name and no id: PoB finds it by its name
    named = tuple(dataclasses.replace(g, gem_id="") for g in group)
    dressed.set_own_gems([named if g is group else g for g in gems.groups])
    assert dps() == pytest.approx(before)
    a = one(dressed, RES_RING).verdict.answer
    assert "gems" not in {f.subject for f in a.findings if f.code == "assumed"}
