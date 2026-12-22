"""Fields and functions for the Progress and Loot pages."""

import json
from pathlib import Path

import pytest

from poecoach.core.models import CardHistoryRow, QuestRow, SlotView
from poecoach.core.services import Services, item_glance, item_glance_text
from poecoach.guide import quests as quests_mod

ITEMS = Path(__file__).parent.parent / "fixtures" / "items"


@pytest.fixture
def svc(tmp_path):
    log = tmp_path / "Client.txt"
    log.write_text("", encoding="utf-8")
    s = Services(
        db_path=tmp_path / "coach.db",
        client_log=log,
        config_ini=tmp_path / "Config.ini",
        buildplanner=tmp_path / "BuildPlanner",
        engine_root=tmp_path / "engine" / "pob",
        pob_builds=tmp_path / "PobBuilds",
    )
    s.create_pair("TestLich", activate=True)
    yield s
    s.close()


def test_every_quest_row_has_a_name_and_a_reward(svc):
    rows = svc.quest_rewards()
    assert len(rows) == len(quests_mod.quests())
    for row, q in zip(rows, quests_mod.quests(), strict=True):
        assert row.info and row.reward, row.key
        reward = f" ({row.reward})" if q.stat else ""
        assert row.label == q.label == f"{row.area}: {row.info}{reward}"
        assert QuestRow.from_json(row.to_json()) == row


def test_a_choice_reward_is_the_picked_option(svc):
    row = next(r for r in svc.quest_rewards() if r.kind == "choice")
    assert row.reward == " or ".join(row.options)
    svc.set_quest(row.key, row.options[1])
    picked = next(r for r in svc.quest_rewards() if r.key == row.key)
    assert picked.reward == row.options[1]


@pytest.mark.parametrize("path", sorted(ITEMS.glob("*.txt")), ids=lambda p: p.stem)
def test_glance_from_text_equals_glance_from_a_slot(path):
    text = path.read_text(encoding="utf-8")
    view = SlotView(slot="Ring 1", label="Ring", item_text=text)
    assert item_glance_text(text) == item_glance(view)


@pytest.mark.parametrize("text", ["", "   ", "hello", "Item Class: Rings"])
def test_bad_text_has_no_glance(text):
    assert item_glance_text(text) is None


def test_old_json_without_the_new_fields_loads():
    head = {"schema": "poecoach/2"}
    quest = QuestRow.from_dict(
        head | {"key": "k", "act": 1, "area": "a", "label": "l", "kind": "stat", "value": "done"}
    )
    assert (quest.info, quest.reward) == ("", "")
    old = head | {"id": 1, "at": "t", "item_name": "x", "kind": "skip", "method": "rough"}
    assert CardHistoryRow.from_json(json.dumps(old)).candidate_slots == ()
