"""The file for a wrong answer: enough to work the answer out again, and no names."""

import dataclasses
import json
import re
import types
import typing
from collections.abc import Mapping
from datetime import datetime
from enum import Enum
from pathlib import Path

import pytest
from core.test_services import _item, env  # noqa: F401

from poecoach.calc.compare import SlotDelta, compare
from poecoach.core import report
from poecoach.core.models import SnapshotRef, UniqueFacts
from poecoach.core.services import PairError, Services
from poecoach.ingest.itemtext import parse_item
from poecoach.ingest.pobcode import decode_pob_code, encode_pob_code
from poecoach.ingest.pobxml import has_party, read_pob_xml, without_names
from poecoach.platform import paths
from poecoach.verdict.decide import Character, Check, Guide, decide

JANE = (Path(__file__).parents[1] / "fixtures" / "pob" / "jane_lich.xml").read_text("utf-8")
NAMED = (
    JANE.replace("<Notes>", "<Notes>Kess likes this")
    .replace('lastCharacterHash=""', 'lastCharacterHash="Kess"')
    .replace("<Spec ", '<Spec title="Kess tree" ')
    .replace('title="Default"', 'title="Kess gear"')
    .replace('label=""', 'label="Kess skill"', 1)
    .replace("<Slot ", '<Slot note="ask Kess" ', 1)
    .replace('itemPbURL=""', 'itemPbURL="https://pobb.in/Kess"', 1)
    .replace("<Gem ", '<Gem note="ask Kess" ', 1)
)
ID = re.compile(r"Unique ID: \w{2,}")  # the item in the game's account


def _back(kind, data):
    """What JSON kept of a `kind`, as that type again."""
    origin, args = typing.get_origin(kind), typing.get_args(kind)
    if data is None:
        return None
    if origin in (types.UnionType, typing.Union):
        return _back(next(a for a in args if a is not type(None)), data)
    if origin is tuple:
        kinds = [args[0]] * len(data) if args[-1] is Ellipsis else args
        return tuple(_back(k, d) for k, d in zip(kinds, data, strict=True))
    if origin in (dict, Mapping):
        return {k: _back(args[1], v) for k, v in data.items()}
    if dataclasses.is_dataclass(kind):
        hints = typing.get_type_hints(kind)
        return kind(**{k: _back(hints[k], v) for k, v in data.items()})
    return kind(data) if isinstance(kind, type) and issubclass(kind, Enum) else data


def replay(data: dict):
    """The verdict from the file alone, by today's rules and without PoB."""
    facts = data["worked_out_from"]
    for check in (facts["check"], (facts["check"] or {}).get("logged")):
        if check and isinstance(check["assumed"], list):  # up to 0.1.1: names, one with a count
            guesses = check.pop("attribute_guesses")
            check["assumed"] = {n: guesses if n == "attributes" else 1 for n in check["assumed"]}
    kinds = {"who": Character, "guide": Guide, "unique": UniqueFacts, "check": Check}
    return decide(parse_item(data["item"]), *(_back(k, facts[n]) for n, k in kinds.items()))


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def start(env):  # noqa: F811
    s = Services(**{**env, "engine_root": None})
    s.tick()
    return s


@pytest.fixture
def s(env):  # noqa: F811
    s = start(env)
    s.create_pair("TestLich", activate=True)
    s.tick()
    s.paste_pob_code(encode_pob_code(NAMED))
    yield s
    s.close()


def test_the_build_goes_without_names():
    assert NAMED.count("Kess") == 9 and ID.search(NAMED)
    got = without_names(NAMED)
    assert "Kess" not in got and "<Notes" not in got and "<Import" not in got
    assert not ID.search(got) and got.count("Unique ID:") == NAMED.count("Unique ID:")
    a, b = read_pob_xml(got), read_pob_xml(NAMED)
    assert (a.level, a.gems, a.slots.keys()) == (b.level, b.gems, b.slots.keys())


def test_a_party_is_left_out_and_said():
    party = JANE.replace("<PathOfBuilding2>", "<PathOfBuilding2><Party><X n='Kess'/></Party>")
    assert has_party(party) and not has_party(JANE) and "Kess" not in without_names(party)


def same_numbers(s, data, item_text):
    """PoB, given only the build in the file, says what the answer rests on."""
    s._client.load(decode_pob_code(data["pob_codes"][0]))
    check = _back(Check, data["worked_out_from"]["check"])
    extras = tuple((group, index) for _name, group, index in check.extras)
    slots = [d.slot for d in check.deltas]
    assert slots and tuple(compare(s._client, item_text, slots, extras)) == check.deltas


@pytest.mark.pob
def test_the_answer_can_be_worked_out_again_from_the_file(s):
    text = _item("01")
    final = s.finish_checks(s.check_item(text, s.evaluate_item_text(text)))
    path = s.save_report(text, final.verdict, "worse", " It has less life \n", pair_gen=s.pair_gen)
    assert path.parent == paths.downloads_dir()
    raw, data = path.read_text(encoding="utf-8"), read(path)
    assert (data["player_says"], data["player_note"]) == ("worse", "It has less life")
    assert replay(data).answer == final.verdict.answer
    assert data["answer"]["dps_pct"] == final.verdict.dps_pct

    xml = decode_pob_code(data["pob_codes"][0])
    assert "TestLich" not in raw + xml and "Kess" not in raw + xml
    assert (
        not ID.search(raw + xml)
        and "Unique ID: 0" in data["worked_out_from"]["who"]["worn"]["Belt"]
    )
    same_numbers(s, data, text)


@pytest.mark.pob
def test_the_build_is_marked_with_the_players_main_skill(s):
    """The save marks another one, and its damage would explain nothing."""
    s.refresh_build_stats()
    s.refresh_page_data()
    shown = s.page_data().main_skill
    other = next(o for o in shown.options if o.group != shown.main.group)
    s.set_main_skill(((other.group, other.index),), pair_gen=s.pair_gen)
    text = _item("06")  # a wand
    card = s.finish_checks(s.check_item(text, s.evaluate_item_text(text)))
    assert card.verdict.main_skill == other.name
    data = read(s.save_report(text, card.verdict, "worse", pair_gen=s.pair_gen))
    same_numbers(s, data, text)


@pytest.mark.pob
def test_the_answer_that_was_on_screen_is_the_one_in_the_file(s):
    """The dialog is open, and the item is copied again after a change of gear."""
    text = _item("01")
    old = s.check_item(text, s.evaluate_item_text(text)).verdict
    for slot in ("Ring 1", "Ring 2"):
        s.mark_equipped(slot, _item("01").replace("Rune", "Doom"))
    new = s.check_item(text, s.evaluate_item_text(text)).verdict
    assert new.answer.outcome != old.answer.outcome
    data = read(s.save_report(text, old, "same", pair_gen=s.pair_gen))
    assert data["answer"]["answer"]["outcome"] == old.answer.outcome
    assert (data["worked_out_from"], data["pob_codes_from"]) == (None, "now")
    data = read(s.save_report(text + "\n", new, "same", pair_gen=s.pair_gen))
    assert replay(data).answer.outcome == new.answer.outcome


@pytest.mark.pob
def test_a_report_of_an_older_version_still_works():
    who, d = Character(level=80, stage="early"), SlotDelta("Ring 1", 20.0, 20.0, 0, 0, {}, {})
    check = Check((d,), assumed={"gems": 1, "attributes": 4}, logged=Check((d,)))
    facts = report._facts((None, who, Guide(), None, check))
    now = json.loads(json.dumps({"item": _item("01"), "worked_out_from": facts}))
    old = json.loads(json.dumps(now))
    for part in (old["worked_out_from"]["check"], old["worked_out_from"]["check"]["logged"]):
        part |= {"assumed": list(part["assumed"])}
        part |= {"attribute_guesses": 4 if part["assumed"] else 0}
    assert replay(old).answer == replay(now).answer


def test_after_a_restart_the_answer_and_the_build_are_still_there(s, env):  # noqa: F811
    text = _item("01")
    card = s.check_item(text, s.evaluate_item_text(text))
    s.close()
    later = start(env)
    try:
        (row,) = later.recent_cards()
        data = read(later.save_report(text, row.verdict, "same", pair_gen=later.pair_gen))
    finally:
        later.close()
    assert data["worked_out_from"] is None and len(data["pob_codes"]) == 1
    assert data["answer"]["answer"]["outcome"] == card.verdict.answer.outcome


def refused(s):
    """An answer that needs no engine: there is no build to ask PoB about."""
    text = _item("01")
    return text, s.check_item(text, s.evaluate_item_text(text)).verdict


@pytest.fixture
def plain(env):  # noqa: F811
    s = Services(**env)
    s.create_pair("TestLich", activate=True)
    s.tick()
    yield s
    s.close()


def test_no_answer_can_be_reported_too(plain):
    data = read(plain.save_report(*refused(plain), "better", pair_gen=plain.pair_gen))
    assert data["answer"]["answer"]["outcome"] == "cant_tell"
    assert replay(data).answer.outcome == "cant_tell" and data["pob_codes"] == []


def test_an_item_that_never_reached_pob_has_its_facts_too(plain):
    text = _item("01").replace("Rune Loop\n", "") + "--------\nUnidentified\n"
    verdict = plain.evaluate_item_text(text).verdict
    assert verdict.answer is not None
    data = read(plain.save_report(text, verdict, "better", pair_gen=plain.pair_gen))
    assert replay(data).answer == verdict.answer


def test_never_with_the_build_of_another_character(plain):
    text, verdict = refused(plain)
    gen = plain.pair_gen
    plain.create_pair("Kess", activate=True)
    with pytest.raises(PairError) as e:
        plain.save_report(text, verdict, "worse", pair_gen=gen)
    assert e.value.code == "stale_card"


def test_names_go_and_facts_stay():
    """Characters and saves can be called like a skill."""
    who = Character(
        level=50,
        snapshot=SnapshotRef("save", "Spark", None, 50),
        other_character="Spark",
        worn={"Ring 1": "Spark Loop\nUnique ID: dd915a93"},
    )
    check = Check(refusal="no_numbers", main_skill="Spark")
    inputs = (parse_item(_item("01")), who, Guide(), None, check)
    verdict = dataclasses.replace(decide(*inputs), main_skill="Spark", lines=("For Spark's ring",))
    text = report.report_text(
        version="1",
        said="worse",
        note="",
        item_text=_item("01"),
        verdict=verdict,
        inputs=inputs,
        builds=(),
        names=("Spark", None),
    )
    data = json.loads(text)
    facts = data["worked_out_from"]
    assert (data["answer"]["main_skill"], facts["check"]["main_skill"]) == ("Spark", "Spark")
    assert facts["who"]["worn"] == {"Ring 1": "Spark Loop\nUnique ID: 0"}
    assert text.count("Spark") == 3 and "For ?'s ring" in text
    assert replay(data).answer.outcome == verdict.answer.outcome


def test_only_the_last_answers_are_kept_and_share_a_build(plain, monkeypatch):
    monkeypatch.setattr("poecoach.core.services.REPORTABLE", 3)
    refused(plain)
    kept = next(iter(plain._answers.values()))
    for n in range(5):
        build = "".join(["<a", "/>"])  # equal, but each another string
        plain._keep_answer(f"item {n}", kept.verdict, kept.inputs, (build,))
    assert [text for _cid, text in plain._answers] == ["item 2", "item 3", "item 4"]
    assert len({id(a.builds) for a in plain._answers.values()}) == 1


def test_a_file_is_never_replaced(tmp_path, monkeypatch):
    now = datetime(2026, 12, 23, 15, 4, 5)
    monkeypatch.setattr(report, "datetime", types.SimpleNamespace(now=lambda: now))
    first, second = report.save("a", tmp_path / "new"), report.save("b", tmp_path / "new")
    assert (first.name, second.name) == (
        "poe-coach-report-20261223-150405.txt",
        "poe-coach-report-20261223-150405-2.txt",
    )
    assert first.read_text() == "a"


def test_without_a_downloads_folder_it_goes_to_the_apps_own(plain, monkeypatch, env):  # noqa: F811
    monkeypatch.setattr(paths, "downloads_dir", lambda: None)
    path = plain.save_report(*refused(plain), "better", pair_gen=plain.pair_gen)
    assert path.parent == Path(env["db_path"]).parent / "reports" and path.is_file()
