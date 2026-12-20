from pathlib import Path

from poecoach.guide.lookup import guide_status
from poecoach.guide.pobguide import choose_guide, pob_guide_builds, pob_guide_family
from poecoach.guide.stages import group_families, pick_stage
from poecoach.ingest.buildfile import scan_folder

POB = Path(__file__).parent.parent / "fixtures" / "pob"
BUILDS = Path(__file__).parent.parent / "fixtures" / "build"
# Derived fixture (see fixtures/pob/README.md): replace with a real multi-ItemSet guide export.
XML = (POB / "guide_two_sets.xml").read_text(encoding="utf-8")


def test_item_sets_become_synthetic_build_files():
    builds = pob_guide_builds(XML)
    assert [b.name for b in builds] == ["Act 1-3", "Endgame"]
    assert [b.path.name for b in builds] == ["1", "2"]
    assert builds[0].path.parent.name.startswith("pob:") and len(builds[0].sha256) == 64
    assert builds[0].skills  # from <Skills>


def test_slots_unique_and_rare_priorities():
    endgame = pob_guide_builds(XML)[1]
    by = {s.slot: s for s in endgame.slots}
    assert by["Weapon1"].unique_name == "Lifesprig"
    ring = by["Ring1"]
    assert ring.unique_name is None
    assert [p.text_raw for p in ring.priorities][:2] == [
        "+82 to maximum Mana",
        "+16 to Intelligence",
    ]
    assert [p.rank for p in ring.priorities] == [1, 2, 3]  # implicit excluded
    assert "Weapon1" not in {s.slot for s in pob_guide_builds(XML)[0].slots}  # emptied in set 1


def test_stages_are_ordered_and_lookup_works():
    fam = pob_guide_family(XML)
    assert [s.label for s in fam.stages] == ["Act 1-3", "Endgame"]  # the set titles, untrimmed
    assert fam.stages[0].act_from == 1
    act = pick_stage(fam, 1, 10)
    assert act.label == "Act 1-3"
    ref = guide_status(fam, act, "Weapon1", "Lifesprig", 10)
    assert (ref.status, ref.from_stage) == ("later", "Endgame")


def test_unknown_titles_keep_file_order():
    xml = XML.replace('title="Act 1-3"', 'title="Zeta"').replace('title="Endgame"', 'title="Alpha"')
    fam = pob_guide_family(xml)
    assert [s.ordinal for s in fam.stages] == [0, 1]
    assert [s.build.name for s in fam.stages] == ["Zeta", "Alpha"]
    assert [s.label for s in fam.stages] == ["Zeta", "Alpha"]  # not the "1"/"2" file number


def test_no_item_sets():
    assert pob_guide_family(XML.replace("<Items ", "<Nope ").replace("</Items>", "</Nope>")) is None


def test_build_file_wins_unless_pinned():
    builds, _ = scan_folder(BUILDS)
    mine = [b for b in builds if "Fake Guide" in b.name]
    pasted = pob_guide_family(XML)
    assert choose_guide(mine, pasted, False) is not pasted
    assert choose_guide(mine, pasted, False).author == "FAKEAUTHOR"
    assert choose_guide(mine, pasted, True) is pasted
    assert choose_guide([], pasted, False) is pasted
    assert choose_guide(mine, None, True).key == group_families(mine)[0].key
    assert choose_guide([], None, False) is None
