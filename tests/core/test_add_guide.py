"""Services.add_guide: a downloaded guide becomes the one a pair follows."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from threading import Event, Thread

import pytest

from poecoach.core.services import PairError, Services, SourceChoice
from poecoach.guide import download

sys.path.insert(0, str(Path(__file__).parents[1] / "guide"))
from test_download import GUIDE, build, newer, zipped  # noqa: E402

FIRST = "ACT 1 - [1.0] Fake Guide.build"


@pytest.fixture
def env(tmp_path):
    log = tmp_path / "Client.txt"
    log.write_text("", encoding="utf-8")
    return {
        "db_path": tmp_path / "data" / "coach.db",
        "client_log": log,
        "config_ini": tmp_path / "Config.ini",
        "buildplanner": tmp_path / "BuildPlanner",
        "engine_root": tmp_path / "engine",
        "pob_builds": tmp_path / "PobBuilds",
    }


@pytest.fixture
def svc(env):
    s = Services(**env)
    yield s
    s.close()


def _panel(svc):
    svc.tick()
    svc.refresh_page_data()
    return svc.page_data().panel


def test_a_zip_becomes_the_followed_guide(svc, env, tmp_path):
    pair = svc.create_pair("Tester", activate=True)
    added = svc.add_guide([zipped(tmp_path / "a.zip", GUIDE)], pair_id=pair.id)
    assert (added.stages, added.followed, added.path.parent) == (2, True, env["buildplanner"])
    now = svc.pair_state().pair
    assert (now.guide.kind, now.guide.path.name, now.guide.state) == ("planner", FIRST, "ok")
    assert [s.label for s in svc.guide_view().stages] == ["ACT 1", "ENDGAME"]
    again = svc.add_guide([tmp_path / "a.zip"], pair_id=pair.id)
    assert again == added


def test_without_a_pair_it_is_only_added(svc, tmp_path):
    assert not svc.add_guide([zipped(tmp_path / "a.zip", GUIDE)]).followed
    assert len(svc.list_guide_sources()) == 2


def test_a_newer_version_asks_then_keeps_stage_and_pairs(svc, env, tmp_path):
    old = zipped(tmp_path / "a.zip", GUIDE)
    first = svc.create_pair("Tester", activate=True)
    svc.add_guide([old], pair_id=first.id)
    end = env["buildplanner"] / "ENDGAME - [1.0] Fake.build"
    other = svc.create_pair("Other", guide=SourceChoice("planner", path=end))
    svc.set_stage_pin("ENDGAME")

    new = zipped(tmp_path / "b.zip", newer())
    with pytest.raises(PairError) as e:
        svc.add_guide([new], pair_id=first.id)
    assert e.value.code == "guide_there"
    assert {p.name for p in env["buildplanner"].iterdir()} == set(GUIDE)  # nothing written yet

    svc.add_guide([new], replace=True, pair_id=first.id)
    view = svc.guide_view()
    assert [s.label for s in view.stages] == ["ACT 1", "ENDGAME"]
    assert (view.pinned, view.current) == ("ENDGAME", 1)
    pairs = {p.id: p for p in svc.list_pairs()}
    assert pairs[other.id].guide.state == "ok"  # its file has another name now
    kept = list((env["db_path"].parent / "replaced-guides").rglob("*.build"))
    assert {p.name: p.read_bytes() for p in kept} == GUIDE


def test_another_guide_replaces_the_choice_not_the_files(svc, env, tmp_path):
    pair = svc.create_pair("Tester", activate=True)
    svc.add_guide([zipped(tmp_path / "a.zip", GUIDE)], pair_id=pair.id)
    svc.set_stage_pin("ENDGAME")
    link = "https://maxroll.gg/other"
    other = {"ACT 1 - Other.build": build("ACT 1 - Other", link=link)}
    svc.add_guide([zipped(tmp_path / "b.zip", other)], pair_id=pair.id)
    assert svc.pair_state().pair.guide.path.name == "ACT 1 - Other.build"
    assert svc.guide_view().pinned is None  # that stage was the other guide's
    assert {p.name for p in env["buildplanner"].iterdir()} == {*GUIDE, *other}


def test_known_guides_are_one_row_each_with_the_used_one_first(svc, tmp_path):
    assert svc.known_guides() == []
    pair = svc.create_pair("Tester", activate=True)
    svc.add_guide([zipped(tmp_path / "a.zip", GUIDE)], pair_id=pair.id)
    other = {"ACT 1 - Other.build": build("ACT 1 - Other", link="https://maxroll.gg/other")}
    svc.add_guide([zipped(tmp_path / "b.zip", other)])
    rows = svc.known_guides(pair.id)
    assert [(g.title, g.stages, g.used) for g in rows] == [
        ("[1.0] Fake Guide Lea", 2, True),
        ("Other", 1, False),
    ]
    svc.set_pair_guide(pair.id, rows[1].choice)
    assert [(g.title, g.used) for g in svc.known_guides(pair.id)][0] == ("Other", True)
    second = svc.create_pair("Second", guide=rows[0].choice)  # not the active one
    assert [g.title for g in svc.known_guides(second.id) if g.used] == ["[1.0] Fake Guide Lea"]
    assert not any(g.used for g in svc.known_guides())


def test_two_guides_with_the_same_file_names_stay_apart(svc, env, tmp_path):
    def guide(name):
        link = f"https://maxroll.gg/{name}"
        stages = {"ACT 1.build": "ACT 1", "END.build": "ENDGAME"}
        return {f: build(f"{s} - {name}", link=link) for f, s in stages.items()}

    a = svc.create_pair("A", activate=True)
    svc.add_guide([zipped(tmp_path / "a.zip", guide("one"))], pair_id=a.id)
    svc.set_stage_pin("ENDGAME")
    b = svc.create_pair("B")
    added = svc.add_guide([zipped(tmp_path / "b.zip", guide("two"))], pair_id=b.id)
    assert added.title == "two" and len(list(env["buildplanner"].iterdir())) == 4
    assert "one" in svc.pair_state().pair.guide.label and svc.guide_view().pinned == "ENDGAME"
    svc.add_guide([tmp_path / "b.zip"], pair_id=a.id)  # A takes it too: the pin was guide one's
    assert "two" in svc.pair_state().pair.guide.label and svc.guide_view().pinned is None


def test_a_guide_without_a_link_leaves_the_others_alone(svc, tmp_path):
    def guide(title):
        names = [f"{s} - {title}" for s in ("ACT 1", "ENDGAME")]
        return {f"{n}.build": build(n, link="") for n in names}

    a = svc.create_pair("A", activate=True)
    svc.add_guide([zipped(tmp_path / "a.zip", guide("One"))], pair_id=a.id)
    svc.set_stage_pin("ENDGAME")
    b = svc.create_pair("B")
    assert svc.add_guide([zipped(tmp_path / "b.zip", guide("Two"))], pair_id=b.id).title == "Two"
    assert "One" in svc.pair_state().pair.guide.label and svc.guide_view().pinned == "ENDGAME"
    svc.add_guide([tmp_path / "b.zip"], pair_id=a.id)
    assert "Two" in svc.pair_state().pair.guide.label and svc.guide_view().pinned is None


def test_a_file_from_before_1970(env, tmp_path):
    path = tmp_path / FIRST
    path.write_bytes(GUIDE[FIRST])
    os.utime(path, (-2_000_000_000, -2_000_000_000))
    svc = Services(**env)
    pair = svc.create_pair("Tester", activate=True)
    svc.add_guide([path], pair_id=pair.id)
    placed = env["buildplanner"] / FIRST
    os.utime(placed, (-2_000_000_000, -2_000_000_000))  # and one put there by hand
    svc.close()
    again = Services(**env)
    try:
        again.tick()
        assert again.pair_state().pair.guide.state == "ok" and again.known_guides(pair.id)[0].used
    finally:
        again.close()


def test_an_update_moves_pairs_that_use_the_guide_chosen_in_the_game(env, tmp_path):
    end = env["buildplanner"] / "ENDGAME - [1.0] Fake.build"
    path = f"file:{end.as_posix()}"
    builds = ",".join(f'{{"character":"{n}","path":"{path}"}}' for n in ("One", "Two"))
    env["config_ini"].write_text(f"[UI]\nactive_builds=[{builds}]\n", encoding="utf-8")
    env["buildplanner"].mkdir()
    for name, data in GUIDE.items():
        (env["buildplanner"] / name).write_bytes(data)
    svc = Services(**env)
    try:
        one = svc.create_pair("One", activate=True)
        two = svc.create_pair("Two")
        svc.set_stage_pin("ENDGAME")
        assert [g.used for g in svc.known_guides(one.id)] == [True]
        svc.add_guide([zipped(tmp_path / "b.zip", newer())], replace=True, pair_id=one.id)
        assert (svc.guide_view().pinned, svc.guide_view().current) == ("ENDGAME", 1)
        svc.activate_pair(two.id)
        assert [s.label for s in svc.guide_view().stages] == ["ACT 1", "ENDGAME"]
    finally:
        svc.close()


def test_a_card_made_with_the_older_copy_is_out_of_date(svc, env, tmp_path):
    pair = svc.create_pair("Tester", activate=True)
    svc.add_guide([zipped(tmp_path / "a.zip", GUIDE)], pair_id=pair.id)
    before = svc.verdict_basis
    svc.add_guide([tmp_path / "a.zip"], pair_id=pair.id)
    other = {"ACT 1 - Other.build": build("ACT 1 - Other", link="https://maxroll.gg/other")}
    svc.add_guide([zipped(tmp_path / "o.zip", other)])
    assert svc.verdict_basis == before  # nothing it was judged by has changed
    svc.add_guide([zipped(tmp_path / "b.zip", newer())], replace=True, pair_id=pair.id)
    changed = svc.verdict_basis
    assert changed != before
    (env["buildplanner"] / FIRST).write_bytes(build("ACT 1 - [1.0] Fake Guide Lea", floor=7))
    assert svc.tick() and svc.verdict_basis != changed  # nor after an edit by hand


def test_quitting_waits_for_a_guide_being_written(env, tmp_path, monkeypatch):
    svc = Services(**env)
    pair = svc.create_pair("Tester", activate=True)
    svc.add_guide([zipped(tmp_path / "a.zip", GUIDE)])
    end = env["buildplanner"] / "ENDGAME - [1.0] Fake.build"  # the update renames it
    svc.set_pair_guide(pair.id, SourceChoice("planner", path=end))
    new, writing, closing = zipped(tmp_path / "b.zip", newer()), Event(), Event()
    real = download.place

    def slow(*args):
        real(*args)
        writing.set()
        closing.wait(10)

    monkeypatch.setattr(download, "place", slow)
    work = Thread(target=svc.add_guide, args=([new],), kwargs={"replace": True})
    work.start()
    writing.wait(10)
    quitting = Thread(target=svc.close)
    quitting.start()
    quitting.join(0.3)
    assert quitting.is_alive()
    closing.set()
    work.join(10)
    quitting.join(10)
    with pytest.raises(PairError):
        svc.add_guide([new])
    again = Services(**env)
    try:
        assert again.pair_state().pair.guide.state == "ok"
    finally:
        again.close()


@pytest.mark.parametrize("name", ["x.zip", "x.txt"])
def test_a_file_that_is_no_guide(svc, tmp_path, name):
    (tmp_path / name).write_bytes(b"hello")
    for call in (svc.describe_guide, svc.add_guide):
        with pytest.raises(PairError) as e:
            call([tmp_path / name])
        assert e.value.code == "bad_guide" and str(e.value)


def test_the_games_folder_is_made_when_missing(env, tmp_path, monkeypatch):
    env.pop("buildplanner")
    svc = Services(**env)
    path = zipped(tmp_path / "a.zip", GUIDE)
    try:
        with pytest.raises(PairError, match="Start Path of Exile 2 once"):
            svc.add_guide([path])
        docs = tmp_path / "docs"
        game = docs / "My Games" / "Path of Exile 2"
        game.mkdir(parents=True)
        monkeypatch.setattr("poecoach.platform.paths.documents_dir", lambda: docs)
        assert svc.add_guide([path]).path.parent == game / "BuildPlanner"
        assert len(svc.list_guide_sources()) == 2
    finally:
        svc.close()


def test_downloads_are_listed_with_their_state(svc, tmp_path, monkeypatch):
    downloads = tmp_path / "dl"
    downloads.mkdir()
    monkeypatch.setattr("poecoach.platform.paths.downloads_dir", lambda: downloads)
    path = zipped(downloads / "a.zip", GUIDE)
    assert [g.state for g in svc.guide_downloads()] == ["new"]
    svc.add_guide([path])
    assert [g.state for g in svc.guide_downloads()] == ["added"]
