"""Turn the item sets of a pasted guide's PoB2 code into guide stages (synthetic `.build` files)."""

from __future__ import annotations

import hashlib
import re
from functools import cache
from pathlib import Path
from xml.etree import ElementTree as ET

from poecoach.calc.slots import build_slot
from poecoach.guide.lines import gem_info, gems
from poecoach.guide.stages import Family, group_families
from poecoach.ingest.buildfile import BuildFile, Passive, PriorityLine, Skill, Slot
from poecoach.ingest.pobxml import parse_root

_BRACES = re.compile(r"^(\{[^}]*\})+")


def _parse_item(text: str) -> tuple[str, str, tuple[str, ...]]:
    """(rarity, name, explicit mod lines) from PoB's item text."""
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    rarity = name = ""
    if lines and lines[0].lower().startswith("rarity:"):
        rarity = lines[0].split(":", 1)[1].strip().upper()
        name = lines[1] if len(lines) > 1 else ""
    mods: list[str] = []
    for i, ln in enumerate(lines):
        # an unreadable count leaves the item without mods: implicits can't be told apart
        if ln.lower().startswith("implicits:") and re.fullmatch(
            r"\s*[0-9]{1,3}\s*", ln.split(":", 1)[1]
        ):
            body = lines[i + 1 :]
            mods = [_BRACES.sub("", m).strip() for m in body[int(ln.split(":", 1)[1]) :]]
            break
    return rarity, name, tuple(m for m in mods if m)


def _paired(sets: list[ET.Element], title: str | None) -> ET.Element | None:
    """The set that belongs to the stage titled `title`. A lone set serves every stage.

    With several, only an equal title counts: another stage's skills or tree would mislead.
    """
    if len(sets) == 1:
        return sets[0]
    if not title:
        return None
    return next((s for s in sets if s.get("title") == title), None)


def _is_support(gem_id: str) -> bool:
    info = gem_info(gem_id)
    return info.type == "Support" if info else "SupportGem" in gem_id


@cache
def keys_by_name() -> dict[str, list[str]]:
    """gem name -> the id tails that carry it."""
    out: dict[str, list[str]] = {}
    for key, row in gems().items():
        out.setdefault(row[0], []).append(key)
    return out


def _identify(gem: ET.Element) -> tuple[str, bool] | None:
    """(id, is a support). Without a gemId the name stands in: its id if only one gem has
    it, else the name itself, which the Skills page matches by name."""
    if gem_id := gem.get("gemId"):
        return gem_id, _is_support(gem_id)
    if not (name := gem.get("nameSpec")):
        return None
    keys = keys_by_name().get(name, [])
    support = bool(keys) and all(_is_support(k) for k in keys)
    return keys[0] if len(keys) == 1 else name, support


def _skills(root: ET.Element, title: str | None) -> tuple[Skill, ...]:
    skills = root.find("Skills")
    if skills is None:
        return ()
    sets = skills.findall("SkillSet")
    # Older saves have no <SkillSet>: the groups sit directly under <Skills>.
    scope = _paired(sets, title) if sets else skills
    if scope is None:
        return ()
    out = []
    for group in scope.findall("Skill"):
        # read_skills' rule (PoB's own): a group with neither attribute loads disabled.
        if "true" not in (group.get("enabled"), group.get("active")):
            continue
        found = [
            gem
            for g in group.findall("Gem")
            if g.get("enabled") != "false" and (gem := _identify(g))
        ]
        supports = tuple(i for i, support in found if support)
        out.extend(Skill(i, None, supports) for i, support in found if not support)
    return tuple(out)


def _node_ids(el: ET.Element | None) -> list[str]:
    raw = el.get("nodes", "") if el is not None else ""
    return [n for part in raw.split(",") if (n := part.strip()).isdigit()]


def _passives(root: ET.Element, title: str | None) -> tuple[Passive, ...]:
    """The stage's tree nodes. A save has no level per node, so no interval is set."""
    tree = root.find("Tree")
    spec = _paired(tree.findall("Spec"), title) if tree is not None else None
    if spec is None:
        return ()
    weapon = {n: s for s in (1, 2) for n in _node_ids(spec.find(f"WeaponSet{s}"))}
    return tuple(
        Passive(n, weapon_set=weapon.get(n)) for n in dict.fromkeys([*_node_ids(spec), *weapon])
    )


def _slots(items: ET.Element, item_set: ET.Element) -> tuple[Slot, ...]:
    texts = {i.get("id"): (i.text or "") for i in items.findall("Item")}
    out = []
    for s in item_set.findall("Slot"):
        build_id = build_slot(s.get("name") or "")
        text = texts.get(s.get("itemId"), "")
        if build_id is None or not text.strip():
            continue
        rarity, name, mods = _parse_item(text)
        if rarity == "UNIQUE" and name:
            out.append(Slot(build_id, unique_name=name))
        elif rarity == "RARE" and mods:
            prios = tuple(PriorityLine(n, m) for n, m in enumerate(mods, 1))
            out.append(Slot(build_id, priorities=prios))
    return tuple(out)


def pob_guide_builds(xml: str) -> list[BuildFile]:
    """One synthetic BuildFile per <ItemSet>, named by the set title, in file order."""
    root = parse_root(xml)
    items = root.find("Items")
    if items is None:
        return []
    sha = hashlib.sha256(xml.encode("utf-8")).hexdigest()
    build = root.find("Build")
    attrs = build.attrib if build is not None else {}
    return [
        BuildFile(
            path=Path(f"pob:{sha[:8]}/{n}"),
            sha256=sha,
            name=item_set.get("title") or "",
            author="",
            link=f"pob:{sha[:8]}",
            ascendancy=attrs.get("ascendClassName", ""),
            passives=_passives(root, item_set.get("title")),
            skills=_skills(root, item_set.get("title")),
            slots=_slots(items, item_set),
        )
        for n, item_set in enumerate(items.findall("ItemSet"), 1)
    ]


def pob_guide_family(xml: str) -> Family | None:
    families = group_families(pob_guide_builds(xml))
    return families[0] if families else None


def choose_guide(
    build_files_for_char: list[BuildFile], pasted_guide: Family | None, pinned: bool
) -> Family | None:
    """The .build guide wins unless the user pinned the pasted one (or there is no .build)."""
    if pasted_guide is not None and (pinned or not build_files_for_char):
        return pasted_guide
    families = group_families(build_files_for_char)
    if not families:
        return pasted_guide
    return max(families, key=lambda f: len(f.stages))
